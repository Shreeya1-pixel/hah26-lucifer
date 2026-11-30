"""Meta-judge for extractions — reject soft hedges / invented owners.

Second-pass verifier: second pass before irreversible action (here: task create).
"""

from __future__ import annotations

import re
from typing import Any

from app.schemas import ExtractedTask

_SOFT_HEDGE = re.compile(
    r"(?i)\b(someone should|anybody|maybe we|figure it out|look into|"
    r"the team will|we will review|soon|asap|whenever)\b"
)
_COMMIT_HARD = re.compile(
    r"(?i)\b(i'?ll|i will|let me|final decision|assigned to|confirmed|"
    r"karunga|karungi|سأرسل|سأقوم)\b"
)


def verify_task(task: ExtractedTask, evidence: dict[str, Any]) -> dict[str, Any]:
    """
    Returns verdict: commit | needs_confirm | ignore
    May set force_unclear / clear_owner for caller.
    """
    from app.services.extract import is_vague_owner

    quote = task.source_quote or ""
    conf = float(evidence.get("confidence") or task.confidence or 0)
    layers = evidence.get("layers") or {}
    matched = evidence.get("ngram_matched") or []

    out: dict[str, Any] = {
        "verdict": "commit",
        "reason": "signals aligned",
        "tier": 1,
        "force_unclear": [],
        "clear_owner": False,
    }

    # Invented-looking owner: name not in quote and not first-person speaker commit
    owner = (task.owner_name or "").strip()
    if owner and not is_vague_owner(owner):
        in_quote = owner.lower() in quote.lower()
        first_person = bool(re.search(r"(?i)\b(i'?ll|i will|let me|سأ)\b", quote))
        speaker_line = bool(re.match(rf"(?i)^{re.escape(owner)}\s*:", quote.strip()))
        if not in_quote and not first_person and not speaker_line:
            out["verdict"] = "needs_confirm"
            out["reason"] = "owner not grounded in source quote"
            out["force_unclear"] = ["owner"]
            out["clear_owner"] = True
            out["tier"] = 2
            return out

    # Soft hedge without hard commit language
    if _SOFT_HEDGE.search(quote) and not _COMMIT_HARD.search(quote):
        if conf < 0.55 or "hedge" in matched or layers.get("ngram", 0) < 0.2:
            out["verdict"] = "ignore" if conf < 0.25 else "needs_confirm"
            out["reason"] = "soft hedge without hard commitment"
            out["force_unclear"] = list({*task.unclear_fields, "owner", "deadline"})
            out["tier"] = 2
            return out

    if task.unclear_fields:
        out["verdict"] = "needs_confirm"
        out["reason"] = "UNCLEAR fields require organiser"
        out["tier"] = 2
        return out

    if conf < 0.45:
        out["verdict"] = "needs_confirm"
        out["reason"] = "low fused confidence"
        out["tier"] = 2
        return out

    if conf >= 0.75 and layers.get("lexicon", 0) >= 0.5:
        out["tier"] = 1
        out["reason"] = "high-confidence multi-signal commit"
        return out

    out["tier"] = 2
    out["reason"] = "mid-band — confirm if organiser disagrees"
    return out
