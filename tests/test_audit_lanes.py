from app.audit import classify_lane
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app


def test_classify_lane_slack_vs_local():
    assert classify_lane("slack_test") == "slack"
    assert classify_lane("outreach_sent") == "slack"
    assert classify_lane("artifact_generated") == "slack"
    assert classify_lane("nudge_sent") == "slack"
    assert classify_lane("distributed") == "slack"
    assert classify_lane("meeting_ingested") == "local"
    assert classify_lane("extraction") == "local"
    assert classify_lane("ml_feedback") == "local"
    assert classify_lane("approved") == "local"
    assert classify_lane("anything", {"lane": "slack"}) == "slack"


def test_audit_split_endpoint():
    init_db()
    c = TestClient(app)
    r = c.get("/api/audit/split")
    assert r.status_code == 200
    body = r.json()
    assert "slack" in body and "local" in body
    assert "counts" in body
    for row in body["slack"]:
        assert row["lane"] == "slack"
    for row in body["local"]:
        assert row["lane"] == "local"
