from pathlib import Path

from app.services.extract import (
    ExtractedTask,
    apply_unclear_flags,
    extract_deterministic,
    is_vague_deadline,
    is_vague_owner,
)
from app.services.ml.local_extract import extract_local_ml, tag_spans

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data"


def test_vague_owner_and_deadline_flagged_never_guessed():
    t = ExtractedTask(
        title="Look at analytics",
        owner_name="someone",
        deadline="soon",
        source_quote="someone should look soon",
        confidence=0.9,
    )
    out = apply_unclear_flags(t)
    assert "owner" in out.unclear_fields
    assert "deadline" in out.unclear_fields
    assert out.confidence <= 0.45


def test_vague_helpers():
    assert is_vague_owner("the team")
    assert is_vague_owner("")
    assert is_vague_deadline("ASAP")
    assert is_vague_deadline(None)
    assert not is_vague_deadline("Friday")


def test_assign_to_someone_never_invents_named_owner():
    """Damaging demo bug: vague line must not land on Priya/Amit."""
    spans = tag_spans("Amit: Assign this to someone. They should start soon.")
    assert spans["owner"] == "" or is_vague_owner(spans["owner"])

    text = (SAMPLE / "meeting_hi_en.txt").read_text(encoding="utf-8")
    for result in (extract_local_ml(text), extract_deterministic(text)):
        vague = [
            t
            for t in result.tasks
            if "assign this to someone" in (t.title + t.source_quote).lower()
        ]
        assert vague, f"{result.engine}: expected vague assign task to surface as UNCLEAR"
        for t in vague:
            assert is_vague_owner(t.owner_name) or not t.owner_name
            assert "owner" in t.unclear_fields
            assert t.owner_name.lower() not in {"priya", "amit", "sara", "noah"}