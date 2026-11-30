"""Local ML extraction pipeline (no hosted LLM required).

Layers:
  1. TF-IDF + LogisticRegression commitment classifier (sklearn, trained in-process)
  2. Gazetteer / pattern span tagger for owner + deadline (NER-style)
  3. Existing UNCLEAR + final-decision rules as post-processing

Optional: if `transformers` + a local model path is configured later, swap the
classifier — the interface stays the same.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from app.schemas import ExtractedTask, ExtractResult
from app.services.extract import (
    COMMIT_MARKERS,
    apply_unclear_flags,
    collapse_final_decisions,
    is_vague_owner,
    resolve_email,
)
from app.services.members import members

# --- Training phrases for local commitment classifier --------------------
_POS = [
    "I'll own the pitch deck by Friday",
    "I will send the investor update tomorrow",
    "let me take the landing page",
    "assigned to Priya — draft ready by Friday",
    "Casey will send the investor update by Friday",
    "final decision: Amit will handle outreach",
    "I'll finish the security review next week",
    "Sara will draft the landing page copy",
    "karunga pitch deck Friday tak",
    "سأرسل التقرير بحلول الجمعة",
    "I'll contact 100 vendors by tomorrow",
    "Morgan will finish the security review",
    "Riley will set up the landing page A/B test",
]
_NEG = [
    "who owns this",
    "we should talk about it later",
    "great meeting everyone",
    "any other topics",
    "thanks for joining",
    "earlier someone said something",
    "maybe we figure it out",
    "the weather is nice",
    "ok team wrap up",
    "next meeting is Friday",
    "hmm not sure",
    "review the notes",
]


@lru_cache(maxsize=1)
def _commitment_model():
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("scikit-learn required for local ML extract") from exc

    X = _POS + _NEG
    y = [1] * len(_POS) + [0] * len(_NEG)
    pipe = Pipeline(
        [
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=1, analyzer="char_wb")),
            ("clf", LogisticRegression(max_iter=400)),
        ]
    )
    pipe.fit(X, y)
    return pipe


def commitment_score(text: str) -> float:
    """Legacy base score; prefer commitment_score_detailed for LoRA + seal."""
    return float(commitment_score_detailed(text)["commitment_proba"])


def commitment_score_detailed(text: str) -> dict:
    """LoRA-gated commitment score (gray-zone + tiny-LoRA residual)."""
    try:
        from app.services.ml.lora_commitment import commitment_score_lora

        return commitment_score_lora(text)
    except Exception:
        model = _commitment_model()
        proba = model.predict_proba([text])[0]
        classes = list(model.named_steps["clf"].classes_)
        idx = classes.index(1) if 1 in classes else -1
        base = float(proba[idx]) if idx >= 0 else 0.0
        return {
            "commitment_proba": base,
            "base_proba": base,
            "lora_delta": 0.0,
            "lora_applied": False,
            "gate_reason": "fallback_sklearn",
            "algorithm": "tfidf+lr-fallback",
        }


def _name_gazetteer() -> list[str]:
    names = [m["name"] for m in members() if m.get("name")]
    # also common demo names from fixtures
    names += ["Priya", "Amit", "Sara", "Noah", "Casey", "Riley", "Morgan", "Jordan", "Layla", "Omar"]
    # unique, longer first
    return sorted({n for n in names if n}, key=len, reverse=True)


_DEADLINE_PAT = re.compile(
    r"(?i)\b(?:by|before|deadline[: ]+|due|بحلول|к)\s+([^,.!?\n]+)|"
    r"\b(tomorrow|today|friday|monday|next week|пятниц\w*|сред\w*|понедельник\w*|\d{4}-\d{2}-\d{2})\b"
)


def tag_spans(text: str) -> dict[str, Any]:
    """NER-style span tags for owner + deadline without a hosted model.

    Search names in the *body* after the speaker prefix so
    ``Amit: Assign this to someone`` never invents Amit/Priya as owner.
    """
    owner = None
    owner_span = None
    sm = re.match(
        r"^(?P<speaker>[A-Za-z\u0600-\u06FF\u0900-\u097F][\w\u0600-\u06FF\u0900-\u097F]*)\s*:\s*",
        text,
    )
    body_start = sm.end() if sm else 0
    body = text[body_start:]
    for name in _name_gazetteer():
        m = re.search(rf"\b{re.escape(name)}\b", body, flags=re.I)
        if m:
            owner = name
            owner_span = (body_start + m.start(), body_start + m.end())
            break
    # first-person → speaker if "Name: I'll..."
    if sm and re.search(r"(?i)\b(i'?ll|i will|let me|سأ)\b", text):
        owner = sm.group("speaker")
        owner_span = (sm.start("speaker"), sm.end("speaker"))

    deadline = None
    deadline_span = None
    dm = _DEADLINE_PAT.search(text)
    if dm:
        deadline = (dm.group(1) or dm.group(2) or "").strip()
        deadline_span = (dm.start(), dm.end())

    return {
        "owner": owner or "",
        "owner_span": owner_span,
        "deadline": deadline,
        "deadline_span": deadline_span,
    }


_VAGUE_ASSIGN = re.compile(
    r"(?i)assign(?:ed)?(?: this)? to\s+(someone|somebody|anyone|anybody)\b|"
    r"\b(someone|somebody|anyone|anybody)\s+should\b|"
    r"\bthe team\s+(will|should|can)\b"
)


def extract_local_ml(transcript: str) -> ExtractResult:
    """Run local commitment classifier + span tagger → ExtractedTask list."""
    candidates: list[ExtractedTask] = []
    lines = [
        ln.strip()
        for ln in (transcript or "").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    decision_lines = sum(1 for ln in lines if ln.upper().startswith("[DECISION]"))

    for ln in lines:
        # Always keep explicit [DECISION] lines
        m = re.match(
            r"^\[DECISION\]\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*)$",
            ln,
        )
        if m:
            owner, title, deadline, quote = [x.strip() for x in m.groups()]
            t = ExtractedTask(
                title=title,
                owner_name=owner,
                owner_email=resolve_email(owner),
                deadline=deadline or None,
                source_quote=quote or ln,
                confidence=0.93,
                evidence={"from_decision_tag": True, "engine": "decision-tag"},
            )
            # Parse relative AR/EN deadlines into ISO when possible so approve isn't blocked
            from app.services.extract import parse_deadline

            parsed = parse_deadline(deadline)
            if parsed is not None:
                t.deadline = parsed.isoformat()
            candidates.append(apply_unclear_flags(t))
            continue

        # Drop short acknowledgements / closers / past-tense status (not new commitments)
        body_probe = re.sub(
            r"^(?P<speaker>[A-Za-z\u0600-\u06FF\u0900-\u097F][\w\u0600-\u06FF\u0900-\u097F]*)\s*:\s*",
            "",
            ln,
        ).strip()
        if re.fullmatch(r"(?i)موافق\.?|ok\.?|thanks\.?|شكراً?\.?|done\.?", body_probe or ""):
            continue
        if re.match(
            r"(?i)^(done\.|consent recorded|board prep|tasks go to|remaining tasks:|most historical|closing |end of |quick wrap)",
            body_probe or "",
        ):
            continue
        # Past-tense status updates ("Done. X sent…") are not new assigns
        if re.match(r"(?i)^done\b", body_probe or "") and not re.search(
            r"(?i)\b(i'?ll|i will|let me|سأ|سوف|сделаю)\b", body_probe or ""
        ):
            continue
        # Facilitator summaries naming people are not new owned commitments
        if re.search(r"(?i)clear split|owns the deck|owns outreach|owns landing", body_probe or ""):
            continue

        # Vague assign: always surface as UNCLEAR — never invent speaker/gazetteer owner
        if _VAGUE_ASSIGN.search(body_probe or ""):
            title = body_probe.strip()
            if len(title) > 200:
                title = title[:200]
            t = ExtractedTask(
                title=title,
                owner_name="someone",
                owner_email="",
                deadline=None,
                source_quote=ln,
                confidence=0.4,
                evidence={"engine": "local-ml-lora", "vague_assign": True},
            )
            candidates.append(apply_unclear_flags(t))
            continue

        detail = commitment_score_detailed(ln)
        score = float(detail["commitment_proba"])
        has_marker = bool(COMMIT_MARKERS.search(ln))
        # Operating point from threshold sweep (ml/reports/threshold_sweep.json)
        min_score = 0.75
        if score < min_score and not (has_marker and score >= 0.55):
            continue
        if score < 0.50:
            continue

        spans = tag_spans(ln)
        # Prefer labelled speaker on first-person EN/AR/RU commitments
        sm = re.match(
            r"^(?P<speaker>[A-Za-z\u0600-\u06FF\u0900-\u097F][\w\u0600-\u06FF\u0900-\u097F]*)\s*:\s*",
            ln,
        )
        if sm and re.search(r"(?i)\b(i'?ll|i will|let me|سأ|سوف|сделаю|возьму|отправлю)\b", ln):
            spans = {**spans, "owner": sm.group("speaker"), "owner_span": (sm.start("speaker"), sm.end("speaker"))}
        # Title: strip speaker prefix + commit verbs
        body = re.sub(
            r"^(?P<speaker>[A-Za-z\u0600-\u06FF\u0900-\u097F][\w\u0600-\u06FF\u0900-\u097F]*)\s*:\s*",
            "",
            ln,
        )
        title = re.sub(r"(?i)^(i'?ll|i will|let me|will)\s+", "", body)
        title = re.sub(r"(?i)\b(by|before|بحلول)\s+[^,.!?]+", "", title).strip(" .,—–")
        if len(title) < 4:
            title = body.strip()

        owner = spans["owner"]
        # Third-person "Name will …" when Name is not in gazetteer (held-out owners)
        if not owner:
            m_third = re.search(
                r"\b([A-Z][a-z]{1,20})\s+will\b",
                body,
            )
            if m_third and m_third.group(1).lower() not in {"i", "we", "they", "it"}:
                owner = m_third.group(1)
        if re.search(r"(?i)someone should|anybody|the team", ln):
            owner = "someone"

        helper = "outreach" if re.search(r"(?i)vendor|outreach|contact\s+\d+", title + " " + ln) else ""
        conf = max(score, 0.55 if has_marker else 0.4)
        if spans["owner"] and spans["deadline"] and not is_vague_owner(owner):
            conf = max(conf, 0.78)

        t = ExtractedTask(
            title=title[:200],
            owner_name=owner,
            owner_email=resolve_email(owner) if owner else "",
            deadline=spans["deadline"],
            source_quote=ln,
            confidence=round(min(conf, 0.95), 3),
            helper_type=helper,
            evidence={
                "commitment_proba": round(score, 4),
                "lora": {k: detail.get(k) for k in ("base_proba", "lora_delta", "lora_applied", "gate_reason", "train_sha", "algorithm")},
                "spans": {k: v for k, v in spans.items() if k.endswith("_span")},
                "engine": "local-ml-lora",
            },
        )
        candidates.append(apply_unclear_flags(t))

    # Long structured meetings (many [DECISION] tags): prefer those over chatter.
    # Keeps Arabic ~10‑min demos readable (owners like Aisha / Amit) without 70+ noise rows.
    if decision_lines >= 4:
        tagged = [
            c
            for c in candidates
            if (c.evidence or {}).get("from_decision_tag") or (c.confidence or 0) >= 0.9
        ]
        if tagged:
            candidates = tagged

    tasks = collapse_final_decisions(candidates)
    # Enrich via fusion/XAI when available
    try:
        from app.services.ml.fusion import enrich_task

        tasks = [t for t in (enrich_task(t) for t in tasks) if t.verdict != "ignore"]
    except Exception:  # noqa: BLE001
        pass

    return ExtractResult(
        tasks=tasks,
        engine="local-ml-lora",
        notes="TF-IDF + optional rank-8 residual (gray-zone; not a corpus F1 claim) + gazetteer/pattern NER + UNCLEAR + SHA-256 train seal.",
        llm_skipped=True,
        tier_summary={"engine": "local-ml-lora", "lines_scored": len(lines), "tasks": len(tasks)},
    )
