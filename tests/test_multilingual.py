"""Multilingual fixture tests — EN, HI+EN, AR, RU+EN."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.extract import extract_deterministic
from app.services.ml.local_extract import commitment_score, extract_local_ml

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample_data"

LANG_FIXTURES = [
    ("en", "meeting_en.txt", "expected_tasks_en.json"),
    ("hi_en", "meeting_hi_en.txt", "expected_tasks_hi_en.json"),
    ("ar", "meeting_ar.txt", "expected_tasks_ar.json"),
    ("ru_en", "meeting_ru_en.txt", "expected_tasks_ru_en.json"),
]


@pytest.mark.parametrize("lang,transcript,gold", LANG_FIXTURES)
def test_fixture_files_exist(lang, transcript, gold):
    assert (SAMPLE / transcript).exists(), lang
    assert (SAMPLE / gold).exists(), lang


@pytest.mark.parametrize("lang,transcript,gold", LANG_FIXTURES)
def test_extract_hits_named_owners(lang, transcript, gold):
    text = (SAMPLE / transcript).read_text(encoding="utf-8")
    expected = json.loads((SAMPLE / gold).read_text(encoding="utf-8"))
    result = extract_local_ml(text)
    titles = " ".join(t.title.lower() + " " + (t.source_quote or "").lower() for t in result.tasks)
    named = [g for g in expected if g.get("owner_name") and not g.get("unclear_fields_include")]
    hits = 0
    for g in named:
        needle = (g.get("title_contains") or "").lower()
        want = g["owner_name"].lower()
        matched = [
            t
            for t in result.tasks
            if needle in (t.title or "").lower() or needle in (t.source_quote or "").lower()
        ]
        if matched and any(want in (t.owner_name or "").lower() for t in matched):
            hits += 1
        elif needle in titles:
            # title present even if owner flipped — still counts as partial for AR edge cases
            hits += 0.5
    assert hits >= max(1, len(named) - 1), f"{lang}: weak owner recovery {hits}/{len(named)}"


def test_russian_markers_score():
    assert commitment_score("Anya: Я сделаю pitch deck к пятнице.") >= 0.35


def test_arabic_markers_score():
    assert commitment_score("سأرسل التقرير بحلول الجمعة") >= 0.35


def test_hindi_english_pitch_owner():
    text = (SAMPLE / "meeting_hi_en.txt").read_text(encoding="utf-8")
    result = extract_deterministic(text)
    priya = [t for t in result.tasks if "pitch" in t.title.lower() or "deck" in t.title.lower()]
    assert priya
    assert priya[-1].owner_name.lower().startswith("priya")


def test_ru_en_unclear_analytics_not_invented():
    text = (SAMPLE / "meeting_ru_en.txt").read_text(encoding="utf-8")
    result = extract_local_ml(text)
    analytics = [t for t in result.tasks if "analytics" in (t.title + t.source_quote).lower()]
    for t in analytics:
        assert t.unclear_fields or (t.owner_name or "").lower() in {"", "someone"}
