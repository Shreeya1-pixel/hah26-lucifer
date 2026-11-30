"""Outreach helper: draft → approve → send → track. Multi-channel mass demo (Gmail / LinkedIn / Instagram)."""

from __future__ import annotations

import csv
import io
from collections import Counter
from pathlib import Path

from sqlalchemy.orm import Session

from app.audit import log_event
from app.models import OutreachDraft, Task
from app.schemas import OutreachProgress
from app.services.notify import notify_person

CHANNEL_LABELS = {
    "gmail": "Gmail",
    "linkedin": "LinkedIn",
    "instagram": "Instagram",
}


def _norm_channel(raw: str) -> str:
    c = (raw or "gmail").strip().lower()
    if c in ("email", "mail", "smtp"):
        return "gmail"
    if c in ("li", "linked-in", "linked_in"):
        return "linkedin"
    if c in ("ig", "insta"):
        return "instagram"
    if c in CHANNEL_LABELS:
        return c
    return "gmail"


def _draft_copy(*, channel: str, name: str, company: str, handle: str, task: Task) -> tuple[str, str]:
    owner = task.owner_name or "Team"
    company_bit = f" at {company}" if company else ""
    if channel == "linkedin":
        subject = f"LinkedIn DM · {company or name}"
        body = (
            f"[LinkedIn mass outreach — connection note]\n"
            f"To: {handle or name}\n\n"
            f"Hi {name},\n\n"
            f"Saw {company or 'your team'}'s work and wanted a quick intro. "
            f"We're following up from an internal planning sync — open to a short chat next week?\n\n"
            f"— {owner}\n"
            f"(Draft for task: {task.title})"
        )
    elif channel == "instagram":
        subject = f"Instagram DM · {handle or name}"
        body = (
            f"[Instagram mass outreach — DM]\n"
            f"To: {handle or '@' + name.replace(' ', '').lower()}\n\n"
            f"Hey {name}{company_bit} 👋\n"
            f"Loved your recent posts. Mind if we share a quick collab idea from our team?\n\n"
            f"— {owner}\n"
            f"(Draft for task: {task.title})"
        )
    else:
        subject = f"Quick note from our team — {company or name}"
        body = (
            f"Hi {name},\n\n"
            f"Following our internal planning, I wanted to reach out"
            f"{f' to {company}' if company else ''}. "
            f"We'd love to explore a short intro call next week.\n\n"
            f"(Draft for task: {task.title})\n\n"
            f"Best,\n{owner}\n"
        )
    return subject, body


def draft_to_dict(d: OutreachDraft) -> dict:
    return {
        "id": d.id,
        "contact_name": d.contact_name,
        "contact_email": d.contact_email,
        "channel": d.channel or "gmail",
        "channel_label": CHANNEL_LABELS.get(d.channel or "gmail", d.channel),
        "contact_handle": d.contact_handle or d.contact_email,
        "subject": d.subject,
        "body": d.body,
        "status": d.status,
        "reply_snippet": d.reply_snippet or "",
    }


def draft_from_csv(
    db: Session,
    task: Task,
    csv_text: str,
    *,
    correlation_id: str | None = None,
) -> list[OutreachDraft]:
    reader = csv.DictReader(io.StringIO(csv_text))
    drafts: list[OutreachDraft] = []
    for row in reader:
        name = (row.get("name") or row.get("Name") or "there").strip()
        email = (row.get("email") or row.get("Email") or "").strip()
        company = (row.get("company") or row.get("Company") or "").strip()
        channel = _norm_channel(row.get("channel") or row.get("Channel") or "gmail")
        handle = (row.get("handle") or row.get("Handle") or email or name).strip()
        if not email and channel == "gmail":
            continue
        if not email:
            # synthetic mailbox so outbox still works for LI/IG demos
            slug = "".join(ch for ch in name.lower() if ch.isalnum()) or "contact"
            email = f"{slug}+{channel}@outreach.demo"
        subject, body = _draft_copy(channel=channel, name=name, company=company, handle=handle, task=task)
        d = OutreachDraft(
            task_id=task.id,
            contact_name=name,
            contact_email=email,
            channel=channel,
            contact_handle=handle,
            subject=subject,
            body=body,
            status="draft",
        )
        db.add(d)
        drafts.append(d)
    log_event(
        db,
        event_type="outreach_drafted",
        detail={
            "task_id": task.id,
            "count": len(drafts),
            "channels": dict(Counter(d.channel for d in drafts)),
        },
        meeting_id=task.meeting_id,
        correlation_id=correlation_id,
    )
    db.commit()
    for d in drafts:
        db.refresh(d)
    return drafts


def draft_from_csv_file(db: Session, task: Task, path: Path, **kwargs) -> list[OutreachDraft]:
    return draft_from_csv(db, task, path.read_text(encoding="utf-8"), **kwargs)


def list_drafts(db: Session, task_id: int) -> list[OutreachDraft]:
    return (
        db.query(OutreachDraft)
        .filter(OutreachDraft.task_id == task_id)
        .order_by(OutreachDraft.channel, OutreachDraft.id)
        .all()
    )


def approve_drafts(
    db: Session,
    task_id: int,
    draft_ids: list[int] | None = None,
    *,
    correlation_id: str | None = None,
) -> int:
    q = db.query(OutreachDraft).filter(OutreachDraft.task_id == task_id, OutreachDraft.status == "draft")
    if draft_ids:
        q = q.filter(OutreachDraft.id.in_(draft_ids))
    n = 0
    for d in q.all():
        d.status = "approved"
        n += 1
    task = db.get(Task, task_id)
    log_event(
        db,
        event_type="outreach_approved",
        detail={"task_id": task_id, "count": n},
        meeting_id=task.meeting_id if task else None,
        correlation_id=correlation_id,
    )
    db.commit()
    return n


def send_approved(
    db: Session,
    task_id: int,
    *,
    correlation_id: str | None = None,
) -> int:
    task = db.get(Task, task_id)
    drafts = (
        db.query(OutreachDraft)
        .filter(OutreachDraft.task_id == task_id, OutreachDraft.status == "approved")
        .all()
    )
    sent = 0
    by_channel: Counter[str] = Counter()
    for d in drafts:
        channel = d.channel or "gmail"
        label = CHANNEL_LABELS.get(channel, channel)
        # Demo mass send: write channel-tagged messages to notify/outbox
        notify_person(
            d.contact_email,
            f"[{label}] {d.subject}",
            d.body + f"\n\n— sent via FollowThrough mass automation · channel={channel} · handle={d.contact_handle}",
        )
        d.status = "sent"
        sent += 1
        by_channel[channel] += 1
    log_event(
        db,
        event_type="outreach_sent",
        detail={"task_id": task_id, "count": sent, "by_channel": dict(by_channel)},
        meeting_id=task.meeting_id if task else None,
        correlation_id=correlation_id,
    )
    db.commit()
    return sent


def mark_reply(db: Session, draft_id: int, snippet: str = "Thanks, interested.") -> OutreachDraft:
    d = db.get(OutreachDraft, draft_id)
    if not d:
        raise ValueError("draft not found")
    d.status = "replied"
    d.reply_snippet = snippet
    log_event(
        db,
        event_type="outreach_reply",
        detail={"draft_id": draft_id, "channel": d.channel},
        meeting_id=d.task.meeting_id if d.task else None,
    )
    db.commit()
    db.refresh(d)
    return d


def progress(db: Session, task_id: int) -> OutreachProgress:
    rows = db.query(OutreachDraft).filter(OutreachDraft.task_id == task_id).all()
    by_channel: dict[str, dict[str, int]] = {}
    for r in rows:
        ch = r.channel or "gmail"
        bucket = by_channel.setdefault(ch, {"total": 0, "drafted": 0, "approved": 0, "sent": 0, "replied": 0})
        bucket["total"] += 1
        if r.status == "draft":
            bucket["drafted"] += 1
        elif r.status == "approved":
            bucket["approved"] += 1
        elif r.status == "sent":
            bucket["sent"] += 1
        elif r.status == "replied":
            bucket["replied"] += 1
    return OutreachProgress(
        task_id=task_id,
        total=len(rows),
        drafted=sum(1 for r in rows if r.status == "draft"),
        approved=sum(1 for r in rows if r.status == "approved"),
        sent=sum(1 for r in rows if r.status == "sent"),
        replied=sum(1 for r in rows if r.status == "replied"),
        rejected=sum(1 for r in rows if r.status == "rejected"),
        by_channel=by_channel,
    )
