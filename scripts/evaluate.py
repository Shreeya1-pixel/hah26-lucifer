#!/usr/bin/env python3
"""Evaluate local ML extractor on labelled fixtures → docs/EVAL.md

Usage:
    PYTHONPATH=. python scripts/evaluate.py
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.ml.local_extract import extract_local_ml  # noqa: E402

SAMPLE = ROOT / "sample_data"
DOCS = ROOT / "docs"
FIXTURES = [
    ("en", SAMPLE / "meeting_en.txt", SAMPLE / "expected_tasks_en.json"),
    ("hi_en", SAMPLE / "meeting_hi_en.txt", SAMPLE / "expected_tasks_hi_en.json"),
    ("ar", SAMPLE / "meeting_ar.txt", SAMPLE / "expected_tasks_ar.json"),
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def match_task(tasks, gold: dict):
    needle = _norm(gold.get("title_contains") or gold.get("title") or "")
    cands = [t for t in tasks if needle and needle in _norm(t.title)]
    if not cands and needle:
        cands = [t for t in tasks if needle in _norm(t.title + " " + t.source_quote)]
    return cands[-1] if cands else None


@dataclass
class LangScore:
    lang: str
    gold: int = 0
    hits: int = 0
    pred: int = 0
    owner_ok: int = 0
    owner_n: int = 0
    unclear_ok: int = 0
    unclear_n: int = 0
    inventions: int = 0
    misses: list[str] = field(default_factory=list)

    @property
    def precision(self) -> float:
        # approximate: hits / predictions (matched golds as TP proxy)
        return self.hits / self.pred if self.pred else 0.0

    @property
    def recall(self) -> float:
        return self.hits / self.gold if self.gold else 0.0

    @property
    def unclear_acc(self) -> float:
        return self.unclear_ok / self.unclear_n if self.unclear_n else 1.0


def eval_lang(lang: str, transcript: str, gold: list[dict]) -> LangScore:
    result = extract_local_ml(transcript)
    preds = result.tasks
    sc = LangScore(lang=lang, gold=len(gold), pred=len(preds))
    matched = set()

    for g in gold:
        t = match_task(preds, g)
        gid = g.get("id") or g.get("title_contains") or "?"
        if t is None:
            sc.misses.append(f"{lang}: miss task '{gid}'")
            continue
        sc.hits += 1
        matched.add(id(t))

        want_unclear = set(g.get("unclear_fields_include") or g.get("unclear_fields") or [])
        got_unclear = set(t.unclear_fields or [])
        if want_unclear:
            sc.unclear_n += 1
            if want_unclear.issubset(got_unclear):
                sc.unclear_ok += 1
            else:
                sc.misses.append(
                    f"{lang}: UNCLEAR miss '{gid}' want={sorted(want_unclear)} got={sorted(got_unclear)}"
                )
            if "owner" in want_unclear:
                vague = {"someone", "أحد", "we", "the team", "team", "somebody", ""}
                if _norm(t.owner_name) not in vague and not _norm(t.owner_name).startswith("someone"):
                    if re.search(r"[A-Za-z\u0600-\u06FF]{3,}", t.owner_name or ""):
                        sc.inventions += 1
                        sc.misses.append(f"{lang}: invented owner '{t.owner_name}' on '{gid}'")

        owner = g.get("owner_name")
        if owner:
            sc.owner_n += 1
            if _norm(t.owner_name).startswith(_norm(owner)):
                sc.owner_ok += 1
            else:
                sc.misses.append(f"{lang}: owner miss '{gid}' want={owner} got={t.owner_name!r}")

    return sc


def main() -> int:
    scores: list[LangScore] = []
    for lang, tpath, gpath in FIXTURES:
        transcript = tpath.read_text(encoding="utf-8")
        gold = json.loads(gpath.read_text(encoding="utf-8"))
        if isinstance(gold, dict):
            gold = gold.get("tasks") or gold.get("expected") or []
        sc = eval_lang(lang, transcript, gold)
        scores.append(sc)
        print(f"== {lang} ==")
        print(
            f"  precision≈{sc.precision:.1%}  recall={sc.recall:.1%}  "
            f"UNCLEAR_acc={sc.unclear_acc:.1%}  owner={sc.owner_ok}/{sc.owner_n}  "
            f"inventions={sc.inventions}  pred={sc.pred} gold={sc.gold}"
        )
        for m in sc.misses:
            print(f"  MISS: {m}")

    DOCS.mkdir(exist_ok=True)
    lines = [
        "# FollowThrough extract evaluation",
        "",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "Engine: **local-ml** (TF-IDF commitment classifier + gazetteer/pattern NER + UNCLEAR rules).",
        "Honesty: small hand-labelled fixtures — regression baseline, not a production claim.",
        "",
        "| Lang | Precision (≈ hits/pred) | Recall | UNCLEAR acc | Owner acc | Inventions |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    all_misses: list[str] = []
    for sc in scores:
        owner_acc = sc.owner_ok / sc.owner_n if sc.owner_n else 1.0
        lines.append(
            f"| {sc.lang} | {sc.precision:.1%} | {sc.recall:.1%} | {sc.unclear_acc:.1%} | "
            f"{owner_acc:.1%} | {sc.inventions} |"
        )
        all_misses.extend(sc.misses)

    lines += ["", "## Known misses / limitations", ""]
    if all_misses:
        for m in all_misses:
            lines.append(f"- {m}")
    else:
        lines.append("- None on this fixed set.")
    lines += [
        "",
        "- Dialectal Arabic / Arabizi beyond MSA sample — not claimed.",
        "- Soft corrections without an explicit final-decision line may keep an earlier owner.",
        "- Hosted LLM ideation is optional (`IDEATION_USE_LLM=1`) and **not** scored here.",
        "- Slack DMs need real user IDs in `sample_data/members.json` (placeholders end with `_DEMO`).",
        "",
        "Reproduce:",
        "",
        "```bash",
        "PYTHONPATH=. python scripts/evaluate.py",
        "```",
        "",
    ]
    out = DOCS / "EVAL.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
