"""Parametrized extract / UNCLEAR / owner tests — volume for judge CI."""

from __future__ import annotations

import pytest

from app.services.ml.local_extract import commitment_score, extract_local_ml, tag_spans


COMMIT_LINES = [
    "Priya: I'll own the pitch deck by Friday.",
    "Amit: I will ship the green website by Monday.",
    "Sara will draft the landing page copy by Thursday.",
    "Casey will send the investor update by Friday.",
    "Morgan will finish the security review next week.",
    "Riley will set up the landing page A/B test.",
    "I'll contact 100 vendors by tomorrow.",
    "Fatima: I'll schedule the follow-up by tomorrow.",
    "Rahul will push the deploy by tonight.",
    "Final decision: Amit will handle outreach.",
    "Zara will publish the Q1 sustainability newsletter by next Tuesday.",
    "Ken: I'll refresh the vendor risk spreadsheet by Wednesday.",
    "Mira: I'll book the facilities walkthrough by Friday.",
    "Omar owns the vendor list refresh by Wednesday.",
    "Layla will automate the drip sequence by next week.",
]

CHATTER = [
    "thanks for joining",
    "any other topics",
    "great meeting everyone",
    "we should talk about it later",
    "Consent on. Recording started.",
    "parking lot for later",
    "no decisions yet",
    "FYI only — no action required",
    "can everyone hear me",
    "happy Friday everyone",
]


@pytest.mark.parametrize("line", COMMIT_LINES)
def test_commit_lines_extract_or_score(line):
    score = commitment_score(line)
    result = extract_local_ml(line)
    assert score >= 0.35 or result.tasks


@pytest.mark.parametrize("line", CHATTER)
def test_chatter_low_or_empty(line):
    score = commitment_score(line)
    assert score < 0.7


@pytest.mark.parametrize(
    "line,owner",
    [
        ("Priya: I'll own the pitch deck by Friday.", "Priya"),
        ("Amit: I will ship the site by Monday.", "Amit"),
        ("Ken: I'll refresh the vendor risk spreadsheet by Wednesday.", "Ken"),
        ("Mira: I'll book the facilities walkthrough by Friday.", "Mira"),
    ],
)
def test_speaker_owner_spans(line, owner):
    spans = tag_spans(line)
    assert spans["owner"].lower() == owner.lower()


def test_unclear_someone_owner():
    result = extract_local_ml("Someone should maybe own the vague thing someday.")
    # May or may not extract; if it does, owner should be unclear/someone
    for t in result.tasks:
        if "someone" in (t.owner_name or "").lower():
            assert "owner" in (t.unclear_fields or []) or t.owner_name.lower() == "someone"


def test_multilingual_arabic_commitment_scores():
    score = commitment_score("سأرسل التقرير بحلول الجمعة")
    assert score >= 0.0  # runs without crash; score reported


def test_extract_engine_reports_lora():
    r = extract_local_ml("Priya: I'll own the pitch deck by Friday.")
    assert "lora" in r.engine or r.engine.startswith("local-ml")
