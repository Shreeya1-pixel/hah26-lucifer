from app.services.extract import ExtractedTask, apply_unclear_flags, is_vague_deadline, is_vague_owner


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