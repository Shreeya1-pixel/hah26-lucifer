"""Slack collaboration workspace — one event processor for real and simulated Slack.

``handle_message`` is called by:
  • POST /api/slack/events          (real Slack Events API: app_mention / message)
  • POST /api/workspace/messages    (simulated Slack UI in the dashboard)
  • the EcoLoop signature demo
``handle_action`` is called by:
  • POST /api/slack/interactions    (real Block Kit button clicks)
  • POST /api/workspace/actions     (simulated UI buttons, dashboard buttons)

Conversation context = (workspace, channel, thread). Every Slack conversation is
backed by a Meeting row (source="slack") so tasks share the existing task table,
reminder/escalation loop, recap and audit log.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.models import AppSetting, Artifact, Conversation, ConversationMessage, Meeting, ProjectContext, Task
from app.services.intel import context as ctx_mod
from app.services.intel import delivery as dv
from app.services.intel import execution as ex
from app.services.intel import intent as intent_mod
from app.services.intel import nlp
from app.services.intel.generators.assist_gen import brainstorm_local
from app.services.intel.llm_gateway import LLMGateway
from app.services.intel.revisions import describe, parse_revision, target_kind

APPROVE_RE = re.compile(r"(?i)^\s*(approve[d]?|lgtm|looks good[,!.]?\s*(?:approve[d]?)?|ship it|sign(?:ed)? off)\b")
DECISION_MARK = re.compile(r"(?i)\b(let'?s|we (?:decided|agreed|chose|will)|final|agreed|confirmed|go with|will be|should)\b")


# ---------------------------------------------------------------------------
# conversation plumbing
# ---------------------------------------------------------------------------

def speaker_name(user_id: str, user_name: str = "") -> str:
    if user_name:
        return user_name
    m = nlp.member_by_slack_id(user_id)
    return (m or {}).get("name") or user_id or "Someone"


def get_conversation(
    db: Session,
    *,
    workspace_id: str,
    channel_id: str,
    thread_ts: str = "",
    channel_name: str = "",
    simulated: bool = False,
    is_demo: bool = False,
    organiser: str = "",
) -> Conversation:
    conv = (
        db.query(Conversation)
        .filter(Conversation.workspace_id == workspace_id, Conversation.channel_id == channel_id, Conversation.thread_ts == (thread_ts or ""))
        .one_or_none()
    )
    if conv:
        return conv
    if thread_ts:
        parent = (
            db.query(ConversationMessage)
            .join(Conversation, Conversation.id == ConversationMessage.conversation_id)
            .filter(Conversation.workspace_id == workspace_id, Conversation.channel_id == channel_id, ConversationMessage.ts == thread_ts)
            .first()
        )
        if parent:
            return db.get(Conversation, parent.conversation_id)
    org = nlp.member_by_name(organiser) or {}
    m = Meeting(
        title=f"Slack {channel_name or channel_id}" + (" (thread)" if thread_ts else "") + (" · simulated" if simulated else ""),
        transcript="",
        language_note="Slack conversation",
        organiser_name=org.get("name") or organiser or "Organiser",
        organiser_email=org.get("email") or "organiser@example.com",
        consent_accepted=True,
        status="extracted",
        source="slack",
        is_demo=is_demo,
    )
    db.add(m)
    db.flush()
    conv = Conversation(
        workspace_id=workspace_id,
        channel_id=channel_id,
        thread_ts=thread_ts or "",
        channel_name=channel_name or channel_id,
        meeting_id=m.id,
        simulated=simulated,
        is_demo=is_demo,
    )
    db.add(conv)
    db.flush()
    ctx_mod.get_or_create_for_conversation(db, conv)
    db.flush()
    return conv


def _pending_key(conv: Conversation) -> str:
    return f"pending::{conv.id}"


def get_pending(db: Session, conv: Conversation) -> dict[str, Any] | None:
    row = db.get(AppSetting, _pending_key(conv))
    if not row or not row.value:
        return None
    try:
        return json.loads(row.value)
    except json.JSONDecodeError:
        return None


def set_pending(db: Session, conv: Conversation, data: dict[str, Any] | None) -> None:
    row = db.get(AppSetting, _pending_key(conv))
    val = json.dumps(data, default=str) if data else ""
    if row is None:
        db.add(AppSetting(key=_pending_key(conv), value=val))
    else:
        row.value = val
    db.flush()


def conversation_artifacts(db: Session, conv: Conversation) -> list[Artifact]:
    """Latest version per lineage, newest first."""
    rows = db.query(Artifact).filter(Artifact.conversation_id == conv.id).order_by(Artifact.id.desc()).all()
    seen, out = set(), []
    for a in rows:
        if a.lineage_id in seen:
            continue
        seen.add(a.lineage_id)
        out.append(a)
    return out


# ---------------------------------------------------------------------------
# task creation
# ---------------------------------------------------------------------------

def _task_title(text: str, project: ProjectContext | None) -> str:
    t = re.sub(r"\s+", " ", text).strip(" .")
    t = t[:1].upper() + t[1:]
    name = (project.name if project else "") or ""
    if name and name.lower() not in t.lower():
        t = f"{t} — {name}"
    return t[:200]


def create_tasks(
    db: Session,
    conv: Conversation,
    analysis: nlp.MessageAnalysis,
    deliverables: list[dict[str, Any]],
    owner: dict[str, Any],
    speaker: str,
) -> list[Task]:
    project = ctx_mod.get_or_create_for_conversation(db, conv)
    tasks = []
    for d in deliverables:
        mem = nlp.member_by_name(owner.get("name", "")) or nlp.member_by_slack_id(owner.get("slack_id", "")) or {}
        unclear = []
        if not owner.get("name"):
            unclear.append("owner")
        if not analysis.deadline:
            unclear.append("deadline")
        spec = {
            "request_text": d["text"],
            "source_message": analysis.clean_text,
            "slide_count": nlp.slide_count(d["text"]) or analysis.slide_count,
            "website_type": nlp.website_type(d["text"]) or analysis.website_type,
            "sections": nlp.sections_mentioned(d["text"]),
            "deadline_text": analysis.deadline_text,
            "intent_top": d.get("top"),
            "language": analysis.language,
        }
        t = Task(
            meeting_id=conv.meeting_id,
            title=_task_title(d["text"], project),
            owner_name=mem.get("name") or owner.get("name", ""),
            owner_email=mem.get("email") or owner.get("email", ""),
            owner_slack_id=owner.get("slack_id") or mem.get("slack_user_id", ""),
            deadline=analysis.deadline,
            status="awaiting_clarification" if unclear else "approved",
            source_quote=analysis.clean_text[:1000],
            confidence=float(d["confidence"]),
            unclear_fields=",".join(unclear),
            accept_token=secrets.token_urlsafe(16),
            helper_type="",
            verdict="commit",
            tier=1,
            category=d["label"],
            category_confidence=float(d["confidence"]),
            project_id=project.id,
            conversation_id=conv.id,
            assigned_by=speaker,
            spec_json=json.dumps(spec, ensure_ascii=False, default=str),
            is_demo=conv.is_demo,
            xai_json=json.dumps({"xai": {"engine": "intent-classifier", "top": d.get("top")}, "evidence": {"owner_method": owner.get("method")}}),
        )
        db.add(t)
        db.flush()
        ex.apply_route(t, ex.route_task(db, t))
        tasks.append(t)
    log_event(db, event_type="slack_tasks_created",
              detail={"conversation_id": conv.id, "tasks": [t.id for t in tasks], "by": speaker}, meeting_id=conv.meeting_id)
    db.flush()
    return tasks


# ---------------------------------------------------------------------------
# message handling
# ---------------------------------------------------------------------------

def handle_message(
    db: Session,
    *,
    workspace_id: str,
    channel_id: str,
    text: str,
    user_id: str = "",
    user_name: str = "",
    thread_ts: str = "",
    ts: str = "",
    channel_name: str = "",
    simulated: bool = False,
    is_demo: bool = False,
    bot_user_id: str = "",
    auto_execute: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    speaker = speaker_name(user_id, user_name)
    conv = get_conversation(db, workspace_id=workspace_id, channel_id=channel_id, thread_ts=thread_ts,
                            channel_name=channel_name, simulated=simulated, is_demo=is_demo, organiser=speaker)
    project = ctx_mod.get_or_create_for_conversation(db, conv)
    a = nlp.analyze_message(text, speaker=speaker, bot_user_id=bot_user_id, now=now)
    msg = ConversationMessage(
        conversation_id=conv.id, user_id=user_id, user_name=speaker, text=a.clean_text, ts=ts,
        intent=a.intent["label"], intent_confidence=a.intent["confidence"],
        nlp_json=json.dumps(a.to_dict(), ensure_ascii=False, default=str), delivery="simulated" if simulated else "slack",
    )
    db.add(msg)
    meeting = db.get(Meeting, conv.meeting_id)
    if meeting:
        meeting.transcript = (meeting.transcript + "\n" if meeting.transcript else "") + f"{speaker}: {a.clean_text}"
    db.flush()

    out: dict[str, Any] = {"conversation_id": conv.id, "message_id": msg.id, "analysis": a.to_dict(), "actions": [], "replies": []}
    label = a.intent["label"]

    def reply(text_: str, blocks: list | None = None) -> None:
        out["replies"].append(dv.post(db, conv, text_, blocks, reply_ts=ts))

    # 1) Pending follow-ups in this thread (clarifications, revision values)
    pending = get_pending(db, conv)
    if pending and _resolve_pending(db, conv, pending, a, speaker, reply, out, auto_execute):
        db.commit()
        return out

    # 2) Approval by text ("approve", "lgtm")
    if APPROVE_RE.match(a.clean_text):
        arts = [x for x in conversation_artifacts(db, conv) if x.approval_status == "pending_review"]
        kind = target_kind(a.clean_text)
        arts = [x for x in arts if not kind or x.kind == kind] or arts
        if arts:
            res = ex.approve(db, arts[0], speaker)
            reply(("✅ " if res["ok"] else "⛔ ") + (f"{arts[0].kind.title()} v{arts[0].version} approved by {speaker} — task #{arts[0].task_id} completed, reminders stopped." if res["ok"] else res["message"]))
            out["actions"].append({"approve": res.get("ok")})
            db.commit()
            return out

    # 3) Revision of an existing artifact
    ops = parse_revision(a.clean_text)
    arts = conversation_artifacts(db, conv)
    assigning = bool(a.deliverables) and a.owner.get("method") in {"vocative", "will", "assign", "slack_mention", "owns"} and label != "REVISE_DELIVERABLE"
    if arts and not assigning and (label == "REVISE_DELIVERABLE" or ops):
        kind = target_kind(a.clean_text)
        target = next((x for x in arts if x.kind == kind), None) if kind else arts[0]
        if target is None and kind is None:
            target = arts[0]
        if target is not None:
            _do_revision(db, conv, target, a.clean_text, speaker, reply, out)
            db.commit()
            return out

    # 4) Shared context: merge confirmed facts (hypotheticals become proposals).
    #    Assignment messages ("Sarah, draft … by Wednesday") are instructions, not project facts.
    is_assignment = bool(a.deliverables) and bool(a.owner.get("name") or a.addressed_to_bot)
    facts = {} if is_assignment else a.facts
    merged = ctx_mod.merge_facts(db, project, facts, commitment=a.commitment,
                                 source={"user": speaker, "text": a.clean_text, "message_id": msg.id})
    if a.commitment == "confirmed" and not is_assignment and (merged["applied"] or (DECISION_MARK.search(a.clean_text) and label == "GENERAL_DISCUSSION" and len(a.clean_text) > 12)):
        ctx_mod.append_list(db, project, "decisions", f"{a.clean_text} ({speaker})")
    elif a.commitment == "hypothetical" and not facts and not is_assignment:
        ctx_mod.append_list(db, project, "proposals", {"field": "idea", "value": a.clean_text, "by": speaker, "status": "hypothetical"})
        merged["proposed"] = ["idea"]
    out["context"] = {"applied": merged["applied"], "proposed": merged["proposed"], "version": project.version}

    # 5) Task assignment (owner + deliverables)
    owner = dict(a.owner)
    deliverables = list(a.deliverables)
    if deliverables and not owner.get("name") and a.addressed_to_bot:
        owner = {**(nlp._known_person(speaker, []) or {"name": speaker, "slack_id": user_id, "email": ""}), "method": "requester"}
    if deliverables and owner.get("name") and not (label == "BRAINSTORM" and a.addressed_to_bot):
        if a.commitment != "confirmed":
            key = secrets.token_hex(4)
            set_pending(db, conv, {"type": "confirm_tasks", "key": key, "deliverables": deliverables, "owner": owner,
                                   "deadline": a.deadline.isoformat() if a.deadline else None, "text": a.clean_text,
                                   "deadline_text": a.deadline_text, "speaker": speaker})
            reply(
                f"That sounds like a suggestion ({a.commitment}). Should I create {len(deliverables)} task(s) for {owner['name']}?",
                [dv.section(f"_“{a.clean_text}”_ looks *{a.commitment}*, so I haven't created anything yet."),
                 dv.actions(dv.button("Yes, create task(s)", "ft_confirm_tasks", key, style="primary"), dv.button("No", "ft_dismiss", key))],
            )
            db.commit()
            return out
        tasks = create_tasks(db, conv, a, deliverables, owner, speaker)
        out["tasks_created"] = [t.id for t in tasks]
        _announce_tasks(db, conv, tasks, reply)
        _ask_missing(db, conv, tasks, reply)
        if auto_execute:
            for t in tasks:
                _maybe_execute(db, conv, t, speaker, reply, out)
        db.commit()
        return out

    # 6) Bot-addressed intents
    if a.addressed_to_bot:
        if a.intent["uncertain"] and label not in {"GENERAL_DISCUSSION"}:
            label = _fallback_intent(db, conv, a, reply, out) or label
            if out.get("clarifying"):
                db.commit()
                return out
        if label == "BRAINSTORM":
            _brainstorm(db, conv, project, a, reply, out)
        elif label == "SUMMARIZE":
            _summarize(db, conv, project, reply)
        elif label in intent_mod.DELIVERABLE_LABELS and not deliverables:
            tasks = create_tasks(db, conv, a, [{"text": a.clean_text, "label": label, "confidence": a.intent["confidence"], "top": a.intent["top"]}],
                                 {**(nlp._known_person(speaker, []) or {"name": speaker}), "method": "requester"}, speaker)
            _announce_tasks(db, conv, tasks, reply)
        elif merged["applied"]:
            reply(f"🧠 Noted for *{project.name or 'this project'}*: {', '.join(merged['applied'])} (context v{project.version}).")
        else:
            reply("I'm listening. I can brainstorm, summarise, or turn assignments like “Rahul, build a landing page by Friday” into tracked tasks.")
    elif merged["applied"] and conv.simulated:
        reply(f"🧠 Context updated: {', '.join(merged['applied'])} · v{project.version}",
              [dv.context_block(f"🧠 Context updated for *{project.name or 'project'}*: " + ", ".join(merged["applied"]) + f" · v{project.version} · source: {speaker}")])
    elif merged["proposed"] and conv.simulated:
        reply(f"💭 Logged as a proposal (not decided): {', '.join(merged['proposed'])}")
    db.commit()
    return out


def _announce_tasks(db: Session, conv: Conversation, tasks: list[Task], reply) -> None:
    blocks = [dv.section(f"📌 Created {len(tasks)} task(s) from this discussion:")]
    for t in tasks:
        blocks += dv.task_card(db, t)
    reply(f"Created {len(tasks)} task(s): " + "; ".join(f"#{t.id} {t.title} → {t.owner_name}" for t in tasks), blocks)


def _ask_missing(db: Session, conv: Conversation, tasks: list[Task], reply) -> None:
    need_deadline = [t.id for t in tasks if "deadline" in (t.unclear_fields or "")]
    need_owner = [t.id for t in tasks if "owner" in (t.unclear_fields or "")]
    content = {t.id: [f.split(":", 1)[1] for f in (t.unclear_fields or "").split(",") if f.startswith("content:")] for t in tasks}
    content = {k: v for k, v in content.items() if v}
    if need_deadline or need_owner or content:
        set_pending(db, conv, {"type": "clarify", "deadline": need_deadline, "owner": need_owner, "content": content})
        qs = []
        if need_owner:
            qs.append("Who should own " + ", ".join(f"#{i}" for i in need_owner) + "?")
        if need_deadline:
            qs.append("When is " + ", ".join(f"#{i}" for i in need_deadline) + " due?")
        for tid, miss in content.items():
            qs.append(f"For #{tid} I still need: {', '.join(miss)}.")
        reply("❓ " + " ".join(qs) + " (I won't guess.)")


def _maybe_execute(db: Session, conv: Conversation, t: Task, actor: str, reply, out: dict) -> None:
    if t.execution_mode not in {"AI_EXECUTE", "AI_ASSIST"} or t.status not in {"approved", "accepted"}:
        return
    if ex.CAPABILITIES.get(t.category, (None,))[0] in {None, "ideas"}:
        return
    res = ex.execute_task(db, t, actor=actor)
    out.setdefault("executed", []).append({"task_id": t.id, "ok": res.get("ok"), "status": res.get("status")})
    _post_execution(db, conv, t, res, reply)


def _post_execution(db: Session, conv: Conversation, t: Task, res: dict, reply) -> None:
    if res.get("artifact"):
        a = db.get(Artifact, res["artifact"]["id"])
        reply(f"{a.kind.title()} v{a.version} ready for {t.owner_name}: {res['artifact']['urls']['preview_page']}", dv.artifact_card(db, a))
    elif res.get("missing"):
        set_pending(db, conv, {"type": "clarify", "deadline": [], "owner": [], "content": {t.id: res["missing"]}})
        llm = res.get("llm") or {}
        reply(f"❓ To generate #{t.id} I need: {', '.join(res['missing'])}. Reply here and I'll continue."
              + (f" _(LLM not used: {llm.get('reason')})_" if llm.get("reason") else ""))
    else:
        reply(f"#{t.id}: {res.get('message', 'no output')}")


def _do_revision(db: Session, conv: Conversation, target: Artifact, text: str, speaker: str, reply, out: dict) -> None:
    res = ex.revise(db, target, text, actor=speaker)
    out["actions"].append({"revision": res.get("ops"), "ok": res.get("ok")})
    if res.get("question"):
        need = next((o for o in res.get("ops", []) if o["op"] == "need_value"), None)
        set_pending(db, conv, {"type": "revision_value", "artifact_id": target.id, "field": need["field"] if need else None})
        reply("❓ " + res["question"])
        return
    if res.get("artifact"):
        a = db.get(Artifact, res["artifact"]["id"])
        note = f"✏️ Applied ({res.get('parsed_by')}): {describe(res.get('ops', []))}"
        if res.get("shared_changed"):
            stale = [x for x in conversation_artifacts(db, conv) if x.lineage_id != a.lineage_id and x.context_version < (db.get(ProjectContext, a.project_id).version if a.project_id else 0)]
            if stale:
                note += f" · shared context updated → {len(stale)} other deliverable(s) can be regenerated with it"
        reply(f"Revised {a.kind} → v{a.version}", dv.artifact_card(db, a, note=note))
    else:
        reply(f"Revision not applied: {res.get('message', 'unknown error')}")


def _resolve_pending(db: Session, conv: Conversation, pending: dict, a: nlp.MessageAnalysis, speaker: str, reply, out: dict, auto_execute: bool) -> bool:
    typ = pending.get("type")
    if typ == "revision_value" and pending.get("field") and not a.deliverables:
        art = db.get(Artifact, pending["artifact_id"])
        value = a.clean_text.strip().strip("\"“”'.")
        if art and value and len(value) < 120:
            set_pending(db, conv, None)
            _do_revision(db, conv, art, f"change the {pending['field']} to {value}", speaker, reply, out)
            return True
    if typ == "revision_note" and a.clean_text.strip():
        art = db.get(Artifact, pending["artifact_id"])
        if art:
            set_pending(db, conv, None)
            _do_revision(db, conv, art, a.clean_text, speaker, reply, out)
            return True
    if typ == "clarify":
        changed: list[int] = []
        project = ctx_mod.get_or_create_for_conversation(db, conv)
        for tid in list(pending.get("deadline") or []):
            t = db.get(Task, tid)
            if t and a.deadline:
                t.deadline = a.deadline
                t.unclear_fields = ",".join(x for x in t.unclear_fields.split(",") if x and x != "deadline")
                pending["deadline"].remove(tid)
                changed.append(tid)
        for tid in list(pending.get("owner") or []):
            t = db.get(Task, tid)
            cand = a.owner.get("name") or (a.clean_text.strip(" .") if nlp.member_by_name(a.clean_text.strip(" .")) else "")
            if t and cand:
                mem = nlp.member_by_name(cand) or {}
                t.owner_name, t.owner_email, t.owner_slack_id = mem.get("name", cand), mem.get("email", ""), mem.get("slack_user_id", "")
                t.unclear_fields = ",".join(x for x in t.unclear_fields.split(",") if x and x != "owner")
                pending["owner"].remove(tid)
                changed.append(tid)
        content = {int(k): v for k, v in (pending.get("content") or {}).items()}
        if content:
            facts = dict(a.facts)
            if not facts and len({m for v in content.values() for m in v}) == 1 and a.intent["label"] == "GENERAL_DISCUSSION":
                only = next(iter(content.values()))[0]
                if only in ctx_mod.EDITABLE_FIELDS and len(a.clean_text) > 3:
                    facts = {only: [x.strip() for x in re.split(r",|\band\b", a.clean_text) if x.strip()] if only in ctx_mod.LIST_FIELDS else a.clean_text.strip(" .")}
            if facts:
                ctx_mod.merge_facts(db, project, facts, commitment="confirmed", source={"user": speaker, "text": a.clean_text, "via": "clarification"})
                for tid in list(content):
                    t = db.get(Task, tid)
                    if not t:
                        continue
                    route = ex.route_task(db, t)
                    ex.apply_route(t, route)
                    if not route["missing"]:
                        content.pop(tid)
                        changed.append(tid)
                    else:
                        content[tid] = route["missing"]
        if not changed:
            return False
        pending["content"] = content
        still = pending.get("deadline") or pending.get("owner") or content
        set_pending(db, conv, pending if still else None)
        for tid in dict.fromkeys(changed):
            t = db.get(Task, tid)
            if t and not [x for x in t.unclear_fields.split(",") if x in {"owner", "deadline"}] and t.status in {"awaiting_clarification"}:
                t.status = "approved"
        db.flush()
        tasks = [db.get(Task, tid) for tid in dict.fromkeys(changed)]
        blocks = [dv.section("👍 Got it — updated:")]
        for t in tasks:
            blocks += dv.task_card(db, t)
        reply("Updated " + ", ".join(f"#{t.id}" for t in tasks), blocks)
        if auto_execute:
            for t in tasks:
                _maybe_execute(db, conv, t, speaker, reply, out)
        return True
    return False


def _fallback_intent(db: Session, conv: Conversation, a: nlp.MessageAnalysis, reply, out: dict) -> str | None:
    gw = LLMGateway(db, workspace_id=conv.workspace_id, is_demo=conv.is_demo)
    res = gw.complete_json(
        "intent_fallback",
        system="Classify the workplace request into exactly one label: " + ", ".join(intent_mod.LABELS) + '. Reply {"label": "..."}.',
        user=a.clean_text, max_tokens=20,
    )
    if res.ok and res.data.get("label") in intent_mod.LABELS:
        out["intent_fallback"] = {"label": res.data["label"], "outcome": res.outcome}
        return res.data["label"]
    top = [t["label"] for t in a.intent["top"]][:3]
    key = secrets.token_hex(4)
    set_pending(db, conv, {"type": "intent_choice", "key": key, "text": a.clean_text, "speaker": a.owner.get("name") or ""})
    out["clarifying"] = True
    reply(
        f"I'm not sure what you need (best guess {a.intent['label']} at {a.intent['confidence']:.0%}). Which is it?",
        [dv.section(f"🤔 Not sure what you need — classifier confidence {a.intent['confidence']:.0%}" + (f" _(LLM fallback not used: {res.reason})_" if res.reason else "")),
         dv.actions(*[dv.button(lbl.replace("_", " ").title(), "ft_clarify_intent", json.dumps({"key": key, "label": lbl})) for lbl in top])],
    )
    return None


BRAINSTORM_SYSTEM = (
    "Suggest 5 concise, realistic ideas for the topic. JSON: {\"ideas\": [{\"title\": str, \"pitch\": str}]}. "
    "No invented statistics, prices or company names."
)


def _brainstorm(db: Session, conv: Conversation, project: ProjectContext, a: nlp.MessageAnalysis, reply, out: dict) -> None:
    topic = nlp.topic_of(a.clean_text)
    local = brainstorm_local(topic)
    ideas = [{"title": i["title"], "pitch": i["pitch"]} for i in local["ideas"]]
    engine = local["engine"]
    gw = LLMGateway(db, workspace_id=conv.workspace_id, is_demo=conv.is_demo)
    if len(ideas) < 3:
        res = gw.complete_json("brainstorm", system=BRAINSTORM_SYSTEM, user=f"Topic: {topic}", max_tokens=400)
        if res.ok and isinstance(res.data.get("ideas"), list):
            ideas = [i for i in res.data["ideas"] if isinstance(i, dict) and i.get("title")][:5]
            engine = f"LLM ({res.outcome})"
        else:
            engine += f" · LLM not used: {res.reason}"
    key = secrets.token_hex(4)
    set_pending(db, conv, {"type": "ideas", "key": key, "ideas": ideas, "topic": topic})
    lines = [f"*{i + 1}. {x['title']}* — {x['pitch']}" for i, x in enumerate(ideas)]
    qs = "\n".join(f"• {q}" for q in local["questions"][:3])
    blocks = [
        dv.section(f"💡 Ideas for *{topic}*:\n" + "\n".join(lines)),
        dv.context_block(f"Source: {engine}. Starting points from a curated list, not AI-generated. Questions to sharpen the idea:\n{qs}"),
        dv.actions(*[dv.button(f"Pick #{i + 1}", "ft_pick_idea", json.dumps({"key": key, "i": i})) for i in range(min(len(ideas), 5))]),
    ]
    out["brainstorm"] = {"topic": topic, "engine": engine, "ideas": [x["title"] for x in ideas]}
    reply(f"Ideas for {topic}: " + "; ".join(x["title"] for x in ideas), blocks)


def _summarize(db: Session, conv: Conversation, project: ProjectContext, reply) -> None:
    f = ctx_mod.fields_of(project)
    tasks = ctx_mod.conversation_tasks(db, conv)
    lines = [f"*Summary — {project.name or conv.channel_name}* (context v{project.version})"]
    facts = [f"{k}: {', '.join(v) if isinstance(v, list) else v}" for k, v in f.items() if k in ctx_mod.EDITABLE_FIELDS and v]
    if facts:
        lines.append("*Agreed facts*\n" + "\n".join(f"• {x}" for x in facts))
    if f.get("decisions"):
        lines.append("*Decisions*\n" + "\n".join(f"• {d}" for d in f["decisions"][-8:]))
    if tasks:
        lines.append("*Tasks*\n" + "\n".join(f"• {t['owner']} — {t['title']} ({t['deadline'] or 'no deadline'}) · {t['status']}" for t in tasks))
    if f.get("proposals"):
        lines.append("*Open proposals (not decided)*\n" + "\n".join(f"• {p['field']}: {p['value']} ({p['by']})" for p in f["proposals"][-5:]))
    reply("\n".join(lines), [dv.section("\n\n".join(lines)), dv.actions(dv.button("Create summary document", "ft_summary_doc", str(conv.id)))])


# ---------------------------------------------------------------------------
# button actions (real Slack interactions + simulated UI + dashboard)
# ---------------------------------------------------------------------------

def handle_action(
    db: Session,
    *,
    action_id: str,
    value: str,
    actor_id: str = "",
    actor_name: str = "",
    text: str = "",
    conversation_id: int | None = None,
) -> dict[str, Any]:
    actor = speaker_name(actor_id, actor_name)
    res: dict[str, Any] = {"action": action_id, "actor": actor}

    def conv_for_task(t: Task | None) -> Conversation | None:
        return db.get(Conversation, t.conversation_id) if t and t.conversation_id else None

    def say(conv: Conversation | None, text_: str, blocks: list | None = None) -> None:
        if conv is not None:
            res.setdefault("replies", []).append(dv.post(db, conv, text_, blocks))

    if action_id == "ft_execute":
        t = db.get(Task, int(value))
        if not t:
            return {**res, "ok": False, "error": "task not found"}
        r = ex.execute_task(db, t, actor=actor)
        conv = conv_for_task(t)
        if conv:
            _post_execution(db, conv, t, r, lambda s, b=None: say(conv, s, b))
        res.update(r)
    elif action_id == "ft_approve":
        a = db.get(Artifact, int(value))
        if not a:
            return {**res, "ok": False, "error": "artifact not found"}
        r = ex.approve(db, a, actor)
        t = db.get(Task, a.task_id)
        say(conv_for_task(t), ("✅ " + f"{a.kind.title()} v{a.version} approved by {actor}. Task #{t.id} completed; reminders stopped.") if r["ok"] else "⛔ " + r["message"])
        res.update(r)
    elif action_id in {"ft_request_changes", "ft_revise"}:
        a = db.get(Artifact, int(value))
        if not a:
            return {**res, "ok": False, "error": "artifact not found"}
        conv = conv_for_task(db.get(Task, a.task_id))
        if text.strip():
            out: dict[str, Any] = {"actions": []}
            if conv:
                _do_revision(db, conv, a, text, actor, lambda s, b=None: say(conv, s, b), out)
                res.update({"ok": True, **out})
            else:
                res.update(ex.revise(db, a, text, actor=actor))
        else:
            r = ex.request_changes(db, a, "", actor=actor)
            if conv:
                set_pending(db, conv, {"type": "revision_note", "artifact_id": a.id})
            say(conv, f"✏️ {actor} requested changes to {a.kind} v{a.version}. Reply in this thread with what to change (e.g. “make it 6 slides”).")
            res.update(r)
    elif action_id == "ft_regenerate":
        a = db.get(Artifact, int(value))
        if not a:
            return {**res, "ok": False, "error": "artifact not found"}
        t = db.get(Task, a.task_id)
        t.status = "revision_requested"
        r = ex.execute_task(db, t, actor=actor, revision_note="regenerated with current context")
        conv = conv_for_task(t)
        if conv:
            _post_execution(db, conv, t, r, lambda s, b=None: say(conv, s, b))
        res.update(r)
    elif action_id == "ft_assign_manual":
        t = db.get(Task, int(value))
        r = ex.assign_manually(db, t, actor=actor, new_owner=text.strip())
        say(conv_for_task(t), f"🙋 #{t.id} handed to {t.owner_name} as a human task — I'll send reminders until it's marked done.")
        res.update(r)
    elif action_id == "ft_accept":
        t = db.get(Task, int(value))
        t.status = "accepted"
        t.ignored_nudges = 0
        log_event(db, event_type="task_response", detail={"task_id": t.id, "action": "accept", "by": actor}, meeting_id=t.meeting_id)
        say(conv_for_task(t), f"👍 {actor} accepted #{t.id}.")
        res.update({"ok": True, "status": t.status})
    elif action_id == "ft_done":
        t = db.get(Task, int(value))
        if not ex.is_authorized(db, t, actor):
            res.update({"ok": False, "error": "not_authorized"})
            say(conv_for_task(t), f"⛔ {actor} can't close #{t.id} (owner, assigner, organiser or admin only).")
        elif t.execution_mode in {"AI_EXECUTE", "AI_ASSIST"} and ex.latest_artifact(db, t):
            res.update({"ok": False, "error": "use_approve", "message": "AI deliverables complete via Approve."})
        else:
            t.status = "done"
            log_event(db, event_type="status_change", detail={"task_id": t.id, "status": "done", "by": actor}, meeting_id=t.meeting_id)
            say(conv_for_task(t), f"✅ #{t.id} marked done by {actor}. Reminders stopped.")
            res.update({"ok": True, "status": "done"})
    elif action_id in {"ft_confirm_tasks", "ft_dismiss"}:
        conv = db.get(Conversation, conversation_id) if conversation_id else _conv_with_pending(db, "key", value)
        p = get_pending(db, conv) if conv else None
        if not p or p.get("key") != value:
            return {**res, "ok": False, "error": "nothing pending"}
        set_pending(db, conv, None)
        if action_id == "ft_dismiss":
            say(conv, "OK — not creating it.")
            res["ok"] = True
        else:
            fake = nlp.analyze_message(p["text"], speaker=p.get("speaker", ""))
            fake.deadline = datetime.fromisoformat(p["deadline"]) if p.get("deadline") else None
            tasks = create_tasks(db, conv, fake, p["deliverables"], p["owner"], actor)
            _announce_tasks(db, conv, tasks, lambda s, b=None: say(conv, s, b))
            _ask_missing(db, conv, tasks, lambda s, b=None: say(conv, s, b))
            res.update({"ok": True, "tasks_created": [t.id for t in tasks]})
    elif action_id == "ft_pick_idea":
        data = json.loads(value)
        conv = db.get(Conversation, conversation_id) if conversation_id else _conv_with_pending(db, "key", data["key"])
        p = get_pending(db, conv) if conv else None
        if not p or p.get("key") != data["key"]:
            return {**res, "ok": False, "error": "idea list expired"}
        idea = p["ideas"][int(data["i"])]
        project = ctx_mod.get_or_create_for_conversation(db, conv)
        ctx_mod.set_fields(db, project, {"solution": idea["title"]}, source={"user": actor, "text": f"picked idea: {idea['title']}", "via": "brainstorm"})
        ctx_mod.append_list(db, project, "decisions", f"Chose idea: {idea['title']} ({actor})")
        set_pending(db, conv, None)
        say(conv, f"✅ {actor} picked *{idea['title']}* — saved as the project solution (context v{project.version}).")
        res.update({"ok": True, "solution": idea["title"]})
    elif action_id == "ft_summary_doc":
        conv = db.get(Conversation, int(value))
        a = nlp.analyze_message("summarize this discussion", speaker=actor)
        mem = nlp._known_person(actor, []) or {"name": actor}
        tasks = create_tasks(db, conv, a, [{"text": "Meeting summary document", "label": "SUMMARIZE", "confidence": 1.0, "top": []}], {**mem, "method": "requester"}, actor)
        t = tasks[0]
        t.unclear_fields = ",".join(x for x in t.unclear_fields.split(",") if x != "deadline")
        t.status = "approved"
        r = ex.execute_task(db, t, actor=actor)
        _post_execution(db, conv, t, r, lambda s, b=None: say(conv, s, b))
        res.update(r)
    elif action_id == "ft_clarify_intent":
        data = json.loads(value)
        conv = db.get(Conversation, conversation_id) if conversation_id else _conv_with_pending(db, "key", data["key"])
        p = get_pending(db, conv) if conv else None
        if not p or p.get("key") != data["key"]:
            return {**res, "ok": False, "error": "expired"}
        set_pending(db, conv, None)
        label = data["label"]
        project = ctx_mod.get_or_create_for_conversation(db, conv)
        a = nlp.analyze_message(p["text"], speaker=actor)
        if label == "BRAINSTORM":
            _brainstorm(db, conv, project, a, lambda s, b=None: say(conv, s, b), res)
        elif label == "SUMMARIZE":
            _summarize(db, conv, project, lambda s, b=None: say(conv, s, b))
        elif label in intent_mod.DELIVERABLE_LABELS | {"HUMAN_TASK"}:
            mem = nlp._known_person(actor, []) or {"name": actor}
            tasks = create_tasks(db, conv, a, [{"text": p["text"], "label": label, "confidence": 1.0, "top": [{"label": label, "p": 1.0}]}], {**mem, "method": "requester"}, actor)
            _announce_tasks(db, conv, tasks, lambda s, b=None: say(conv, s, b))
        res["ok"] = True
    elif action_id in {"ft_preview", "ft_download"}:
        res["ok"] = True  # URL buttons — Slack opens the link; nothing to do server-side
    else:
        res.update({"ok": False, "error": f"unknown action {action_id}"})
    db.commit()
    return res


def _conv_with_pending(db: Session, field: str, value: str) -> Conversation | None:
    for row in db.query(AppSetting).filter(AppSetting.key.like("pending::%")).all():
        try:
            data = json.loads(row.value or "{}")
        except json.JSONDecodeError:
            continue
        if data.get(field) == value:
            return db.get(Conversation, int(row.key.split("::")[1]))
    return None


def conversation_view(db: Session, conv: Conversation) -> dict[str, Any]:
    project = ctx_mod.get_or_create_for_conversation(db, conv)
    msgs = db.query(ConversationMessage).filter(ConversationMessage.conversation_id == conv.id).order_by(ConversationMessage.id.asc()).all()
    tasks = db.query(Task).filter(Task.conversation_id == conv.id).order_by(Task.id.asc()).all()
    return {
        "id": conv.id,
        "workspace_id": conv.workspace_id,
        "channel_id": conv.channel_id,
        "channel_name": conv.channel_name,
        "thread_ts": conv.thread_ts,
        "simulated": conv.simulated,
        "is_demo": conv.is_demo,
        "meeting_id": conv.meeting_id,
        "project": ctx_mod.summary(project),
        "pending": get_pending(db, conv),
        "messages": [
            {
                "id": m.id,
                "user_id": m.user_id,
                "user_name": m.user_name,
                "text": m.text,
                "is_bot": m.is_bot,
                "intent": m.intent,
                "intent_confidence": round(m.intent_confidence or 0, 4),
                "nlp": json.loads(m.nlp_json) if m.nlp_json else None,
                "blocks": json.loads(m.blocks_json) if m.blocks_json else [],
                "delivery": m.delivery,
                "created_at": m.created_at.isoformat() if m.created_at else "",
            }
            for m in msgs
        ],
        "tasks": [ex.task_summary(db, t) for t in tasks],
        "artifacts": [ex.artifact_to_dict(db, x) for x in conversation_artifacts(db, conv)],
    }
