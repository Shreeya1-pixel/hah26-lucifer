"""FollowThrough chat: post assignment messages + 1:1 texts after a meeting."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.audit import log_event
from app.models import ChatMessage, Meeting, Task
from app.services.notify import notify_person


def _msg_dict(m: ChatMessage) -> dict:
    return {
        "id": m.id,
        "meeting_id": m.meeting_id,
        "kind": m.kind,
        "from_name": m.from_name,
        "to_name": m.to_name,
        "to_email": m.to_email,
        "body": m.body,
        "task_id": m.task_id,
        "created_at": m.created_at.isoformat() + "Z" if m.created_at else "",
    }


def add_message(
    db: Session,
    meeting_id: int,
    *,
    kind: str,
    body: str,
    from_name: str = "FollowThrough",
    to_name: str = "",
    to_email: str = "",
    task_id: int | None = None,
) -> ChatMessage:
    m = ChatMessage(
        meeting_id=meeting_id,
        kind=kind,
        from_name=from_name,
        to_name=to_name,
        to_email=to_email,
        body=body,
        task_id=task_id,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def list_messages(db: Session, meeting_id: int) -> list[dict]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.meeting_id == meeting_id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    return [_msg_dict(r) for r in rows]


def people_from_meeting(db: Session, meeting_id: int) -> list[dict]:
    tasks = db.query(Task).filter(Task.meeting_id == meeting_id).all()
    people: dict[str, dict] = {}
    for t in tasks:
        name = (t.owner_name or "").strip() or "Unassigned"
        if name not in people:
            people[name] = {
                "name": name,
                "email": t.owner_email or "",
                "tasks": [],
            }
        if t.owner_email:
            people[name]["email"] = t.owner_email
        label = t.title
        if t.helper_type == "outreach":
            label = f"Outreach — {t.title}"
        people[name]["tasks"].append({"id": t.id, "title": label, "helper_type": t.helper_type})
    return list(people.values())


def _format_deadline(t: Task) -> str:
    if not t.deadline:
        return "deadline TBD"
    try:
        return t.deadline.strftime("%a %b %d · %H:%M")
    except Exception:  # noqa: BLE001
        return str(t.deadline)


def _meeting_notes_body(meeting: Meeting, tasks: list[Task]) -> str:
    """Longer notes block: transcript kept in chat (trimmed only if huge)."""
    lang = (meeting.language_note or "").strip() or "unspecified"
    lines = [
        f"Meeting notes — {meeting.title}",
        f"Language: {lang}",
        "",
        "—— Transcript ——",
    ]
    transcript = (meeting.transcript or "").strip()
    if not transcript:
        lines.append("(no transcript)")
    else:
        # Keep full notes for typical demos; soft-cap only extreme pastes
        if len(transcript) > 6000:
            transcript = transcript[:6000].rstrip() + "\n… (truncated)"
        lines.append(transcript)

    if tasks:
        lines.append("")
        lines.append("—— Decisions / action items ——")
        for i, t in enumerate(tasks, 1):
            owner = (t.owner_name or "").strip() or "UNCLEAR"
            quote = (t.source_quote or "").strip()
            lines.append(f"{i}. {t.title}")
            lines.append(f"   Owner: {owner} · {_format_deadline(t)}")
            if quote:
                lines.append(f"   Quote: “{quote}”")
            if t.helper_type == "outreach":
                lines.append("   Helper: mass outreach (Gmail · LinkedIn · Instagram)")
            unclear = (t.unclear_fields or "").strip()
            if unclear:
                lines.append(f"   UNCLEAR: {unclear}")
            lines.append("")

    return "\n".join(lines).rstrip()


def post_assignment_chat(db: Session, meeting_id: int, *, when: datetime | None = None) -> list[dict]:
    """Write chat lines: meeting notes → assign each person → tip to DM."""
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        return []
    # Clear prior auto posts for a clean demo replay on same meeting
    db.query(ChatMessage).filter(
        ChatMessage.meeting_id == meeting_id,
        ChatMessage.kind.in_(["system", "assign", "outreach", "notes"]),
    ).delete(synchronize_session=False)
    db.commit()

    when = when or datetime.utcnow()
    try:
        stamp = when.strftime("%-I:%M %p").lstrip("0")
    except ValueError:
        stamp = when.strftime("%I:%M %p").lstrip("0")

    tasks = db.query(Task).filter(Task.meeting_id == meeting_id).order_by(Task.id.asc()).all()

    add_message(
        db,
        meeting_id,
        kind="system",
        body=f"Meeting ended at {stamp} — “{meeting.title}”",
        from_name="FollowThrough",
    )
    # Full meeting notes stay in the thread (not just one-line assigns)
    add_message(
        db,
        meeting_id,
        kind="notes",
        body=_meeting_notes_body(meeting, tasks),
        from_name="FollowThrough",
    )
    add_message(
        db,
        meeting_id,
        kind="system",
        body="Assigning tasks to people now…",
        from_name="FollowThrough",
    )

    for t in tasks:
        owner = t.owner_name.strip() if t.owner_name else "Unassigned"
        quote = (t.source_quote or "").strip()
        due = _format_deadline(t)
        if t.helper_type == "outreach":
            quote_line = f"From the meeting: “{quote}”\n" if quote else ""
            body = (
                f"Task assigned to {owner} — Outreach\n"
                f"“{t.title}”\n"
                f"Due: {due}\n"
                f"{quote_line}"
                f"They can mass-message Gmail · LinkedIn · Instagram."
            )
            kind = "outreach"
        else:
            role = "Tech" if any(
                k in t.title.lower() for k in ("dashboard", "analytics", "landing", "page", "copy", "security", "backlog")
            ) else "Task"
            if "pitch" in t.title.lower() or "deck" in t.title.lower() or "investor" in t.title.lower():
                role = "Pitch / deck"
            body = (
                f"Task assigned to {owner} — {role}\n"
                f"“{t.title}”\n"
                f"Due: {due}"
            )
            if quote:
                body += f"\nFrom the meeting: “{quote}”"
            kind = "assign"
        add_message(
            db,
            meeting_id,
            kind=kind,
            body=body,
            from_name="FollowThrough",
            to_name=owner,
            to_email=t.owner_email or "",
            task_id=t.id,
        )

    add_message(
        db,
        meeting_id,
        kind="system",
        body="Full notes are above. Text anyone individually below.",
        from_name="FollowThrough",
    )
    log_event(db, event_type="chat_assignments_posted", detail={"meeting_id": meeting_id}, meeting_id=meeting_id)
    return list_messages(db, meeting_id)


def send_dm(
    db: Session,
    meeting_id: int,
    *,
    to_name: str,
    to_email: str,
    text: str,
    from_name: str = "You",
) -> dict:
    body = (text or "").strip()
    if not body:
        raise ValueError("Message is empty")
    if not to_name and not to_email:
        raise ValueError("Pick a person to text")

    email = to_email or f"{(to_name or 'person').lower().replace(' ', '.')}@startup.example"
    notify_person(
        email,
        f"FollowThrough message for {to_name or email}",
        body,
        db=db,
    )
    m = add_message(
        db,
        meeting_id,
        kind="dm",
        body=body,
        from_name=from_name,
        to_name=to_name,
        to_email=email,
    )
    log_event(
        db,
        event_type="chat_dm",
        detail={"to": to_name, "email": email},
        meeting_id=meeting_id,
    )
    return _msg_dict(m)
