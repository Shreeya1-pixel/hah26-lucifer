"""SHA-256 hash-chain receipt tests."""

from app.db import SessionLocal, init_db
from app.models import Meeting
from app.services.hash_chain import GENESIS, append_chain, sha256_text, verify_chain


def test_sha256_stable():
    assert sha256_text("hello") == sha256_text("hello")
    assert sha256_text("a") != sha256_text("b")


def test_hash_chain_links():
    init_db()
    db = SessionLocal()
    try:
        m = Meeting(title="chain-test", transcript="Priya: I'll own pitch by Friday.", consent_accepted=True)
        db.add(m)
        db.flush()
        r1 = append_chain(db, meeting_id=m.id, event="ingest", payload={"n": 1})
        r2 = append_chain(db, meeting_id=m.id, event="extract", payload={"n": 2})
        db.commit()
        assert r1["prev_hash"] == GENESIS
        assert r2["prev_hash"] == r1["content_hash"]
        result = verify_chain(db, m.id)
        assert result["ok"] is True
        assert result["links"] == 2
    finally:
        db.close()
