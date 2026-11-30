"""Smoke tests for judge eval artifacts + Arabic owner fix."""

from pathlib import Path

from app.services.corpus_train import eval_extract_corpus, _word_hit
from app.services.ml.local_extract import extract_local_ml
from app.main import app
from fastapi.testclient import TestClient


def test_review_not_in_preview():
    assert not _word_hit("preview screenshots", "review")
    assert _word_hit("I'll review the website", "review")
    assert _word_hit("sync with vendors", "vendor")


def test_m03_arabic_owners_recovered():
    text = Path("sample_data/timeline/m03_partner_ar.txt").read_text(encoding="utf-8")
    result = extract_local_ml(text)
    owners = {t.owner_name for t in result.tasks}
    for name in ("Amit", "Sara", "Aisha", "Layla", "Omar", "Fatima"):
        assert name in owners


def test_health_ok_without_slack():
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "outbox_fallback" in body


def test_corpus_owner_accuracy_improved():
    agg = eval_extract_corpus()["aggregate"]
    assert agg["mean_owner_accuracy"] >= 0.9
    m03 = next(m for m in eval_extract_corpus()["per_meeting"] if m["id"] == "M03")
    assert m03["owner_accuracy"] >= 0.99
