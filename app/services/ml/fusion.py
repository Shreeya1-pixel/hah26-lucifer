"""Dempster-Shafer Noisy-OR fusion for commitment confidence.

belief(commit) = 1 - Π(1 - m_i) across independent evidence layers:
  1. Lexicon / structure (speaker + commit marker + parseable deadline)
  2. N-gram phrase-bank similarity
  3. Quote integrity (source_quote overlap with title/owner)
  4. Clarity prior (inverse of UNCLEAR / hedge)

Dempster-Shafer noisy-OR fusion for meeting commitments.
"""

from __future__ import annotations

import re
from typing import Any

from app.schemas import ExtractedTask
from app.services.ml.ngram_commitment import ngram_commitment_similarity, ngram_family_scores


def ds_noisy_or(*beliefs: float) -> float:
    product = 1.0
    for m in beliefs:
        m = max(0.0, min(1.0, float(m)))
        product *= 1.0 - m
    return round(1.0 - product, 4)


def _lexicon_signal(task: ExtractedTask) -> float:
    """Structural clarity: named owner, parseable deadline, non-empty quote."""
    from app.services.extract import is_vague_deadline, is_vague_owner, parse_deadline

    m = 0.15  # base: we have a candidate task object
    if task.owner_name and not is_vague_owner(task.owner_name):
        m += 0.35
    if task.deadline and parse_deadline(task.deadline) is not None:
        m += 0.30
    elif task.deadline and not is_vague_deadline(task.deadline):
        m += 0.15
    if task.source_quote and len(task.source_quote) > 12:
        m += 0.15
    return min(m, 1.0)


def _quote_integrity(task: ExtractedTask) -> float:
    """Does the quote actually mention the owner or key title words?"""
    q = (task.source_quote or "").lower()
    if not q:
        return 0.05
    hits = 0
    owner = (task.owner_name or "").strip().lower()
    if owner and owner in q:
        hits += 1
    words = re.findall(r"[a-zA-Z\u0600-\u06FF\u0900-\u097F]{4,}", (task.title or "").lower())
    overlap = sum(1 for w in words[:4] if w in q)
    if overlap:
        hits += 1
    if re.search(r"(?i)\b(i'?ll|i will|will|assigned|سأ|سوف)\b", q):
        hits += 1
    return {0: 0.1, 1: 0.4, 2: 0.65, 3: 0.85}.get(min(hits, 3), 0.1)


def _clarity_signal(task: ExtractedTask) -> float:
    unclear = list(task.unclear_fields or [])
    if not unclear:
        return 0.55
    # Each unclear field reduces clarity mass
    return max(0.05, 0.55 - 0.25 * len(unclear))


def fuse_commitment(task: ExtractedTask) -> dict[str, Any]:
    """Compute fused confidence + per-layer masses."""
    text = f"{task.title} {task.source_quote}"
    ngram_score, matched = ngram_commitment_similarity(text)
    families = ngram_family_scores(text)

    m_lex = _lexicon_signal(task)
    m_ngram = ngram_score
    m_quote = _quote_integrity(task)
    m_clear = _clarity_signal(task)

    fused = ds_noisy_or(m_lex, m_ngram, m_quote, m_clear)

    # Floor: known clear DECISION-style tasks shouldn't collapse
    if not task.unclear_fields and m_lex >= 0.7:
        fused = max(fused, 0.72)

    # Cap when unclear (preserve existing product rule)
    if task.unclear_fields:
        fused = min(fused, 0.45)

    return {
        "confidence": round(fused, 4),
        "layers": {
            "lexicon": round(m_lex, 4),
            "ngram": round(m_ngram, 4),
            "quote_integrity": round(m_quote, 4),
            "clarity": round(m_clear, 4),
        },
        "ngram_families": families,
        "ngram_matched": matched,
        "method": "dempster-shafer-noisy-or",
    }


def enrich_task(task: ExtractedTask) -> ExtractedTask:
    """Attach fused confidence + evidence onto the task (mutates + returns)."""
    from app.services.ml.verifier import verify_task
    from app.services.ml.xai import build_commitment_xai

    evidence = fuse_commitment(task)
    task.confidence = evidence["confidence"]
    verdict = verify_task(task, evidence)
    xai = build_commitment_xai(task, evidence, verdict)
    task.evidence = evidence
    task.xai = xai
    task.verdict = verdict["verdict"]
    task.tier = verdict.get("tier", 1)
    # Verifier may force UNCLEAR / strip invented owners
    if verdict.get("force_unclear"):
        for field in verdict["force_unclear"]:
            if field not in task.unclear_fields:
                task.unclear_fields.append(field)
        task.unclear_fields = sorted(set(task.unclear_fields))
        task.confidence = min(task.confidence, 0.45)
    if verdict.get("clear_owner"):
        task.owner_name = ""
        task.owner_email = ""
    return task
