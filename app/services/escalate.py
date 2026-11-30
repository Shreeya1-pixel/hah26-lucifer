from __future__ import annotations

from sqlalchemy.orm import Session

from app.audit import log_event
from app.models import Escalation, Meeting, Task
from app.services.notify import notify_person


def escalate_task(
    db: Session,
    task: Task,
    *,
    reason: str,
    correlation_id: str | None = None,
) -> dict:
    meeting = db.get(Meeting, task.meeting_id)
    esc = Escalation(task_id=task.id, reason=reason)
    db.add(esc)
    task.status = "escalated"
    body = (
        f"Escalation for meeting '{meeting.title if meeting else task.meeting_id}'.\n"
        f"Task: {task.title}\n"
        f"Owner: {task.owner_name} <{task.owner_email}>\n"
        f"Reason: {reason}\n"
        f"Source quote: {task.source_quote}\n"
    )
    refs = notify_person(
        meeting.organiser_email if meeting else "organiser@example.com",
        f"Escalation: {task.title}",
        body,
        db=db,
    )
    log_event(
        db,
        event_type="escalation",
        detail={"task_id": task.id, "reason": reason, "refs": refs},
        meeting_id=task.meeting_id,
        correlation_id=correlation_id,
    )
    db.commit()
    db.refresh(esc)
    return {"id": esc.id, "reason": reason, "refs": refs}