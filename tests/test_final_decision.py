from app.services.extract import ExtractedTask, collapse_final_decisions, extract_deterministic


def test_final_decision_keeps_last_commitment():
    transcript = """
Noah: Who owns the pitch deck?
Amit: I'll own the pitch deck by Monday.
Priya: Actually I'll send the pitch deck by Friday.
Noah: Final — Priya owns it.
Priya: I'll send the pitch deck by Friday.
"""
    result = extract_deterministic(transcript)
    deck = [t for t in result.tasks if "pitch" in t.title.lower() or "deck" in t.title.lower()]
    assert deck
    assert deck[0].owner_name.lower().startswith("priya")
    assert "friday" in (deck[0].deadline or "").lower() or "friday" in deck[0].source_quote.lower()


def test_collapse_helper_last_write_wins():
    a = ExtractedTask(title="Send pitch deck", owner_name="Amit", source_quote="A", deadline="Monday")
    b = ExtractedTask(title="Send the pitch deck", owner_name="Priya", source_quote="B", deadline="Friday")
    out = collapse_final_decisions([a, b])
    assert len(out) == 1
    assert out[0].owner_name == "Priya"