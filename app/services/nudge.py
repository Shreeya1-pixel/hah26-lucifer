from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.models import Nudge, Task
from app.services import escalate as escalate_svc
from app.services.notify import notify_person


def in_quiet_hours(now: datetime | None = None) -> bool:
    now = now or datetime.utcnow()
    start = settings.quiet_hours_start
    end = settings.quiet_hours_end
    hour = now.hour
    if start > end:  # e.g. 22 → 8
        return hour >= start or hour < end
    return start <= hour < end


def nudges_today(db: Session, task_id: int, now: datetime | None = None) -> int:
    now = now or datetime.utcnow()
    start = datetime(now.year, now.month, now.day)
    return (
        db.query(Nudge)
        .filter(Nudge.task_id == task_id, Nudge.sent_at >= start, Nudge.skipped_reason == "")
        .count()
    )


def maybe_nudge_task(
    db: Session,
    task: Task,
    *,
    now: datetime | None = None,
    correlation_id: str | None = None,
    force: bool = False,
) -> dict:
    now = now or datetime.utcnow()
    if task.status not in {"accepted", "approved", "blocked", "slipped"}:
        return {"sent": False, "reason": f"status={task.status}"}

    if not force and in_quiet_hours(now):
        row = Nudge(task_id=task.id, sent_at=now, skipped_reason="quiet_hours", message="")
        db.add(row)
        log_event(
            db,
            event_type="nudge_skipped",
            detail={"task_id": task.id, "reason": "quiet_hours"},
            meeting_id=task.meeting_id,
            correlation_id=correlation_id,
        )
        db.commit()
        return {"sent": False, "reason": "quiet_hours"}

    if not force and nudges_today(db, task.id, now) >= settings.nudge_max_per_day:
        row = Nudge(task_id=task.id, sent_at=now, skipped_reason="daily_limit", message="")
        db.add(row)
        log_event(
            db,
            event_type="nudge_skipped",
            detail={"task_id": task.id, "reason": "daily_limit"},
            meeting_id=task.meeting_id,
            correlation_id=correlation_id,
        )
        db.commit()
        return {"sent": False, "reason": "daily_limit"}

    # overdue / approaching
    overdue = bool(task.deadline and task.deadline < now and task.status != "done")
    due = task.deadline.isoformat() if task.deadline else "soon"
    base = settings.base_url.rstrip("/")
    tok = task.accept_token
    open_url = f"{base}/t/{task.id}?token={tok}"
    done_url = f"{base}/api/tasks/{task.id}/reply?token={tok}&text=done"
    blocked_url = f"{base}/api/tasks/{task.id}/reply?token={tok}&text=blocked:%20need%20help"
    msg = (
        f"⏰ Reminder: *{task.title}* is due `{due}`.\n"
        f"Open task: {open_url}\n"
        f"Tap *Mark done* or *Blocked* below.\n"
        f"Quote: _{task.source_quote}_"
    )
    refs = notify_person(
        task.owner_email or "unknown@example.com",
        f"Reminder: {task.title}",
        msg,
        db=db,
        done_url=done_url,
        blocked_url=blocked_url,
    )
    row = Nudge(task_id=task.id, sent_at=now, channel="email+slack", message=msg)
    db.add(row)
    task.ignored_nudges += 1
    if overdue:
        task.status = "slipped"
    log_event(
        db,
        event_type="nudge_sent",
        detail={"task_id": task.id, "refs": refs, "ignored": task.ignored_nudges},
        meeting_id=task.meeting_id,
        correlation_id=correlation_id,
    )
    db.commit()

    if task.ignored_nudges >= settings.nudge_max_ignored:
        esc = escalate_svc.escalate_task(
            db,
            task,
            reason=f"Ignored {task.ignored_nudges} nudges"
            + (f"; blocker={task.blocker_reason}" if task.blocker_reason else ""),
            correlation_id=correlation_id,
        )
        return {"sent": True, "escalated": True, "escalation_id": esc["id"], "refs": refs}

    return {"sent": True, "escalated": False, "refs": refs}


def run_nudge_pass(db: Session, meeting_id: int | None = None) -> list[dict]:
    q = db.query(Task).filter(Task.status.in_(["accepted", "approved", "blocked", "slipped"]))
    if meeting_id:
        q = q.filter(Task.meeting_id == meeting_id)
    results = []
    for task in q.all():
        # nudge if deadline within 48h or overdue
        now = datetime.utcnow()
        if task.deadline and task.deadline - now <= timedelta(hours=48):
            results.append({"task_id": task.id, **maybe_nudge_task(db, task)})
    return results