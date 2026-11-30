"""Character n-gram cosine similarity to commitment / hedge / deadline corpora.

N-gram commitment phrase banks for meeting language (EN + HI-EN + AR + RU-EN).
"""

from __future__ import annotations

import math
from collections import Counter

NGRAM_SIZE = 3
_MATCH_THRESHOLD = 0.22
_SATURATION = 0.55

_CORPUS: dict[str, list[str]] = {
    "commitment": [
        "I'll own the pitch deck by Friday",
        "I will send the vendor outreach tonight",
        "let me take the landing page",
        "assigned to Priya — draft ready by Friday",
        "karunga pitch deck Friday tak",
        "سأرسل التقرير بحلول الجمعة",
        "final decision: Amit will handle outreach",
        "confirmed — I'll prepare the budget report",
        "I'll deliver the analytics dashboard next week",
    ],
    "hedge": [
        "someone should look into this soon",
        "we will figure it out later",
        "maybe assign this to the team ASAP",
        "anybody can pick this up whenever",
        "jaldi karenge somehow",
        "قريبا سيقوم أحد بذلك",
        "TBD owner, start soon",
    ],
    "deadline": [
        "by Friday",
        "before next week",
        "deadline 2026-12-05",
        "tomorrow EOD",
        "Friday tak",
        "بحلول الجمعة",
        "by end of day",
    ],
    "owner_named": [
        "Priya will",
        "Amit will",
        "Sara will",
        "Layla will",
        "Omar will",
        "assigned to Noah",
        "owner: Priya",
    ],
}


def _char_ngrams(text: str, n: int = NGRAM_SIZE) -> Counter:
    normalized = text.lower()
    if len(normalized) < n:
        return Counter()
    return Counter(normalized[i : i + n] for i in range(len(normalized) - n + 1))


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(a[k] * b.get(k, 0) for k in a)
    mag_a = math.sqrt(sum(v * v for v in a.values()))
    mag_b = math.sqrt(sum(v * v for v in b.values()))
    denom = mag_a * mag_b
    return dot / denom if denom > 0 else 0.0


_CORPUS_VECTORS: dict[str, Counter] = {}
for _family, _samples in _CORPUS.items():
    merged: Counter = Counter()
    for s in _samples:
        merged.update(_char_ngrams(s))
    _CORPUS_VECTORS[_family] = merged


def ngram_family_scores(text: str) -> dict[str, float]:
    """Return per-family cosine similarities (raw, not saturated)."""
    if not text or len(text) < NGRAM_SIZE:
        return {k: 0.0 for k in _CORPUS_VECTORS}
    vec = _char_ngrams(text)
    return {fam: round(_cosine(vec, corp), 4) for fam, corp in _CORPUS_VECTORS.items()}


def ngram_commitment_similarity(text: str) -> tuple[float, list[str]]:
    """
    Score how commitment-like the text is vs hedge language.

    Returns (score∈[0,1], matched_families).
    Commitment/owner/deadline raise score; hedge alone does not count as match.
    """
    scores = ngram_family_scores(text)
    matched = [f for f, s in scores.items() if s >= _MATCH_THRESHOLD and f != "hedge"]
    commit = scores.get("commitment", 0.0)
    owner = scores.get("owner_named", 0.0)
    deadline = scores.get("deadline", 0.0)
    hedge = scores.get("hedge", 0.0)

    if not matched and commit < _MATCH_THRESHOLD:
        # Pure hedge → soft negative evidence (caller may use separately)
        return (0.0, ["hedge"] if hedge >= _MATCH_THRESHOLD else [])

    raw = max(commit, owner * 0.85, deadline * 0.7)
    # Hedge dilutes commitment belief slightly
    if hedge >= _MATCH_THRESHOLD:
        raw *= 0.7
    normalized = round(min(raw / _SATURATION, 1.0), 3)
    return normalized, matched or (["commitment"] if raw > 0 else [])
