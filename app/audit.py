"""Append-only audit ledger with dual lanes: Slack vs localhost."""

from __future__ import annotations

import json
import uuid
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.models import AuditEvent

AuditLane = Literal["slack", "local"]

# Outbound / Slack bot / outreach / deliverable generation & delivery
_SLACK_EXACT = {
    "distributed",
    "meeting_distributed",
    "nudge_sent",
    "nudge_skipped",
    "escalation",
    "task_escalated",
    "outreach_drafted",
    "outreach_approved",
    "outreach_sent",
    "outreach_reply",
    "email_sent",
    "artifact_generated",
    "artifact_approved",
    "approval_denied",
    "execution_failed",
    "execution_needs_clarification",
    "revision_parsed",
    "assigned_manually",
    "demo_artifacts_built",
    "demo_artifacts_error",
    "slack_config_saved",
    "slack_test",
    "slack_demo_profiles",
    "slack_tasks_created",
    "slack_event_error",
    "slack_action_error",
}

_SLACK_PREFIXES = (
    "slack_",
    "outreach_",
    "artifact_",
    "execution_",
    "nudge_",
)

# Localhost pipeline: ingest → extract → approve → ML → admin
_LOCAL_EXACT = {
    "meeting_ingested",
    "extraction",
    "meeting_extracted",
    "approved",
    "task_patched",
    "task_response",
    "status_change",
    "ideation",
    "chat_assignments_posted",
    "chat_dm",
    "ml_feedback",
    "hash_chain",
    "corpus_meeting_seeded",
    "recap_generated",
    "meeting_deleted",
    "demo_start",
}

_LOCAL_PREFIXES = (
    "meeting_",
    "chat_",
    "ml_",
    "corpus_",
    "hash_",
    "recap_",
    "demo_start",
)


def new_correlation_id() -> str:
    return uuid.uuid4().hex[:16]


def classify_lane(event_type: str, detail: Any = None) -> AuditLane:
    """Route an event to the Slack or localhost audit lane."""
    et = (event_type or "").strip().lower()
    if not et:
        return "local"

    # Explicit detail override: {"lane": "slack"|"local"}
    if isinstance(detail, dict) and detail.get("lane") in {"slack", "local"}:
        return detail["lane"]  # type: ignore[return-value]
    if isinstance(detail, str) and detail.startswith("{"):
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, dict) and parsed.get("lane") in {"slack", "local"}:
                return parsed["lane"]
        except json.JSONDecodeError:
            pass

    if et in _SLACK_EXACT:
        return "slack"
    if et in _LOCAL_EXACT:
        return "local"
    if any(et.startswith(p) for p in _SLACK_PREFIXES):
        return "slack"
    if any(et.startswith(p) for p in _LOCAL_PREFIXES):
        return "local"
    # distributed / helpers / website work → Slack-facing by default
    if "distribute" in et or "helper" in et or "website" in et or "deliver" in et:
        return "slack"
    return "local"


def log_event(
    db: Session,
    *,
    event_type: str,
    detail: Any = "",
    meeting_id: int | None = None,
    correlation_id: str | None = None,
    success: bool = True,
    lane: AuditLane | None = None,
) -> AuditEvent:
    resolved = lane or classify_lane(event_type, detail)
    if not isinstance(detail, str):
        detail = json.dumps(detail, default=str)
    row = AuditEvent(
        meeting_id=meeting_id,
        correlation_id=correlation_id or new_correlation_id(),
        event_type=event_type,
        detail=detail,
        success=success,
        lane=resolved,
    )
    db.add(row)
    db.flush()
    return row


def serialize_event(e: AuditEvent) -> dict[str, Any]:
    lane = getattr(e, "lane", None) or classify_lane(e.event_type, e.detail)
    return {
        "id": e.id,
        "meeting_id": e.meeting_id,
        "correlation_id": e.correlation_id,
        "event_type": e.event_type,
        "detail": e.detail,
        "success": e.success,
        "lane": lane,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


def list_audit(
    db: Session,
    *,
    meeting_id: int | None = None,
    lane: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    q = db.query(AuditEvent).order_by(AuditEvent.id.desc())
    if meeting_id:
        q = q.filter(AuditEvent.meeting_id == meeting_id)
    rows = q.limit(max(limit * 3, 200) if lane else limit).all()
    out: list[dict[str, Any]] = []
    for e in rows:
        item = serialize_event(e)
        # Backfill missing lane on old rows (in-memory; optional persist)
        if not getattr(e, "lane", None):
            e.lane = item["lane"]
        if lane and lane != "all" and item["lane"] != lane:
            continue
        out.append(item)
        if len(out) >= limit:
            break
    return out
