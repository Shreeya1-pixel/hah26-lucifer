"""Explainable commitment breakdown — explainable commitment breakdown for FoW."""

from __future__ import annotations

import re
from typing import Any

from app.schemas import ExtractedTask

_HIGHLIGHTS: list[tuple[str, str]] = [
    ("high", r"(?i)\b(i'?ll|i will|let me|assigned to|final decision)\b"),
    ("high", r"(?i)\b(karunga|karungi|करूँगा|سأرسل|سأقوم|سوف)\b"),
    ("medium", r"(?i)\b(by friday|by tomorrow|next week|deadline|بحلول)\b"),
    ("medium", r"(?i)\b(priya|amit|sara|omar|layla|noah)\b"),
    ("low", r"(?i)\b(someone|anybody|the team|soon|asap|jaldi|قريبا)\b"),
]


def _find_spans(text: str) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    for severity, pat in _HIGHLIGHTS:
        for m in re.finditer(pat, text or ""):
            spans.append(
                {
                    "start": m.start(),
                    "end": m.end(),
                    "text": m.group(0),
                    "severity": severity,
                }
            )
    # de-dupe overlapping by start
    spans.sort(key=lambda s: (s["start"], -s["end"]))
    out: list[dict[str, Any]] = []
    last_end = -1
    for s in spans:
        if s["start"] >= last_end:
            out.append(s)
            last_end = s["end"]
    return out[:12]


def build_commitment_xai(
    task: ExtractedTask,
    evidence: dict[str, Any],
    verdict: dict[str, Any],
) -> dict[str, Any]:
    quote = task.source_quote or task.title
    layers = evidence.get("layers", {})
    matched = evidence.get("ngram_matched") or []

    primary = "action"
    if task.unclear_fields:
        primary = "needs_human_" + ",".join(task.unclear_fields)
    elif "owner_named" in matched or (task.owner_name and task.owner_name.lower() in quote.lower()):
        primary = "owned_commitment"
    elif "deadline" in matched:
        primary = "deadline_commitment"

    reasoning = [
        f"Lexicon/structure mass={layers.get('lexicon', 0):.2f}",
        f"N-gram phrase-bank mass={layers.get('ngram', 0):.2f} matched={matched}",
        f"Quote integrity mass={layers.get('quote_integrity', 0):.2f}",
        f"Clarity mass={layers.get('clarity', 0):.2f}",
        f"Fusion={evidence.get('method')} → confidence={evidence.get('confidence', 0):.2f}",
        f"Verifier verdict={verdict.get('verdict')} ({verdict.get('reason', '')})",
    ]

    suggested = "approve"
    if verdict.get("verdict") == "needs_confirm":
        suggested = "organiser_confirm_owner_or_deadline"
    elif verdict.get("verdict") == "ignore":
        suggested = "do_not_create_task"
    elif task.unclear_fields:
        suggested = "fill_unclear_fields_before_approve"

    return {
        "detected_layer": "Commitment extraction",
        "primary_vector": primary,
        "severity": "high" if evidence.get("confidence", 0) >= 0.75 else "medium" if evidence.get("confidence", 0) >= 0.45 else "low",
        "confidence_pct": round(float(evidence.get("confidence", 0)) * 100, 1),
        "heuristic_trigger": verdict.get("reason") or "multi-signal fusion",
        "triggering_substrings": _find_spans(quote),
        "matched_heuristics": matched + (["unclear:" + f for f in task.unclear_fields]),
        "reasoning_matrix": reasoning,
        "suggested_action": suggested,
        "tier_used": verdict.get("tier", 1),
        "category": "outreach" if task.helper_type == "outreach" else "general",
    }
