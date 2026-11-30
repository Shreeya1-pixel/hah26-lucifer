from pathlib import Path

from app.services.extract import extract_deterministic

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample_data"


def test_hi_en_extraction_core_tasks():
    text = (SAMPLE / "meeting_hi_en.txt").read_text(encoding="utf-8")
    result = extract_deterministic(text)
    titles = " | ".join(t.title.lower() for t in result.tasks)
    assert "pitch" in titles or "deck" in titles
    assert any("vendor" in t.title.lower() or "outreach" in t.title.lower() for t in result.tasks)
    priya = [t for t in result.tasks if "pitch" in t.title.lower() or "deck" in t.title.lower()]
    assert priya
    assert priya[-1].owner_name.lower().startswith("priya")


def test_arabic_sample_has_budget_or_decision():
    text = (SAMPLE / "meeting_ar.txt").read_text(encoding="utf-8")
    result = extract_deterministic(text)
    assert result.tasks
    joined = " ".join(t.title + t.source_quote for t in result.tasks)
    assert "budget" in joined.lower() or "ميزانية" in joined or "friday" in joined.lower()