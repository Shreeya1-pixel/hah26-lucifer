from datetime import datetime

from app.config import settings
from app.db import Base, SessionLocal, engine
from app.models import Meeting, Task
from app.services.nudge import in_quiet_hours, maybe_nudge_task, nudges_today


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def _task(db) -> Task:
    m = Meeting(title="t", transcript="x", consent_accepted=True, organiser_email="org@example.com")
    db.add(m)
    db.flush()
    t = Task(
        meeting_id=m.id,
        title="Do thing",
        owner_name="Priya",
        owner_email="priya@startup.example",
        status="accepted",
        source_quote="I'll do thing",
        accept_token="tok",
        deadline=datetime(2020, 1, 1),
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def test_quiet_hours_and_daily_limit():
    # quiet hours: 22-8 by default
    assert in_quiet_hours(datetime(2026, 1, 1, 23, 0, 0)) is True
    assert in_quiet_hours(datetime(2026, 1, 1, 12, 0, 0)) is False

    db = SessionLocal()
    try:
        t = _task(db)
        noon = datetime(2026, 6, 1, 12, 0, 0)
        r1 = maybe_nudge_task(db, t, now=noon, force=False)
        assert r1["sent"] is True
        assert nudges_today(db, t.id, noon) >= 1

        # second same day should hit daily limit
        db.refresh(t)
        r2 = maybe_nudge_task(db, t, now=noon, force=False)
        assert r2["sent"] is False
        assert r2["reason"] == "daily_limit"
    finally:
        db.close()


def test_ignored_nudges_escalate():
    db = SessionLocal()
    try:
        t = _task(db)
        last = None
        for i in range(settings.nudge_max_ignored):
            # force bypasses quiet/daily so we can escalate in one test
            last = maybe_nudge_task(db, t, now=datetime(2026, 6, 1 + i, 12, 0, 0), force=True)
            db.refresh(t)
        assert last and last.get("escalated") is True
        assert t.status == "escalated"
    finally:
        db.close()