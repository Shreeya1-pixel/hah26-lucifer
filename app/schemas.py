from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ConsentIn(BaseModel):
    accepted: bool


class MeetingCreate(BaseModel):
    title: str = "Untitled meeting"
    transcript: str = ""
    language_note: str = ""
    organiser_name: str = "Organiser"
    organiser_email: str = "organiser@example.com"
    consent_accepted: bool = False
    next_meeting_at: datetime | None = None


class TaskOut(BaseModel):
    id: int
    meeting_id: int
    title: str
    owner_name: str
    owner_email: str
    deadline: datetime | None
    status: str
    source_quote: str
    confidence: float
    unclear_fields: list[str]
    blocker_reason: str
    helper_type: str
    ignored_nudges: int
    accept_token: str = ""
    links: dict[str, str] = {}
    verdict: str = ""
    tier: int = 1
    xai: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)

    class Config:
        from_attributes = True


class TaskPatch(BaseModel):
    title: str | None = None
    owner_name: str | None = None
    owner_email: str | None = None
    deadline: datetime | None = None
    unclear_fields: list[str] | None = None
    helper_type: str | None = None


class MeetingOut(BaseModel):
    id: int
    title: str
    language_note: str
    transcript: str
    organiser_name: str
    organiser_email: str
    consent_accepted: bool
    status: str
    next_meeting_at: datetime | None
    audio_discarded: bool
    tasks: list[TaskOut] = Field(default_factory=list)

    class Config:
        from_attributes = True


class ExtractedTask(BaseModel):
    title: str
    owner_name: str = ""
    owner_email: str = ""
    deadline: str | None = None  # ISO or relative text
    source_quote: str
    confidence: float = 0.7
    unclear_fields: list[str] = Field(default_factory=list)
    helper_type: str = ""
    verdict: str = "commit"  # commit | needs_confirm | ignore
    tier: int = 1
    evidence: dict[str, Any] = Field(default_factory=dict)
    xai: dict[str, Any] = Field(default_factory=dict)


class ExtractResult(BaseModel):
    tasks: list[ExtractedTask]
    engine: str
    notes: str = ""
    tier_summary: dict[str, Any] = Field(default_factory=dict)
    llm_skipped: bool = False


class RecapOut(BaseModel):
    meeting_id: int
    done: list[str]
    slipped: list[str]
    blocked: list[str]
    pending: list[str]
    text: str


class OutreachProgress(BaseModel):
    task_id: int
    total: int
    drafted: int
    approved: int
    sent: int
    replied: int
    rejected: int
    by_channel: dict[str, dict[str, int]] = Field(default_factory=dict)


class AuditOut(BaseModel):
    id: int
    meeting_id: int | None
    correlation_id: str
    event_type: str
    detail: str
    success: bool
    created_at: datetime

    class Config:
        from_attributes = True


class DemoStepOut(BaseModel):
    step: str
    ok: bool
    detail: Any = None