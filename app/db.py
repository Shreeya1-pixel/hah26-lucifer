from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from app import models  # noqa: F401
    from sqlalchemy import text

    Base.metadata.create_all(bind=engine)
    # Lightweight SQLite column adds for existing demo DBs
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(outreach_drafts)")).fetchall()}
        if "channel" not in cols:
            conn.execute(text("ALTER TABLE outreach_drafts ADD COLUMN channel VARCHAR(40) DEFAULT 'gmail'"))
        if "contact_handle" not in cols:
            conn.execute(text("ALTER TABLE outreach_drafts ADD COLUMN contact_handle VARCHAR(200) DEFAULT ''"))
        task_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tasks)")).fetchall()}
        if "verdict" not in task_cols:
            conn.execute(text("ALTER TABLE tasks ADD COLUMN verdict VARCHAR(40) DEFAULT 'commit'"))
        if "tier" not in task_cols:
            conn.execute(text("ALTER TABLE tasks ADD COLUMN tier INTEGER DEFAULT 1"))
        if "xai_json" not in task_cols:
            conn.execute(text("ALTER TABLE tasks ADD COLUMN xai_json TEXT DEFAULT ''"))
        # Intelligent-execution upgrade — additive columns only (no data loss)
        new_task_cols = {
            "category": "VARCHAR(40) DEFAULT ''",
            "category_confidence": "FLOAT DEFAULT 0",
            "execution_mode": "VARCHAR(20) DEFAULT ''",
            "template_id": "VARCHAR(80) DEFAULT ''",
            "project_id": "INTEGER",
            "conversation_id": "INTEGER",
            "owner_slack_id": "VARCHAR(40) DEFAULT ''",
            "assigned_by": "VARCHAR(120) DEFAULT ''",
            "spec_json": "TEXT DEFAULT ''",
            "is_demo": "BOOLEAN DEFAULT 0",
        }
        for col, ddl in new_task_cols.items():
            if col not in task_cols:
                conn.execute(text(f"ALTER TABLE tasks ADD COLUMN {col} {ddl}"))
        meeting_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(meetings)")).fetchall()}
        if "source" not in meeting_cols:
            conn.execute(text("ALTER TABLE meetings ADD COLUMN source VARCHAR(40) DEFAULT 'meeting'"))
        if "is_demo" not in meeting_cols:
            conn.execute(text("ALTER TABLE meetings ADD COLUMN is_demo BOOLEAN DEFAULT 0"))
        audit_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(audit_events)")).fetchall()}
        if "lane" not in audit_cols:
            conn.execute(text("ALTER TABLE audit_events ADD COLUMN lane VARCHAR(20) DEFAULT 'local'"))