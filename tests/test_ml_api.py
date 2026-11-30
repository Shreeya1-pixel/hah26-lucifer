"""API smoke for /api/ml/stats, feedback, and hash-chain on extract path."""

from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services.ml.tier_stats import reset_stats


def test_ml_stats_endpoint():
    init_db()
    reset_stats()
    client = TestClient(app)
    r = client.get("/api/ml/stats")
    assert r.status_code == 200
    body = r.json()
    assert "tier" in body and "drift" in body and "feedback" in body
    assert "honesty" in body


def test_ml_feedback_endpoint():
    init_db()
    client = TestClient(app)
    r = client.post(
        "/api/ml/feedback",
        json={"verdict": "correct", "snapshot": {"title": "pitch"}, "fields_changed": []},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_extract_writes_hash_chain_and_xai():
    init_db()
    client = TestClient(app)
    m = client.post(
        "/api/meetings",
        json={
            "title": "ML path",
            "transcript": "Priya: I'll own the pitch deck by Friday.\nAmit: I'll send vendor outreach by tomorrow.",
            "consent_accepted": True,
            "organiser_name": "Org",
            "organiser_email": "org@example.com",
        },
    )
    assert m.status_code == 200
    mid = m.json()["id"]
    ex = client.post(f"/api/meetings/{mid}/extract")
    assert ex.status_code == 200
    tasks = ex.json()["tasks"]
    assert tasks
    assert tasks[0]["xai"] or tasks[0]["evidence"]
    chain = client.get(f"/api/meetings/{mid}/hash-chain")
    assert chain.status_code == 200
    assert chain.json()["ok"] is True
    assert chain.json()["links"] >= 1
