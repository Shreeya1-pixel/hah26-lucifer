"""Human feedback loop — patch corrections update category weights (local)."""

from __future__ import annotations

from typing import Any

# Soft weights nudged by organiser corrections (in-memory for demo)
_WEIGHTS = {
    "lexicon": 1.0,
    "ngram": 1.0,
    "quote_integrity": 1.0,
    "clarity": 1.0,
}

_STATS = {
    "feedback_total": 0,
    "correct": 0,
    "false_commitment": 0,  # FP — extracted but organiser rejected/ignored
    "missed_commitment": 0,  # FN — organiser added missing work
    "corrections": 0,
    "retraining_count": 0,
}


def get_weights() -> dict[str, float]:
    return dict(_WEIGHTS)


def record_feedback(
    verdict: str,
    *,
    snapshot: dict[str, Any] | None = None,
    fields_changed: list[str] | None = None,
) -> dict[str, Any]:
    """
    verdict: correct | false_commitment | missed_commitment | correction
    FN weighted heavier than FP (FN-weighted Bayesian posture).
    """
    _STATS["feedback_total"] += 1
    v = (verdict or "correction").lower()
    if v not in _STATS:
        v = "corrections"
        _STATS["corrections"] += 1
    else:
        _STATS[v] += 1

    # Weight tweaks
    if v == "false_commitment":
        _WEIGHTS["ngram"] = max(0.5, _WEIGHTS["ngram"] * 0.9)
        _WEIGHTS["lexicon"] = max(0.5, _WEIGHTS["lexicon"] * 0.95)
    elif v == "missed_commitment":
        _WEIGHTS["ngram"] = min(1.5, _WEIGHTS["ngram"] * 1.1)  # FN heavier
        _WEIGHTS["clarity"] = min(1.5, _WEIGHTS["clarity"] * 1.05)
    elif v == "correction" and fields_changed:
        if "owner" in fields_changed:
            _WEIGHTS["quote_integrity"] = min(1.5, _WEIGHTS["quote_integrity"] * 1.08)
        if "deadline" in fields_changed:
            _WEIGHTS["lexicon"] = min(1.5, _WEIGHTS["lexicon"] * 1.05)

    if _STATS["feedback_total"] and _STATS["feedback_total"] % 10 == 0:
        _STATS["retraining_count"] += 1

    return {
        "ok": True,
        "verdict": v,
        "weights": get_weights(),
        "stats": get_feedback_stats(),
        "snapshot_keys": list((snapshot or {}).keys()),
    }


def get_feedback_stats() -> dict[str, Any]:
    total = max(_STATS["feedback_total"], 1)
    fp = _STATS["false_commitment"]
    fn = _STATS["missed_commitment"]
    return {
        **_STATS,
        "false_positive_rate": round(fp / total, 4),
        "false_negative_rate": round(fn / total, 4),
        "weights": get_weights(),
    }


def reset_feedback() -> None:
    for k in _WEIGHTS:
        _WEIGHTS[k] = 1.0
    for k in _STATS:
        _STATS[k] = 0
