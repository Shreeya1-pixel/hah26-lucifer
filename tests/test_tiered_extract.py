"""Tiered extract: LLM skipped when fusion is confident; gray stays HITL."""

from app.services.extract import extract_deterministic, extract_tasks
from app.services.ml.tier_stats import get_stats, reset_stats


def test_deterministic_enriches_with_xai():
    text = """
Organiser: Who owns the pitch?
Priya: I'll own the pitch deck by Friday.
Amit: I'll send vendor outreach by tomorrow.
"""
    result = extract_deterministic(text)
    assert result.tasks
    for t in result.tasks:
        assert t.evidence.get("method") == "dempster-shafer-noisy-or"
        assert t.xai.get("suggested_action")
        assert t.verdict in {"commit", "needs_confirm"}


def test_extract_tasks_skips_llm_without_key(monkeypatch):
    reset_stats()
    monkeypatch.setattr("app.services.extract.settings.openai_api_key", "")
    text = open("sample_data/meeting_en.txt", encoding="utf-8").read()
    result = extract_tasks(text)
    assert result.engine in {"deterministic", "local-ml", "local-ml-lora"}
    assert result.llm_skipped is True
    assert result.tier_summary.get("llm_skipped") is True
    stats = get_stats()
    assert stats["total_requests"] >= 1
    assert stats["llm_calls_saved"] >= 1


def test_soft_hedge_not_hard_commit():
    text = """
Organiser: We should figure the analytics out later somehow.
Someone: maybe the team will look into it soon.
"""
    result = extract_deterministic(text)
    # Either ignored entirely or marked needs_confirm / unclear — never a confident invent
    for t in result.tasks:
        assert t.confidence <= 0.55 or t.unclear_fields or t.verdict != "commit"
        if t.owner_name:
            assert t.owner_name.lower() not in {"noah", "priya", "amit"} or "owner" in t.unclear_fields


def test_parse_deadline_helpers():
    from datetime import datetime

    from app.services.extract import parse_deadline

    now = datetime(2026, 11, 30, 12, 0, 0)
    assert parse_deadline("tomorrow", now=now).day == 1
    assert parse_deadline("soon", now=now) is None
    assert parse_deadline("2026-12-05", now=now).year == 2026
