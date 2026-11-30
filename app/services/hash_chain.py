"""SHA-256 hash-chain + Merkle tip receipts for FollowThrough audit.

Written during Hack After Hours 2026. Every ingest → extract → approve step
appends a tamper-evident link. `content_seal` fingerprints payloads; `merkle_tip`
folds the chain into one tip judges can recompute offline.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent


GENESIS = "0" * 64


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes((text or "").encode("utf-8"))


def content_seal(text: str, *, module: str = "transcript") -> str:
    """local module|payload fingerprint for provenance / sampling."""
    return sha256_text(f"{module}|{text or ''}")


def merkle_fold(hashes: list[str]) -> str:
    """Fold an ordered list of hex digests into one Merkle tip (pairwise SHA-256)."""
    if not hashes:
        return GENESIS
    layer = [h.lower() for h in hashes]
    while len(layer) > 1:
        nxt: list[str] = []
        for i in range(0, len(layer), 2):
            left = layer[i]
            right = layer[i + 1] if i + 1 < len(layer) else left
            nxt.append(sha256_text(left + right))
        layer = nxt
    return layer[0]


def last_hash(db: Session, meeting_id: int | None) -> str:
    q = db.query(AuditEvent).filter(AuditEvent.event_type == "hash_chain")
    if meeting_id is not None:
        q = q.filter(AuditEvent.meeting_id == meeting_id)
    row = q.order_by(AuditEvent.id.desc()).first()
    if not row:
        return GENESIS
    try:
        detail = json.loads(row.detail or "{}")
        return detail.get("content_hash") or GENESIS
    except json.JSONDecodeError:
        return GENESIS


def append_chain(
    db: Session,
    *,
    meeting_id: int | None,
    event: str,
    payload: dict[str, Any],
    correlation_id: str | None = None,
) -> dict[str, str]:
    """Append a tamper-evident hash-chain audit event. Returns {prev_hash, content_hash}."""
    from app.audit import log_event, new_correlation_id

    prev = last_hash(db, meeting_id)
    # Seal payload body separately so judges can re-hash transcript without chain context
    sealed = {
        **payload,
        "payload_seal": content_seal(json.dumps(payload, sort_keys=True, default=str), module=event),
    }
    body = {
        "event": event,
        "payload": sealed,
        "prev_hash": prev,
    }
    canon = json.dumps(body, sort_keys=True, default=str)
    content_hash = sha256_text(canon)
    receipt = {
        "prev_hash": prev,
        "content_hash": content_hash,
        "event": event,
        "payload_seal": sealed["payload_seal"],
    }
    log_event(
        db,
        event_type="hash_chain",
        detail={**receipt, "payload": sealed},
        meeting_id=meeting_id,
        correlation_id=correlation_id or new_correlation_id(),
    )
    return receipt


def verify_chain(db: Session, meeting_id: int) -> dict[str, Any]:
    """Recompute chain links for a meeting; report breaks + Merkle tip."""
    rows = (
        db.query(AuditEvent)
        .filter(AuditEvent.meeting_id == meeting_id, AuditEvent.event_type == "hash_chain")
        .order_by(AuditEvent.id.asc())
        .all()
    )
    prev = GENESIS
    ok = True
    checked = 0
    tips: list[str] = []
    for row in rows:
        try:
            detail = json.loads(row.detail or "{}")
        except json.JSONDecodeError:
            ok = False
            break
        expected_prev = detail.get("prev_hash")
        content_hash = detail.get("content_hash")
        payload = detail.get("payload") or {}
        body = {"event": detail.get("event"), "payload": payload, "prev_hash": expected_prev}
        canon = json.dumps(body, sort_keys=True, default=str)
        recomputed = sha256_text(canon)
        if expected_prev != prev or recomputed != content_hash:
            ok = False
            break
        prev = content_hash
        tips.append(content_hash)
        checked += 1
    tip = merkle_fold(tips) if tips else GENESIS
    return {
        "ok": ok,
        "links": checked,
        "tip": prev if checked else GENESIS,
        "merkle_tip": tip,
        "genesis": GENESIS,
    }
