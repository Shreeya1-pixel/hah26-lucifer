"""Expanded SHA-256 + Merkle tip tests (provenance)."""

from __future__ import annotations

import pytest

from app.db import SessionLocal, init_db
from app.models import Meeting
from app.services.hash_chain import (
    GENESIS,
    append_chain,
    content_seal,
    merkle_fold,
    sha256_text,
    verify_chain,
)


def test_genesis_length():
    assert len(GENESIS) == 64
    assert set(GENESIS) == {"0"}


def test_content_seal_module_namespaced():
    a = content_seal("hello", module="ingest")
    b = content_seal("hello", module="extract")
    assert a != b
    assert len(a) == 64


@pytest.mark.parametrize(
    "payloads",
    [
        ["a"],
        ["a", "b"],
        ["a", "b", "c"],
        ["w", "x", "y", "z"],
    ],
)
def test_merkle_fold_stable(payloads):
    hashes = [sha256_text(p) for p in payloads]
    assert merkle_fold(hashes) == merkle_fold(hashes)
    assert merkle_fold(hashes) != GENESIS


def test_merkle_fold_empty():
    assert merkle_fold([]) == GENESIS


def test_chain_includes_payload_seal_and_merkle():
    init_db()
    db = SessionLocal()
    try:
        m = Meeting(title="merkle", transcript="t", consent_accepted=True)
        db.add(m)
        db.flush()
        r1 = append_chain(db, meeting_id=m.id, event="ingest", payload={"transcript": "hi"})
        r2 = append_chain(db, meeting_id=m.id, event="extract", payload={"n_tasks": 2})
        r3 = append_chain(db, meeting_id=m.id, event="approve", payload={"ok": True})
        db.commit()
        assert "payload_seal" in r1
        assert r2["prev_hash"] == r1["content_hash"]
        assert r3["prev_hash"] == r2["content_hash"]
        result = verify_chain(db, m.id)
        assert result["ok"] is True
        assert result["links"] == 3
        assert result["merkle_tip"]
        assert result["merkle_tip"] != GENESIS
    finally:
        db.close()


@pytest.mark.parametrize("event", ["ingest", "extract", "approve", "distribute", "nudge"])
def test_append_many_event_types(event):
    init_db()
    db = SessionLocal()
    try:
        m = Meeting(title=f"e-{event}", transcript="x", consent_accepted=True)
        db.add(m)
        db.flush()
        r = append_chain(db, meeting_id=m.id, event=event, payload={"e": event})
        db.commit()
        assert r["event"] == event
        assert verify_chain(db, m.id)["ok"] is True
    finally:
        db.close()
