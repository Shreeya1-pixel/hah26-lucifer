from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _now() -> datetime:
    return datetime.utcnow()


class Meeting(Base):
    __tablename__ = "meetings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="Untitled meeting")
    language_note: Mapped[str] = mapped_column(String(120), default="")
    transcript: Mapped[str] = mapped_column(Text, default="")
    organiser_name: Mapped[str] = mapped_column(String(120), default="Organiser")
    organiser_email: Mapped[str] = mapped_column(String(200), default="organiser@example.com")
    consent_accepted: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(40), default="draft")  # draft|extracted|approved|distributed|deleted
    next_meeting_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    audio_discarded: Mapped[bool] = mapped_column(Boolean, default=True)
    # meeting | slack | dashboard — Slack threads are stored as meetings so every
    # task shares one task table, reminder loop, recap and audit trail.
    source: Mapped[str] = mapped_column(String(40), default="meeting")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)

    tasks: Mapped[list[Task]] = relationship(back_populates="meeting", cascade="all, delete-orphan")
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="meeting", cascade="all, delete-orphan")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meetings.id"))
    title: Mapped[str] = mapped_column(String(400))
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    owner_email: Mapped[str] = mapped_column(String(200), default="")
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(
        String(40), default="pending_approval"
    )  # pending_approval|approved|accepted|declined|done|blocked|escalated|slipped
    source_quote: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    unclear_fields: Mapped[str] = mapped_column(String(200), default="")  # comma: owner,deadline
    blocker_reason: Mapped[str] = mapped_column(Text, default="")
    accept_token: Mapped[str] = mapped_column(String(64), default="")
    ignored_nudges: Mapped[int] = mapped_column(Integer, default=0)
    helper_type: Mapped[str] = mapped_column(String(40), default="")  # outreach|schedule|report|""
    verdict: Mapped[str] = mapped_column(String(40), default="commit")
    tier: Mapped[int] = mapped_column(Integer, default=1)
    xai_json: Mapped[str] = mapped_column(Text, default="")  # local XAI + evidence blob
    # --- intelligent execution (all additive, nullable-safe defaults) -------
    category: Mapped[str] = mapped_column(String(40), default="")  # ML intent label
    category_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    execution_mode: Mapped[str] = mapped_column(String(20), default="")  # AI_EXECUTE|AI_ASSIST|HUMAN_EXECUTE
    template_id: Mapped[str] = mapped_column(String(80), default="")
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_slack_id: Mapped[str] = mapped_column(String(40), default="")
    assigned_by: Mapped[str] = mapped_column(String(120), default="")
    spec_json: Mapped[str] = mapped_column(Text, default="")  # deliverable params (slides, sections…)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    meeting: Mapped[Meeting] = relationship(back_populates="tasks")
    nudges: Mapped[list[Nudge]] = relationship(back_populates="task", cascade="all, delete-orphan")
    escalations: Mapped[list[Escalation]] = relationship(back_populates="task", cascade="all, delete-orphan")
    outreach_drafts: Mapped[list[OutreachDraft]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class Nudge(Base):
    __tablename__ = "nudges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    channel: Mapped[str] = mapped_column(String(40), default="email")
    message: Mapped[str] = mapped_column(Text, default="")
    skipped_reason: Mapped[str] = mapped_column(String(120), default="")

    task: Mapped[Task] = relationship(back_populates="nudges")


class Escalation(Base):
    __tablename__ = "escalations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)

    task: Mapped[Task] = relationship(back_populates="escalations")


class OutreachDraft(Base):
    __tablename__ = "outreach_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    contact_name: Mapped[str] = mapped_column(String(120))
    contact_email: Mapped[str] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(40), default="gmail")  # gmail|linkedin|instagram
    contact_handle: Mapped[str] = mapped_column(String(200), default="")
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="draft")  # draft|approved|sent|replied|rejected
    reply_snippet: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    task: Mapped[Task] = relationship(back_populates="outreach_drafts")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meeting_id: Mapped[int | None] = mapped_column(ForeignKey("meetings.id"), nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(80))
    detail: Mapped[str] = mapped_column(Text, default="")
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    # slack = outbound Slack / outreach / deliverables; local = localhost pipeline
    lane: Mapped[str] = mapped_column(String(20), default="local", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    meeting: Mapped[Meeting | None] = relationship(back_populates="audit_events")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class ChatMessage(Base):
    """In-app FollowThrough chat: assignment posts + 1:1 texts."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meetings.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40), default="system")  # system|assign|dm|outreach
    from_name: Mapped[str] = mapped_column(String(120), default="FollowThrough")
    to_name: Mapped[str] = mapped_column(String(120), default="")
    to_email: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

# ---------------------------------------------------------------------------
# Intelligent workspace: conversations, shared project context, artifacts, LLM
# ---------------------------------------------------------------------------


class Conversation(Base):
    """A Slack channel thread (real or simulated). Linked to a Meeting row."""

    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(40), index=True, default="T_DEMO")
    channel_id: Mapped[str] = mapped_column(String(80), index=True)
    thread_ts: Mapped[str] = mapped_column(String(40), default="")  # "" = channel root
    channel_name: Mapped[str] = mapped_column(String(120), default="")
    meeting_id: Mapped[int | None] = mapped_column(ForeignKey("meetings.id"), nullable=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(40), default="")
    user_name: Mapped[str] = mapped_column(String(120), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    ts: Mapped[str] = mapped_column(String(40), default="")
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False)
    intent: Mapped[str] = mapped_column(String(40), default="")
    intent_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    nlp_json: Mapped[str] = mapped_column(Text, default="")
    blocks_json: Mapped[str] = mapped_column(Text, default="")  # bot Block Kit payload
    delivery: Mapped[str] = mapped_column(String(60), default="")  # simulated|slack_api|outbox
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ProjectContext(Base):
    """Shared, versioned project facts extracted from a discussion."""

    __tablename__ = "project_contexts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(40), index=True, default="T_DEMO")
    name: Mapped[str] = mapped_column(String(200), default="")
    fields_json: Mapped[str] = mapped_column(Text, default="{}")
    provenance_json: Mapped[str] = mapped_column(Text, default="{}")  # field -> source message
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class Artifact(Base):
    """One generated deliverable version (pptx / website / docx / email / csv)."""

    __tablename__ = "artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    lineage_id: Mapped[str] = mapped_column(String(40), index=True)  # stable across versions
    version: Mapped[int] = mapped_column(Integer, default=1)
    kind: Mapped[str] = mapped_column(String(30))  # presentation|website|document|email|spreadsheet|ideas
    template_id: Mapped[str] = mapped_column(String(80), default="")
    execution_mode: Mapped[str] = mapped_column(String(20), default="")
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    context_version: Mapped[int] = mapped_column(Integer, default=0)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meeting_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    file_path: Mapped[str] = mapped_column(String(500), default="")  # relative to ARTIFACT_DIR
    zip_path: Mapped[str] = mapped_column(String(500), default="")
    content_json: Mapped[str] = mapped_column(Text, default="{}")  # rendered field values
    overrides_json: Mapped[str] = mapped_column(Text, default="{}")  # artifact-specific options
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    approval_status: Mapped[str] = mapped_column(String(30), default="pending_review")
    approved_by: Mapped[str] = mapped_column(String(120), default="")
    revision_note: Mapped[str] = mapped_column(Text, default="")
    generated_by: Mapped[str] = mapped_column(String(40), default="local")  # local|local+llm
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LLMUsage(Base):
    """Every *attempted* hosted-LLM call (and cache hits / budget refusals)."""

    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(40), index=True, default="T_DEMO")
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purpose: Mapped[str] = mapped_column(String(60), default="")
    mode: Mapped[str] = mapped_column(String(20), default="")
    model: Mapped[str] = mapped_column(String(80), default="")
    outcome: Mapped[str] = mapped_column(String(30), default="")  # called|cache_hit|budget_blocked|no_credentials|error|local_only
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    est_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    detail: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LLMCache(Base):
    __tablename__ = "llm_cache"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(40), index=True)
    purpose: Mapped[str] = mapped_column(String(60), default="")
    response: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
