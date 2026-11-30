"""GreenLoop company timeline / corpus seed."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.db import SessionLocal, init_db
from app.main import app
from app.services.timeline import CORPUS_TAG, build_timeline, seed_corpus


def test_company_and_timeline_endpoints():
    init_db()
    c = TestClient(app)
    r = c.get("/api/company")
    assert r.status_code == 200
    body = r.json()
    assert body["company"]["id"] == "greenloop-labs"
    assert body["current_sequence"] == 6

    seed = c.post("/api/timeline/seed?force=true")
    assert seed.status_code == 200
    assert seed.json()["seeded"] is True
    assert len(seed.json()["meetings"]) == 5

    tl = c.get("/api/timeline")
    assert tl.status_code == 200
    data = tl.json()
    assert data["corpus"]["seeded"] is True
    assert data["totals"]["corpus_meetings"] >= 5
    assert len(data["series"]["extract_f1"]) >= 5
    assert data["ml"]["extract_corpus"].get("mean_extract_f1")
    assert data["next_slot"]["sequence"] == 6

    ev = c.get("/api/timeline/eval")
    assert ev.status_code == 200
    assert "extract_corpus" in ev.json()
    assert "intent" in ev.json()


def test_seed_idempotent_without_force():
    init_db()
    db = SessionLocal()
    try:
        seed_corpus(db, force=True)
        again = seed_corpus(db, force=False)
        assert again["seeded"] is False
        assert again["reason"] == "already_seeded"
        payload = build_timeline(db)
        assert any(CORPUS_TAG in (m.get("language_note") or "") for m in payload["meetings"])
    finally:
        db.close()


def test_employees_and_train_endpoints():
    init_db()
    c = TestClient(app)
    c.post("/api/timeline/seed?force=true")
    emp = c.get("/api/timeline/employees")
    assert emp.status_code == 200
    people = emp.json().get("employees") or []
    assert len(people) >= 3
    assert people[0].get("best_at")
    assert "trajectory" in people[0]
    # train can be slow; still must succeed
    tr = c.post("/api/timeline/train")
    assert tr.status_code == 200
    body = tr.json()
    assert body.get("ok") is True
    assert body["extract"]["aggregate"]["n_meetings"] >= 4
    assert body["intent"]["test_accuracy"] > 0.5
