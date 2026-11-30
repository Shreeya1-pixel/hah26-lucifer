"""Execution router + executor + artifact registry + approvals + revisions.

One shared path for Slack, the simulated Slack UI and the dashboard builders:

    task ──route_task──▶ AI_EXECUTE | AI_ASSIST | HUMAN_EXECUTE
         ──execute_task──▶ template select → content (context + optional 1 LLM call)
                           → render → validate → Artifact(vN) → awaiting_review
         ──approve / request_changes / regenerate / assign_manually──▶ task lifecycle

Task statuses used (legacy ones kept for meeting tasks):
  awaiting_clarification · pending_approval (awaiting approval) · approved/accepted (assigned)
  generating · awaiting_review · revision_requested · done (completed) · failed · slipped (overdue)
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import ARTIFACT_DIR, settings
from app.models import Artifact, Conversation, Meeting, ProjectContext, Task
from app.services.intel import context as ctx_mod
from app.services.intel import registry
from app.services.intel.generators import assist_gen, docx_gen, email_gen, pptx_gen, validate, web_gen
from app.services.intel.generators.common import slug
from app.services.intel.llm_gateway import LLMGateway
from app.services.intel.revisions import describe, parse_revision

# category → (artifact kind, default mode, tool description)
CAPABILITIES: dict[str, tuple[str | None, str, str]] = {
    "CREATE_PRESENTATION": ("presentation", "AI_EXECUTE", "python-pptx deck generator"),
    "CREATE_WEBSITE": ("website", "AI_EXECUTE", "Jinja2 website builder"),
    "CREATE_DOCUMENT": ("document", "AI_EXECUTE", "python-docx document generator"),
    "SUMMARIZE": ("document", "AI_EXECUTE", "meeting-summary document"),
    "DRAFT_EMAIL": ("email", "AI_EXECUTE", "email draft generator (sending needs approval)"),
    "CREATE_SPREADSHEET": ("spreadsheet", "AI_ASSIST", "CSV starter — a human fills in the data"),
    "BRAINSTORM": ("ideas", "AI_ASSIST", "guided brainstorm — a human chooses"),
    "HUMAN_TASK": (None, "HUMAN_EXECUTE", "physical / interpersonal action"),
    "GENERAL_DISCUSSION": (None, "HUMAN_EXECUTE", "no executable deliverable"),
    "REVISE_DELIVERABLE": (None, "HUMAN_EXECUTE", "revision of an existing artifact"),
}
STATUS_LABELS = {
    "awaiting_clarification": "Awaiting clarification",
    "pending_approval": "Awaiting approval",
    "approved": "Assigned",
    "accepted": "Assigned",
    "generating": "Generating",
    "awaiting_review": "Awaiting review",
    "revision_requested": "Revision requested",
    "done": "Completed",
    "failed": "Failed",
    "slipped": "Overdue",
    "escalated": "Escalated",
    "blocked": "Blocked",
    "declined": "Declined",
}
CLOSED = {"done", "declined"}
ENRICHABLE = {"tagline", "problem", "solution", "features", "benefits", "objectives", "audience", "implementation"}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def spec_of(task: Task) -> dict[str, Any]:
    try:
        return json.loads(task.spec_json or "{}")
    except json.JSONDecodeError:
        return {}


def set_spec(task: Task, **updates: Any) -> dict[str, Any]:
    s = spec_of(task)
    s.update({k: v for k, v in updates.items() if v is not None})
    task.spec_json = json.dumps(s, ensure_ascii=False, default=str)
    return s


def status_label(task: Task) -> str:
    base = STATUS_LABELS.get(task.status, task.status.replace("_", " ").title())
    if task.deadline and task.deadline < datetime.utcnow() and task.status not in CLOSED and task.status != "slipped":
        return f"{base} · Overdue"
    return base


def is_overdue(task: Task) -> bool:
    return bool(task.deadline and task.deadline < datetime.utcnow() and task.status not in CLOSED)


def project_for(db: Session, task: Task) -> ProjectContext | None:
    return db.get(ProjectContext, task.project_id) if task.project_id else None


def conversation_for(db: Session, task: Task) -> Conversation | None:
    return db.get(Conversation, task.conversation_id) if task.conversation_id else None


def latest_artifact(db: Session, task: Task) -> Artifact | None:
    return db.query(Artifact).filter(Artifact.task_id == task.id).order_by(Artifact.id.desc()).first()


def fields_for_task(db: Session, task: Task) -> dict[str, Any]:
    p = project_for(db, task)
    conv = conversation_for(db, task)
    f = ctx_mod.generation_fields(db, p, conv)
    f["_provenance"] = ctx_mod.provenance_of(p) if p else {}
    if not conv and task.meeting_id:
        m = db.get(Meeting, task.meeting_id)
        if m and m.transcript:
            f["conversation"] = [{"user": "", "text": ln} for ln in m.transcript.splitlines() if ln.strip()][:200]
            f["tasks"] = ctx_mod.conversation_tasks(db, None, None) or [
                {"owner": t.owner_name, "title": t.title, "deadline": t.deadline.strftime("%a %d %b") if t.deadline else "", "status": t.status}
                for t in m.tasks
            ]
            f.setdefault("name", m.title)
    if task.category == "SUMMARIZE":
        f.setdefault("name", (p.name if p else "") or "Discussion")
    return f


# ---------------------------------------------------------------------------
# routing
# ---------------------------------------------------------------------------

def route_task(db: Session, task: Task, *, fields: dict[str, Any] | None = None, template_override: str | None = None) -> dict[str, Any]:
    """Decide execution mode from real capabilities + available data."""
    cat = task.category or "HUMAN_TASK"
    kind, mode, tool = CAPABILITIES.get(cat, (None, "HUMAN_EXECUTE", "unknown"))
    out: dict[str, Any] = {"category": cat, "kind": kind, "mode": mode, "tool": tool, "template": None, "missing": [], "ready": False, "reasons": []}
    if kind is None:
        out["reasons"].append("requires human action or an unsupported capability")
        return out
    fields = fields if fields is not None else fields_for_task(db, task)
    spec = spec_of(task)
    if cat == "DRAFT_EMAIL":
        er = email_gen.parse_email_request(spec.get("request_text") or task.title)
        if er.get("recipient"):
            fields = {**fields, "recipient": er["recipient"]}
        if er.get("ask"):
            fields = {**fields, "ask": er["ask"]}
        spec = {**er, **spec}
    if cat == "SUMMARIZE":
        override = template_override or "doc_meeting_summary"
    else:
        override = template_override or task.template_id or spec.get("template_override")
    sel = registry.select_template(
        cat,
        request_text=spec.get("request_text") or task.title,
        fields=fields,
        website_type=spec.get("website_type"),
        override=override,
    )
    t = sel["template"]
    out["template"] = t["id"] if t else None
    out["template_ranking"] = sel["ranking"][:4]
    out["template_reason"] = sel["reason"]
    if t is None:
        out["mode"] = "HUMAN_EXECUTE"
        out["reasons"].append("no template available")
        return out
    out["missing"] = registry.missing_required(t, fields)
    if task.category_confidence and task.category_confidence < _threshold() and mode == "AI_EXECUTE":
        out["mode"] = "AI_ASSIST"
        out["reasons"].append(f"classifier confidence {task.category_confidence:.2f} below threshold — human confirms the deliverable type")
    out["ready"] = not out["missing"]
    if out["missing"]:
        out["reasons"].append("missing required content: " + ", ".join(out["missing"]))
    if cat == "DRAFT_EMAIL":
        out["reasons"].append("drafting is automatic; sending always needs explicit approval")
    return out


def _threshold() -> float:
    from app.services.intel import intent

    return settings.intent_confidence_threshold or intent._load_bundle()["meta"].get("threshold", 0.25)


def apply_route(task: Task, route: dict[str, Any]) -> None:
    task.execution_mode = route["mode"]
    if route.get("template"):
        task.template_id = route["template"]
    fields = [x for x in (task.unclear_fields or "").split(",") if x and not x.startswith("content:")]
    fields += [f"content:{m}" for m in route.get("missing", [])]
    task.unclear_fields = ",".join(dict.fromkeys(fields))


# ---------------------------------------------------------------------------
# LLM enrichment (HYBRID): ONE structured call per deliverable, missing fields only
# ---------------------------------------------------------------------------

ENRICH_SYSTEM = (
    "You fill ONLY the requested missing fields for a workplace deliverable, grounded strictly in the "
    "provided project facts and discussion. Never invent numbers, prices, names, testimonials or contact "
    "details. If something cannot be grounded, return an empty value. Respond with a JSON object whose keys "
    "are exactly the requested field names; list fields are arrays of short strings."
)


def enrich_missing(db: Session, task: Task, fields: dict[str, Any], missing: list[str]) -> dict[str, Any]:
    wanted = [m for m in missing if m in ENRICHABLE]
    if not wanted or len(wanted) != len(missing):
        return {"ok": False, "reason": "missing fields are not safely enrichable (" + ", ".join(m for m in missing if m not in ENRICHABLE) + ")" if missing else "nothing missing"}
    facts = {k: v for k, v in fields.items() if not k.startswith("_") and k not in {"conversation", "tasks", "keywords"} and v}
    convo = "\n".join(f"{m['user']}: {m['text']}" for m in (fields.get("conversation") or [])[-40:])
    user = json.dumps({"deliverable": task.category, "missing_fields": wanted, "facts": facts}, ensure_ascii=False) + "\n\nDiscussion:\n" + convo
    p = project_for(db, task)
    gw = LLMGateway(db, workspace_id=p.workspace_id if p else "", task_id=task.id, is_demo=task.is_demo)
    res = gw.complete_json("content_enrichment", system=ENRICH_SYSTEM, user=user, context_version=str(p.version if p else 0))
    if not res.ok:
        return {"ok": False, "reason": res.reason, "outcome": res.outcome}
    filled = {k: res.data.get(k) for k in wanted if res.data.get(k)}
    if set(filled) != set(wanted):
        return {"ok": False, "reason": "model could not ground all missing fields", "outcome": res.outcome, "partial": filled}
    return {"ok": True, "filled": filled, "outcome": res.outcome}


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def _version_dir(lineage: str, version: int) -> Path:
    return ARTIFACT_DIR / lineage / f"v{version}"


def _render(task: Task, template: dict[str, Any], fields: dict[str, Any], overrides: dict[str, Any], lineage: str, version: int) -> dict[str, Any]:
    kind = template["kind"]
    vdir = _version_dir(lineage, version)
    if vdir.exists():
        shutil.rmtree(vdir)
    base = slug(str(fields.get("name") or task.title))
    owner = task.owner_name or ""
    rules = template.get("validation", {})
    if kind == "presentation":
        path = vdir / f"{base}-deck-v{version}.pptx"
        meta = pptx_gen.render(registry.load_spec(template), fields, path, overrides=overrides, owner=owner)
        check = validate.validate_pptx(path, rules)
        return {"file": path, "zip": None, "meta": meta, "validation": check}
    if kind == "website":
        site = vdir / "site"
        meta = web_gen.render(template, fields, site, overrides=overrides, version=version)
        z = web_gen.make_zip(site, vdir / f"{base}-website-v{version}.zip")
        check = validate.validate_site(site, rules, z)
        return {"file": site / "index.html", "zip": z, "meta": meta, "validation": check}
    if kind == "document":
        path = vdir / f"{base}-{template['id'].removeprefix('doc_')}-v{version}.docx"
        meta = docx_gen.render(registry.load_spec(template), fields, path, overrides=overrides, owner=owner)
        check = validate.validate_docx(path, rules)
        return {"file": path, "zip": None, "meta": meta, "validation": check}
    if kind == "email":
        spec = {**email_gen.parse_email_request(spec_of(task).get("request_text") or task.title), **spec_of(task)}
        draft = email_gen.render(template, fields, vdir, spec=spec, owner=owner,
                                 deadline=task.deadline.strftime("%A %d %B") if task.deadline else "", tone=overrides.get("tone", ""))
        if overrides.get("tone") in {"formal", "friendly", "concise"}:
            draft = apply_tone(draft, overrides["tone"])
            (vdir / "email.json").write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
        if overrides.get("edited"):
            draft.update({k: v for k, v in overrides["edited"].items() if k in {"subject", "body", "to_email", "to_name"}})
            (vdir / "email.json").write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
        check = validate.validate_email(vdir / "email.json", rules)
        return {"file": vdir / "email.json", "zip": None, "meta": draft, "validation": check}
    if kind == "spreadsheet":
        path = vdir / f"{base}-tracker-v{version}.csv"
        meta = assist_gen.render_sheet(spec_of(task).get("request_text") or task.title, fields, path)
        check = validate.validate_csv(path, rules)
        return {"file": path, "zip": None, "meta": meta, "validation": check}
    raise ValueError(f"unsupported kind {kind}")


def apply_tone(draft: dict[str, Any], tone: str) -> dict[str, Any]:
    """Local, deterministic tone variants (no LLM)."""
    body = draft["body"]
    name = draft.get("to_name") or "there"
    if tone == "formal":
        body = re.sub(r"^(Hi|Hello|Hey)\s+([^,\n]+),", r"Dear \2,", body, flags=re.M)
        body = re.sub(r"(?m)^(Best|Thanks|Cheers),?$", "Kind regards,", body)
    elif tone == "friendly":
        body = re.sub(r"^Dear\s+([^,\n]+),", r"Hi \1,", body, flags=re.M)
        body = re.sub(r"(?m)^(Kind regards|Best regards),?$", "Thanks so much,", body)
    elif tone == "concise":
        body = "\n".join(ln for ln in body.splitlines() if not ln.startswith("For context"))
    return {**draft, "body": body, "tone": tone, "to_name": name if draft.get("to_name") else draft.get("to_name", "")}


def artifact_urls(a: Artifact) -> dict[str, str]:
    base = settings.base_url.rstrip("/")
    urls = {"dashboard": f"{base}/#artifact-{a.id}", "download": f"{base}/api/artifacts/{a.id}/download"}
    if a.kind == "website":
        urls["preview"] = f"{base}/preview/{a.id}/index.html"
        urls["preview_page"] = f"{base}/api/artifacts/{a.id}/preview"
    else:
        urls["preview_page"] = f"{base}/api/artifacts/{a.id}/preview"
    return urls


def artifact_to_dict(db: Session, a: Artifact) -> dict[str, Any]:
    p = db.get(ProjectContext, a.project_id) if a.project_id else None
    t = db.get(Task, a.task_id)
    return {
        "id": a.id,
        "task_id": a.task_id,
        "task_title": t.title if t else "",
        "task_status": t.status if t else "",
        "lineage_id": a.lineage_id,
        "version": a.version,
        "kind": a.kind,
        "template_id": a.template_id,
        "template_name": (registry.get(a.template_id) or {}).get("name", a.template_id),
        "execution_mode": a.execution_mode,
        "project_id": a.project_id,
        "project_name": (p.name if p else ""),
        "context_version": a.context_version,
        "context_stale": bool(p and p.version > a.context_version),
        "conversation_id": a.conversation_id,
        "meeting_id": a.meeting_id,
        "owner_name": a.owner_name,
        "deadline": a.deadline.isoformat() if a.deadline else None,
        "approval_status": a.approval_status,
        "approved_by": a.approved_by,
        "revision_note": a.revision_note,
        "generated_by": a.generated_by,
        "llm_calls": a.llm_calls,
        "validation": json.loads(a.validation_json or "{}"),
        "content": json.loads(a.content_json or "{}"),
        "overrides": json.loads(a.overrides_json or "{}"),
        "file_name": Path(a.file_path).name if a.file_path else "",
        "urls": artifact_urls(a),
        "is_demo": a.is_demo,
        "created_at": a.created_at.isoformat() if a.created_at else "",
    }


# ---------------------------------------------------------------------------
# execute
# ---------------------------------------------------------------------------

def execute_task(
    db: Session,
    task: Task,
    *,
    actor: str = "",
    template_override: str | None = None,
    overrides: dict[str, Any] | None = None,
    revision_note: str = "",
    allow_llm: bool = True,
) -> dict[str, Any]:
    """Generate (or regenerate) the deliverable for a task. Never invents missing facts."""
    if task.status in CLOSED:
        return {"ok": False, "status": task.status, "message": "Task is already closed."}
    fields = fields_for_task(db, task)
    route = route_task(db, task, fields=fields, template_override=template_override)
    apply_route(task, route)
    if route["kind"] is None:
        db.commit()
        return {"ok": False, "status": task.status, "route": route, "message": "Human task — tracked with reminders, nothing to generate."}
    if route["kind"] == "ideas":
        db.commit()
        return {"ok": False, "status": task.status, "route": route, "message": "Brainstorm tasks are answered in the conversation."}

    template = registry.get(route["template"])
    prev = latest_artifact(db, task)
    if template_override and prev:
        prev_over = json.loads(prev.overrides_json or "{}")
    else:
        prev_over = json.loads(prev.overrides_json or "{}") if prev else {}
    merged_over = {**prev_over, **(overrides or {})}
    if route["kind"] == "presentation" and spec_of(task).get("slide_count") and "slide_count" not in merged_over:
        merged_over["slide_count"] = spec_of(task)["slide_count"]
    if route["kind"] == "email":
        er = email_gen.parse_email_request(spec_of(task).get("request_text") or task.title)
        fields.update({k: v for k, v in er.items() if k in {"recipient", "ask"}})

    llm_used = 0
    enriched: dict[str, Any] = {}
    if route["missing"]:
        enrich = enrich_missing(db, task, fields, route["missing"]) if allow_llm else {"ok": False, "reason": "LLM disabled for this run"}
        if enrich.get("outcome") == "called":
            llm_used = 1
        if enrich.get("ok"):
            enriched = enrich["filled"]
            fields.update(enriched)
        else:
            task.status = "awaiting_clarification"
            log_event(db, event_type="execution_needs_clarification",
                      detail={"task_id": task.id, "missing": route["missing"], "llm": enrich.get("reason")}, meeting_id=task.meeting_id)
            db.commit()
            return {
                "ok": False,
                "status": task.status,
                "route": route,
                "missing": route["missing"],
                "llm": enrich,
                "message": "Need: " + ", ".join(route["missing"]) + ". " + (enrich.get("reason") or ""),
            }

    task.status = "generating"
    db.flush()
    lineage = prev.lineage_id if prev else f"a{task.id}-{secrets.token_hex(3)}"
    version = (prev.version + 1) if prev else 1
    p = project_for(db, task)
    try:
        r = _render(task, template, fields, merged_over, lineage, version)
    except Exception as exc:  # noqa: BLE001
        task.status = "failed"
        log_event(db, event_type="execution_failed", detail={"task_id": task.id, "error": str(exc)}, meeting_id=task.meeting_id, success=False)
        db.commit()
        return {"ok": False, "status": "failed", "route": route, "message": f"Generation failed: {exc}"}

    content = {k: v for k, v in fields.items() if not k.startswith("_") and k not in {"conversation"}}
    if enriched:
        content["_ai_enriched_fields"] = sorted(enriched)
    a = Artifact(
        task_id=task.id,
        lineage_id=lineage,
        version=version,
        kind=template["kind"],
        template_id=template["id"],
        execution_mode=task.execution_mode,
        project_id=task.project_id,
        context_version=p.version if p else 0,
        conversation_id=task.conversation_id,
        meeting_id=task.meeting_id,
        owner_name=task.owner_name,
        deadline=task.deadline,
        file_path=str(r["file"].relative_to(ARTIFACT_DIR)),
        zip_path=str(r["zip"].relative_to(ARTIFACT_DIR)) if r["zip"] else "",
        content_json=json.dumps({"fields": content, "render": r["meta"]}, ensure_ascii=False, default=str),
        overrides_json=json.dumps(merged_over, ensure_ascii=False),
        validation_json=json.dumps(r["validation"], ensure_ascii=False),
        approval_status="pending_review" if r["validation"]["ok"] else "invalid",
        revision_note=revision_note,
        generated_by="local+llm" if enriched else "local",
        llm_calls=llm_used,
        is_demo=task.is_demo,
    )
    db.add(a)
    if prev and prev.approval_status == "pending_review":
        prev.approval_status = "superseded"
    task.status = "awaiting_review" if r["validation"]["ok"] else "failed"
    task.template_id = template["id"]
    db.flush()
    log_event(
        db,
        event_type="artifact_generated",
        detail={"task_id": task.id, "artifact_id": a.id, "kind": a.kind, "template": a.template_id, "version": version,
                "valid": r["validation"]["ok"], "llm_calls": llm_used, "actor": actor},
        meeting_id=task.meeting_id,
    )
    db.commit()
    db.refresh(a)
    return {"ok": r["validation"]["ok"], "status": task.status, "route": route, "artifact": artifact_to_dict(db, a), "llm_calls": llm_used}


# ---------------------------------------------------------------------------
# approvals & revisions
# ---------------------------------------------------------------------------

def authorized_approvers(db: Session, task: Task) -> set[str]:
    names: set[str] = set()
    for v in (task.owner_name, task.owner_email, task.owner_slack_id, task.assigned_by):
        if v:
            names.add(v.strip().lower())
    m = db.get(Meeting, task.meeting_id) if task.meeting_id else None
    if m:
        names |= {m.organiser_name.strip().lower(), m.organiser_email.strip().lower()}
    names |= {x.strip().lower() for x in settings.approver_admins.split(",") if x.strip()}
    return {n for n in names if n}


def is_authorized(db: Session, task: Task, approver: str) -> bool:
    a = (approver or "").strip().lower()
    if not a:
        return False
    from app.services.intel.nlp import member_by_name, member_by_slack_id

    ok = authorized_approvers(db, task)
    if a in ok:
        return True
    mem = member_by_slack_id(approver) or member_by_name(approver)
    return bool(mem and {mem.get("name", "").lower(), mem.get("email", "").lower(), mem.get("slack_user_id", "").lower()} & ok)


def approve(db: Session, artifact: Artifact, approver: str) -> dict[str, Any]:
    task = db.get(Task, artifact.task_id)
    if not is_authorized(db, task, approver):
        log_event(db, event_type="approval_denied", detail={"artifact_id": artifact.id, "by": approver}, meeting_id=task.meeting_id, success=False)
        db.commit()
        return {"ok": False, "error": "not_authorized",
                "message": f"{approver or 'Unknown user'} cannot approve this. Allowed: task owner, assigner, organiser or an admin."}
    if artifact.approval_status == "invalid":
        return {"ok": False, "error": "invalid_artifact", "message": "This version failed validation and cannot be approved."}
    latest = latest_artifact(db, task)
    if latest and latest.id != artifact.id:
        return {"ok": False, "error": "not_latest", "message": f"Approve the latest version (v{latest.version})."}
    artifact.approval_status = "approved"
    artifact.approved_by = approver
    task.status = "done"
    task.ignored_nudges = 0
    log_event(db, event_type="artifact_approved", detail={"artifact_id": artifact.id, "task_id": task.id, "by": approver}, meeting_id=task.meeting_id)
    db.commit()
    return {"ok": True, "task_status": task.status, "artifact": artifact_to_dict(db, artifact)}


def revise(db: Session, artifact: Artifact, text: str, *, actor: str = "", allow_llm: bool = True) -> dict[str, Any]:
    """Apply a natural-language revision via structured field updates, then re-render."""
    task = db.get(Task, artifact.task_id)
    ops = parse_revision(text)
    source = "local-nlp"
    if not ops and allow_llm:
        ops, source = _llm_revision_ops(db, task, text)
    need = [o for o in ops if o["op"] == "need_value"]
    if need or not ops:
        task.status = "revision_requested"
        artifact.revision_note = text
        db.commit()
        q = (f"What should the new {need[0]['field']} be?" if need else
             "I couldn't turn that into a specific change. Try e.g. “change the colour to blue”, “add a features section”, “make it 6 slides”.")
        return {"ok": False, "status": task.status, "question": q, "ops": ops}

    p = project_for(db, task)
    overrides = json.loads(artifact.overrides_json or "{}")
    shared_changed: list[str] = []
    template_override = None
    for o in ops:
        if o["op"] == "set_colors" and p:
            shared_changed += ctx_mod.set_fields(db, p, {"brand_colors": o["value"]}, source={"user": actor, "text": text, "via": "revision"})
        elif o["op"] == "set_field" and p:
            shared_changed += ctx_mod.set_fields(db, p, {o["field"]: o["value"]}, source={"user": actor, "text": text, "via": "revision"})
        elif o["op"] == "set_slide_count":
            cur = len((json.loads(artifact.content_json or "{}").get("render") or {}).get("slides") or [])
            overrides["slide_count"] = max(cur - 1, 2) if o["value"] == "fewer" else int(o["value"])
        elif o["op"] == "set_theme":
            overrides["theme"] = o["value"]
        elif o["op"] == "remove_section":
            overrides["removed_sections"] = sorted(set(overrides.get("removed_sections") or []) | {o["value"]})
        elif o["op"] == "add_section":
            sec = o["value"]
            overrides["removed_sections"] = [s for s in overrides.get("removed_sections") or [] if s != sec]
            fields = fields_for_task(db, task)
            data_key = {"features": "features", "pricing": "pricing", "contact": "contact_email", "benefits": "benefits",
                        "audience": "audience", "problem": "problem", "timeline": "timeline", "schedule": "timeline"}.get(sec, sec)
            if data_key in ctx_mod.EDITABLE_FIELDS and not fields.get(data_key):
                task.status = "revision_requested"
                artifact.revision_note = text
                db.commit()
                return {"ok": False, "status": task.status, "question": f"To add a {sec} section I need its content — what should it say? (I won't invent it.)", "ops": ops}
        elif o["op"] == "set_tone":
            overrides["tone"] = o["value"]
        elif o["op"] == "switch_template":
            tmpl = registry.get(o["value"])
            if tmpl and tmpl["kind"] == artifact.kind:
                template_override = o["value"]
                task.template_id = o["value"]
    db.flush()
    log_event(db, event_type="revision_parsed", detail={"artifact_id": artifact.id, "ops": ops, "source": source, "shared_changed": shared_changed}, meeting_id=task.meeting_id)
    task.status = "revision_requested"
    res = execute_task(db, task, actor=actor, template_override=template_override, overrides=overrides,
                       revision_note=f"{text} [{describe(ops)}]", allow_llm=False)
    res["ops"] = ops
    res["parsed_by"] = source
    res["shared_changed"] = shared_changed
    return res


REVISION_SYSTEM = (
    "Convert a revision request for a workplace deliverable into JSON {\"ops\": [...]}. Allowed ops: "
    "{\"op\":\"set_colors\",\"value\":[colour names]}, {\"op\":\"set_slide_count\",\"value\":int}, "
    "{\"op\":\"set_theme\",\"value\":\"dark\"|\"light\"}, {\"op\":\"add_section\",\"value\":name}, "
    "{\"op\":\"remove_section\",\"value\":name}, {\"op\":\"set_tone\",\"value\":\"formal\"|\"friendly\"|\"concise\"}, "
    "{\"op\":\"set_field\",\"field\":name|tagline|audience|problem|solution|pricing,\"value\":string}. "
    "Use only values stated in the request. Return {\"ops\": []} if unclear."
)


def _llm_revision_ops(db: Session, task: Task, text: str) -> tuple[list[dict[str, Any]], str]:
    p = project_for(db, task)
    gw = LLMGateway(db, workspace_id=p.workspace_id if p else "", task_id=task.id, is_demo=task.is_demo)
    res = gw.complete_json("revision_parse", system=REVISION_SYSTEM, user=text, max_tokens=200)
    if not res.ok:
        return [], f"local-nlp (llm {res.outcome})"
    allowed = {"set_colors", "set_slide_count", "set_theme", "add_section", "remove_section", "set_tone", "set_field"}
    ops = [o for o in res.data.get("ops", []) if isinstance(o, dict) and o.get("op") in allowed]
    return ops, "llm"


def request_changes(db: Session, artifact: Artifact, note: str, *, actor: str = "") -> dict[str, Any]:
    if note.strip():
        return revise(db, artifact, note, actor=actor)
    task = db.get(Task, artifact.task_id)
    task.status = "revision_requested"
    artifact.approval_status = "changes_requested"
    db.commit()
    return {"ok": True, "status": task.status, "question": "What should change?"}


def assign_manually(db: Session, task: Task, *, actor: str = "", new_owner: str = "") -> dict[str, Any]:
    """Hand the task back to a human (keeps original owner unless one is given)."""
    if new_owner:
        from app.services.intel.nlp import member_by_name

        m = member_by_name(new_owner)
        task.owner_name = (m or {}).get("name", new_owner)
        task.owner_email = (m or {}).get("email", "")
        task.owner_slack_id = (m or {}).get("slack_user_id", "")
    task.execution_mode = "HUMAN_EXECUTE"
    task.status = "approved"
    task.ignored_nudges = 0
    log_event(db, event_type="assigned_manually", detail={"task_id": task.id, "by": actor, "owner": task.owner_name}, meeting_id=task.meeting_id)
    db.commit()
    return {"ok": True, "status": task.status, "mode": task.execution_mode, "owner": task.owner_name}


def task_summary(db: Session, t: Task) -> dict[str, Any]:
    a = latest_artifact(db, t)
    return {
        "id": t.id,
        "title": t.title,
        "owner_name": t.owner_name,
        "owner_email": t.owner_email,
        "owner_slack_id": t.owner_slack_id,
        "deadline": t.deadline.isoformat() if t.deadline else None,
        "status": t.status,
        "status_label": status_label(t),
        "overdue": is_overdue(t),
        "category": t.category,
        "category_confidence": round(t.category_confidence or 0, 4),
        "execution_mode": t.execution_mode,
        "template_id": t.template_id,
        "unclear_fields": [x for x in (t.unclear_fields or "").split(",") if x],
        "project_id": t.project_id,
        "conversation_id": t.conversation_id,
        "meeting_id": t.meeting_id,
        "assigned_by": t.assigned_by,
        "source_quote": t.source_quote,
        "spec": spec_of(t),
        "latest_artifact": artifact_to_dict(db, a) if a else None,
        "is_demo": t.is_demo,
        "nudges": len(t.nudges),
    }
