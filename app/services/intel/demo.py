"""EcoLoop signature demo — a simulated Slack channel driven through the REAL services.

Every step calls ``workspace.handle_message`` / ``workspace.handle_action``
(the same functions behind /api/slack/events and /api/slack/interactions), the
real ML classifier, NLP extractor, template registry, generators, validators,
reminder service and LLM gateway. Nothing is hard-coded as "successful": the
returned report is read back from the database after the run.

Delivery is labelled ``simulated`` (no Slack credentials needed).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import Artifact, Conversation, LLMUsage, Task
from app.services import nudge as nudge_svc
from app.services.intel import context as ctx_mod
from app.services.intel import execution as ex
from app.services.intel import workspace as ws

CHANNEL = "#ecoloop-demo"
WORKSPACE = "T_DEMO"

# (speaker, message) — mentions use Slack-style <@ID> where a real client would
DISCUSSION: list[tuple[str, str]] = [
    ("Priya", "<@U_FOLLOWTHROUGH_BOT>, suggest ideas for a sustainable campus startup."),
    ("Rahul", "Let's choose a recycling rewards platform."),
    ("Priya", "Students should scan QR codes, earn points and compete on a leaderboard."),
    ("Sarah", "Our target audience is university students."),
    ("Ahmed", "The main problem is low recycling participation on campus."),
    ("Rahul", "Our solution is QR-based recycling rewards."),
    ("Neelima", "Let's call it EcoLoop. Brand colors will be green and white."),
    ("Priya", "Features: points, leaderboard and rewards."),
    ("Sarah", "Maybe we could partner with the campus cafe later?"),
]
ASSIGNMENTS: list[tuple[str, str]] = [
    ("Noah", "<@U_NEELIMA_DEMO> create a startup pitch deck for EcoLoop by tomorrow."),
    ("Noah", "Rahul, build a startup landing page by Thursday."),
    ("Noah", "Sarah, draft an email to the university administration proposing the pilot by Wednesday."),
    ("Noah", "Ahmed, visit the campus facilities office by Friday."),
]
BOT_ID = "U_FOLLOWTHROUGH_BOT"


def _say(db: Session, speaker: str, text: str, **kw: Any) -> dict[str, Any]:
    from app.services.intel import nlp

    mem = nlp.member_by_name(speaker) or {}
    return ws.handle_message(
        db,
        workspace_id=WORKSPACE,
        channel_id="SIM-ecoloop-demo",
        channel_name=CHANNEL,
        text=text,
        user_id=mem.get("slack_user_id", ""),
        user_name=mem.get("name", speaker),
        simulated=True,
        is_demo=True,
        bot_user_id=BOT_ID,
        **kw,
    )


def run_ecoloop(db: Session, *, full: bool = True, reset: bool = True) -> dict[str, Any]:
    if reset:
        from app.api_intel import reset_demo

        reset_demo(db)
    calls_before = db.query(LLMUsage).filter(LLMUsage.outcome == "called").count()
    steps: list[dict[str, Any]] = []

    # 1–2. Discussion → NLP + shared context
    for speaker, text in DISCUSSION:
        r = _say(db, speaker, text)
        a = r["analysis"]
        steps.append({
            "step": "message", "speaker": speaker, "text": a["clean_text"], "intent": a["intent"]["label"],
            "confidence": a["intent"]["confidence"], "commitment": a["commitment"], "context_applied": r.get("context", {}).get("applied", []),
            "context_proposed": r.get("context", {}).get("proposed", []), "brainstorm": r.get("brainstorm"),
        })
    conv_id = r["conversation_id"]
    conv = db.get(Conversation, conv_id)
    project = ctx_mod.get_or_create_for_conversation(db, conv)

    # 3–5. Assignments → ML classification per deliverable, routing, template selection
    task_ids: list[int] = []
    for speaker, text in ASSIGNMENTS:
        r = _say(db, speaker, text)
        task_ids += r.get("tasks_created", [])
        steps.append({"step": "assignment", "speaker": speaker, "text": r["analysis"]["clean_text"], "tasks_created": r.get("tasks_created", []),
                      "owner": r["analysis"]["owner"], "deadline": r["analysis"]["deadline"],
                      "deliverables": [{"label": d["label"], "confidence": d["confidence"], "text": d["text"]} for d in r["analysis"]["deliverables"]]})

    # 6–9. Owners press Execute for AI tasks (same action as the Slack button)
    for tid in task_ids:
        t = db.get(Task, tid)
        if t.execution_mode in {"AI_EXECUTE", "AI_ASSIST"}:
            res = ws.handle_action(db, action_id="ft_execute", value=str(tid), actor_name=t.owner_name)
            steps.append({"step": "execute", "task_id": tid, "owner": t.owner_name, "ok": res.get("ok"), "status": res.get("status"),
                          "artifact_id": (res.get("artifact") or {}).get("id"), "template": (res.get("artifact") or {}).get("template_id"),
                          "message": res.get("message")})
        else:
            res = ws.handle_action(db, action_id="ft_accept", value=str(tid), actor_name=t.owner_name)
            steps.append({"step": "human_task_accepted", "task_id": tid, "owner": t.owner_name, "mode": t.execution_mode})

    # 11. Execution-aware reminders for every open task (forced: bypasses quiet hours/daily cap for the demo)
    for tid in task_ids:
        t = db.get(Task, tid)
        nr = nudge_svc.maybe_nudge_task(db, t, force=True)
        last = t.nudges[-1].message if t.nudges else ""
        steps.append({"step": "reminder", "task_id": tid, "mode": t.execution_mode, "sent": nr.get("sent"), "message": last[:220]})

    if full:
        # Shared-context change: a tagline is agreed → later revisions pick it up
        r = _say(db, "Priya", "Our tagline is Recycle. Earn. Repeat.")
        steps.append({"step": "context_update", "applied": r.get("context", {}).get("applied", []), "version": r.get("context", {}).get("version")})
        deck_task = next(db.get(Task, t) for t in task_ids if db.get(Task, t).category == "CREATE_PRESENTATION")
        site_task = next(db.get(Task, t) for t in task_ids if db.get(Task, t).category == "CREATE_WEBSITE")
        # 12a. Natural-language revision in the thread (local NLP → structured update)
        r = _say(db, "Neelima", "Make the presentation six slides.")
        deck = ex.latest_artifact(db, deck_task)
        steps.append({"step": "revision", "by": "Neelima", "text": "Make the presentation six slides.", "actions": r.get("actions"),
                      "new_version": deck.version if deck else None})
        r = _say(db, "Rahul", "Use a dark theme on the landing page.")
        site = ex.latest_artifact(db, site_task)
        steps.append({"step": "revision", "by": "Rahul", "text": "Use a dark theme on the landing page.", "actions": r.get("actions"),
                      "new_version": site.version if site else None})
        # 12b. Unauthorised approval is refused; the owner approves
        denied = ws.handle_action(db, action_id="ft_approve", value=str(site.id), actor_name="Ahmed")
        steps.append({"step": "approval_denied", "by": "Ahmed", "ok": denied.get("ok"), "error": denied.get("error")})
        ok = ws.handle_action(db, action_id="ft_approve", value=str(site.id), actor_name="Rahul")
        steps.append({"step": "approved", "by": "Rahul", "ok": ok.get("ok"), "task_status": db.get(Task, site_task.id).status})
        # Reminders stop for completed tasks
        nr = nudge_svc.maybe_nudge_task(db, db.get(Task, site_task.id), force=True)
        steps.append({"step": "reminder_after_completion", "task_id": site_task.id, "sent": nr.get("sent"), "reason": nr.get("reason")})

    db.commit()
    calls_after = db.query(LLMUsage).filter(LLMUsage.outcome == "called").count()
    demo_usage = db.query(LLMUsage).filter(LLMUsage.is_demo.is_(True)).all()
    tasks = [ex.task_summary(db, db.get(Task, t)) for t in task_ids]
    arts = [ex.artifact_to_dict(db, a) for a in db.query(Artifact).filter(Artifact.conversation_id == conv_id).order_by(Artifact.id).all()]
    return {
        "conversation_id": conv_id,
        "channel": CHANNEL,
        "delivery": "simulated (labelled) — same event processing as real Slack",
        "project": ctx_mod.summary(project),
        "tasks": tasks,
        "artifacts": arts,
        "steps": steps,
        "llm": {
            "api_calls_during_demo": calls_after - calls_before,
            "requests_not_sent": {o: sum(1 for u in demo_usage if u.outcome == o) for o in {u.outcome for u in demo_usage} if o != "called"},
            "tokens": sum(u.prompt_tokens + u.completion_tokens for u in demo_usage if u.outcome == "called"),
        },
    }
