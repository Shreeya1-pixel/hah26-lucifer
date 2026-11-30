"""Shared, versioned project context per conversation (Slack thread / channel).

Facts extracted by the NLP layer from *confirmed* statements are merged here
with provenance (who said it, which message). Hypothetical suggestions are kept
as proposals and never applied silently. Every change bumps ``version`` so
artifacts know whether they were generated from stale context.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models import Conversation, ConversationMessage, ProjectContext, Task

SCALAR_FIELDS = {"name", "tagline", "audience", "problem", "solution", "pricing", "contact_email",
                 "website_url", "location", "event_date", "conclusion", "theme"}
LIST_FIELDS = {"features", "benefits", "objectives", "brand_colors", "metrics", "timeline", "implementation"}
EDITABLE_FIELDS = SCALAR_FIELDS | LIST_FIELDS


def fields_of(p: ProjectContext) -> dict[str, Any]:
    try:
        return json.loads(p.fields_json or "{}")
    except json.JSONDecodeError:
        return {}


def provenance_of(p: ProjectContext) -> dict[str, Any]:
    try:
        return json.loads(p.provenance_json or "{}")
    except json.JSONDecodeError:
        return {}


def get_or_create_for_conversation(db: Session, conv: Conversation) -> ProjectContext:
    if conv.project_id:
        p = db.get(ProjectContext, conv.project_id)
        if p:
            return p
    p = ProjectContext(workspace_id=conv.workspace_id, fields_json="{}", provenance_json="{}", version=1, is_demo=conv.is_demo)
    db.add(p)
    db.flush()
    conv.project_id = p.id
    db.flush()
    return p


def set_fields(
    db: Session,
    p: ProjectContext,
    updates: dict[str, Any],
    *,
    source: dict[str, Any] | None = None,
) -> list[str]:
    """Apply field updates; returns changed field names and bumps version once."""
    fields = fields_of(p)
    prov = provenance_of(p)
    changed: list[str] = []
    for k, v in updates.items():
        if k not in EDITABLE_FIELDS and k not in {"decisions", "proposals", "open_questions"}:
            continue
        if v in (None, "", []):
            continue
        if fields.get(k) != v:
            fields[k] = v
            prov[k] = source or {}
            changed.append(k)
    if changed:
        p.fields_json = json.dumps(fields, ensure_ascii=False)
        p.provenance_json = json.dumps(prov, ensure_ascii=False, default=str)
        p.version = (p.version or 1) + 1
        if "name" in changed:
            p.name = str(fields["name"])[:200]
        db.flush()
    return changed


def append_list(db: Session, p: ProjectContext, key: str, item: Any, *, limit: int = 30) -> bool:
    fields = fields_of(p)
    items = list(fields.get(key) or [])
    if item in items:
        return False
    items.append(item)
    fields[key] = items[-limit:]
    p.fields_json = json.dumps(fields, ensure_ascii=False)
    db.flush()
    return True


def merge_facts(
    db: Session,
    p: ProjectContext,
    facts: dict[str, Any],
    *,
    commitment: str,
    source: dict[str, Any],
) -> dict[str, Any]:
    """Confirmed facts update context; hypothetical/question → proposals only."""
    facts = {k: v for k, v in facts.items() if k in EDITABLE_FIELDS}
    if not facts:
        return {"applied": [], "proposed": []}
    if commitment != "confirmed":
        for k, v in facts.items():
            append_list(db, p, "proposals", {"field": k, "value": v, "by": source.get("user", ""), "status": commitment})
        return {"applied": [], "proposed": list(facts)}
    changed = set_fields(db, p, facts, source=source)
    return {"applied": changed, "proposed": []}


def conversation_tasks(db: Session, conv: Conversation | None, project_id: int | None = None) -> list[dict[str, Any]]:
    q = db.query(Task)
    if conv is not None:
        q = q.filter(Task.conversation_id == conv.id)
    elif project_id is not None:
        q = q.filter(Task.project_id == project_id)
    else:
        return []
    out = []
    for t in q.order_by(Task.id.asc()).all():
        out.append({
            "id": t.id,
            "owner": t.owner_name or "Unassigned",
            "title": t.title,
            "deadline": t.deadline.strftime("%a %d %b") if t.deadline else "",
            "status": t.status,
            "mode": t.execution_mode,
        })
    return out


def transcript(db: Session, conv: Conversation | None, limit: int = 80) -> list[dict[str, str]]:
    if conv is None:
        return []
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.conversation_id == conv.id, ConversationMessage.is_bot.is_(False))
        .order_by(ConversationMessage.id.asc())
        .limit(limit)
        .all()
    )
    return [{"user": r.user_name, "text": r.text} for r in rows]


def generation_fields(db: Session, p: ProjectContext | None, conv: Conversation | None = None) -> dict[str, Any]:
    """Everything a generator may use — real data only."""
    from app.services.intel.nlp import keywords

    f = dict(fields_of(p)) if p else {}
    convo = transcript(db, conv)
    f["tasks"] = conversation_tasks(db, conv, p.id if p else None)
    f["conversation"] = convo
    f.setdefault("decisions", [])
    f["keywords"] = keywords([m["text"] for m in convo]) if convo else []
    f["_context_version"] = p.version if p else 0
    f["_project_id"] = p.id if p else None
    return f


def summary(p: ProjectContext) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name or fields_of(p).get("name", ""),
        "version": p.version,
        "fields": fields_of(p),
        "provenance": provenance_of(p),
        "is_demo": p.is_demo,
        "updated_at": p.updated_at.isoformat() if p.updated_at else "",
    }
