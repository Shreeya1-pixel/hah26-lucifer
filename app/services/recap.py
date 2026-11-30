from __future__ import annotations

from sqlalchemy.orm import Session

from app.audit import log_event
from app.models import Meeting, Task
from app.schemas import RecapOut
from app.services.notify import notify_person


def build_recap(db: Session, meeting_id: int, *, correlation_id: str | None = None) -> RecapOut:
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        raise ValueError("meeting not found")
    tasks = db.query(Task).filter(Task.meeting_id == meeting_id).all()
    done, slipped, blocked, pending = [], [], [], []
    for t in tasks:
        line = f"{t.title} ({t.owner_name or 'UNCLEAR'})"
        if t.status == "done":
            done.append(line)
        elif t.status in {"slipped", "escalated"}:
            slipped.append(line)
        elif t.status == "blocked":
            blocked.append(f"{line} — {t.blocker_reason or 'no reason'}")
        else:
            pending.append(f"{line} [{t.status}]")

    text = (
        f"Recap before next meeting — {meeting.title}\n\n"
        f"Done ({len(done)}):\n"
        + ("\n".join(f"  ✓ {x}" for x in done) or "  (none)")
        + f"\n\nSlipped / escalated ({len(slipped)}):\n"
        + ("\n".join(f"  ! {x}" for x in slipped) or "  (none)")
        + f"\n\nBlocked ({len(blocked)}):\n"
        + ("\n".join(f"  ✗ {x}" for x in blocked) or "  (none)")
        + f"\n\nStill open ({len(pending)}):\n"
        + ("\n".join(f"  · {x}" for x in pending) or "  (none)")
    )
    notify_person(meeting.organiser_email, f"Recap: {meeting.title}", text, db=db)
    log_event(
        db,
        event_type="recap_generated",
        detail={"done": len(done), "slipped": len(slipped), "blocked": len(blocked)},
        meeting_id=meeting_id,
        correlation_id=correlation_id,
    )
    db.commit()
    return RecapOut(
        meeting_id=meeting_id,
        done=done,
        slipped=slipped,
        blocked=blocked,
        pending=pending,
        text=text,
    )