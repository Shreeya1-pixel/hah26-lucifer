"""FollowThrough fusion / n-gram / verifier / XAI unit tests."""

from app.schemas import ExtractedTask
from app.services.ml.drift import get_drift_status, observe_confidence, reset_drift
from app.services.ml.feedback import get_feedback_stats, record_feedback, reset_feedback
from app.services.ml.fusion import ds_noisy_or, enrich_task, fuse_commitment
from app.services.ml.ngram_commitment import ngram_commitment_similarity
from app.services.ml.tier_stats import get_stats, record, reset_stats
from app.services.ml.verifier import verify_task


def test_ds_noisy_or_properties():
    assert ds_noisy_or(0.0, 0.0) == 0.0
    assert ds_noisy_or(1.0, 0.2) == 1.0
    # two moderate signals strengthen
    assert ds_noisy_or(0.4, 0.4) == round(1 - 0.6 * 0.6, 4)


def test_ngram_commitment_beats_hedge():
    commit_score, matched = ngram_commitment_similarity(
        "Priya: I'll own the pitch deck by Friday. Confirmed."
    )
    hedge_score, hedge_m = ngram_commitment_similarity(
        "Someone should look into this soon whenever."
    )
    assert commit_score > hedge_score
    assert matched
    assert hedge_score == 0.0 or "hedge" in hedge_m or hedge_score < commit_score


def test_fuse_clear_commitment_high():
    t = ExtractedTask(
        title="own the pitch deck",
        owner_name="Priya",
        deadline="Friday",
        source_quote="Priya: I'll own the pitch deck by Friday.",
        confidence=0.8,
    )
    ev = fuse_commitment(t)
    assert ev["method"] == "dempster-shafer-noisy-or"
    assert "layers" in ev
    assert ev["confidence"] >= 0.55


def test_fuse_unclear_capped():
    t = ExtractedTask(
        title="look into analytics",
        owner_name="someone",
        deadline="soon",
        source_quote="Organiser: assign this to someone, start soon.",
        confidence=0.9,
        unclear_fields=["owner", "deadline"],
    )
    ev = fuse_commitment(t)
    assert ev["confidence"] <= 0.45


def test_verifier_rejects_ungrounded_owner():
    t = ExtractedTask(
        title="send report",
        owner_name="Noah",
        deadline="Friday",
        source_quote="We should send the report by Friday.",  # Noah not grounded
        confidence=0.8,
    )
    ev = fuse_commitment(t)
    v = verify_task(t, ev)
    assert v["verdict"] == "needs_confirm"
    assert v["clear_owner"] is True
    assert "owner" in v["force_unclear"]


def test_enrich_adds_xai():
    t = ExtractedTask(
        title="own the pitch deck",
        owner_name="Priya",
        deadline="Friday",
        source_quote="Priya: I'll own the pitch deck by Friday.",
        confidence=0.8,
    )
    out = enrich_task(t)
    assert out.xai.get("detected_layer")
    assert out.evidence.get("layers")
    assert out.verdict in {"commit", "needs_confirm"}


def test_tier_stats_savings():
    reset_stats()
    record(1)
    record(1)
    record(2)
    record(3)
    s = get_stats()
    assert s["total_requests"] == 4
    assert s["llm_calls_saved"] == 3
    assert s["llm_savings_pct"] == 75.0


def test_feedback_fn_heavier_than_fp():
    reset_feedback()
    record_feedback("false_commitment")
    w_fp = get_feedback_stats()["weights"]["ngram"]
    reset_feedback()
    record_feedback("missed_commitment")
    w_fn = get_feedback_stats()["weights"]["ngram"]
    # FN boosts ngram; FP shrinks — after one each from 1.0, FN > FP path
    assert w_fn > 1.0
    assert w_fp < 1.0


def test_drift_observes():
    reset_drift()
    for _ in range(25):
        observe_confidence(0.8)
    st = get_drift_status()
    assert st["samples"] >= 20
    assert "psi_score" in st
