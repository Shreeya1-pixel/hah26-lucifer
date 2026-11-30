"""Prove features work outside /api/demo/run — including Slack HTTP delivery."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import Task
from app.services import slack_client

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample_data"


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    return TestClient(app)


def test_partial_approve_and_owner_html_flow(client):
    text = (SAMPLE / "meeting_hi_en.txt").read_text(encoding="utf-8")
    mid = client.post(
        "/api/meetings",
        json={
            "title": "Live",
            "transcript": text,
            "consent_accepted": True,
            "organiser_email": "noah@startup.example",
        },
    ).json()["id"]
    tasks = client.post(f"/api/meetings/{mid}/extract").json()["tasks"]
    unclear = [t for t in tasks if t["unclear_fields"]]
    clear = [t for t in tasks if not t["unclear_fields"]]
    assert clear, "expected some clear tasks"
    assert unclear, "expected at least one UNCLEAR task"

    # Approves clear tasks even while unclear remain
    r = client.post(f"/api/meetings/{mid}/approve")
    assert r.status_code == 200
    statuses = {t["id"]: t["status"] for t in r.json()["tasks"]}
    for t in clear:
        assert statuses[t["id"]] == "approved"
    for t in unclear:
        assert statuses[t["id"]] == "pending_approval"

    # Fill one unclear, approve again
    u = unclear[0]
    client.patch(
        f"/api/tasks/{u['id']}",
        json={
            "owner_name": "Amit",
            "owner_email": "amit@startup.example",
            "deadline": (datetime.utcnow() + timedelta(days=1)).isoformat(),
            "unclear_fields": [],
        },
    )
    r = client.post(f"/api/meetings/{mid}/approve")
    assert r.status_code == 200
    assert any(t["id"] == u["id"] and t["status"] == "approved" for t in r.json()["tasks"])

    client.post(f"/api/meetings/{mid}/distribute")
    db = SessionLocal()
    task = db.query(Task).filter(Task.meeting_id == mid, Task.status == "approved").first()
    tok = task.accept_token
    tid = task.id
    db.close()

    # Browser-style accept returns HTML
    html = client.get(
        f"/api/tasks/{tid}/respond",
        params={"token": tok, "action": "accept"},
        headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0"},
    )
    assert html.status_code == 200
    assert "accepted" in html.text.lower() or "Accept" in html.text

    page = client.get(f"/t/{tid}", params={"token": tok})
    assert page.status_code == 200
    assert "Mark done" in page.text

    done = client.get(
        f"/api/tasks/{tid}/reply",
        params={"token": tok, "text": "done"},
        headers={"Accept": "application/json"},
    )
    assert done.json()["status"] == "done"


def test_outreach_csv_upload_and_progress(client):
    mid = client.post(
        "/api/meetings",
        json={
            "title": "O",
            "transcript": "Amit: I'll contact 100 vendors by next week.",
            "consent_accepted": True,
            "organiser_email": "org@example.com",
        },
    ).json()["id"]
    tasks = client.post(f"/api/meetings/{mid}/extract").json()["tasks"]
    tid = tasks[0]["id"]
    csv_bytes = (SAMPLE / "vendors.csv").read_bytes()
    r = client.post(
        f"/api/tasks/{tid}/outreach/draft",
        files={"file": ("vendors.csv", csv_bytes, "text/csv")},
    )
    assert r.status_code == 200
    drafts = r.json()["drafts"]
    assert len(drafts) >= 5
    channels = {d.get("channel") for d in drafts}
    assert {"gmail", "linkedin", "instagram"} <= channels
    n = len(drafts)
    assert client.post(f"/api/tasks/{tid}/outreach/approve").json()["approved"] == n
    sent = client.post(f"/api/tasks/{tid}/outreach/send").json()
    assert sent["sent"] == n
    did = drafts[0]["id"]
    client.post(f"/api/outreach/{did}/reply", params={"snippet": "yes"})
    prog = client.get(f"/api/tasks/{tid}/outreach/progress").json()
    assert prog["sent"] + prog["replied"] == n
    assert prog["replied"] == 1
    assert prog.get("by_channel")


def test_slack_webhook_actually_posts(client, monkeypatch):
    posted = {}

    def fake_webhook(url, text, blocks=None):
        posted["url"] = str(url)
        posted["body"] = text
        return {"ok": True, "via": "webhook"}

    monkeypatch.setattr(slack_client, "post_webhook", fake_webhook)
    monkeypatch.setattr(slack_client, "post_message", lambda *a, **k: {"ok": True, "via": "bot"})

    client.post(
        "/api/slack/config",
        json={
            "webhook_url": "https://hooks.slack.com/services/T/B/XXX",
            "default_channel": "#followthrough",
            "email_map": "{}",
        },
    )
    r = client.post("/api/slack/test")
    assert r.status_code == 200, r.json()
    assert posted.get("url", "").startswith("https://hooks.slack.com/")
    assert "FollowThrough" in posted.get("body", "")


def test_txt_upload_extract_delete(client):
    files = {"file": ("m.txt", b"Sara: I'll draft the landing page copy by tomorrow.", "text/plain")}
    r = client.post(
        "/api/meetings/upload",
        data={"consent_accepted": "true", "title": "Up", "organiser_email": "a@b.com"},
        files=files,
    )
    assert r.status_code == 200
    mid = r.json()["id"]
    tasks = client.post(f"/api/meetings/{mid}/extract").json()["tasks"]
    assert tasks
    assert client.delete(f"/api/meetings/{mid}").status_code == 200
    assert client.get(f"/api/meetings/{mid}").status_code == 404
