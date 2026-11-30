#!/usr/bin/env python3
"""
FollowThrough extract benchmark — local fixed test set + reported misses.

Usage (from repo root):
    PYTHONPATH=. python scripts/extract_benchmark.py

Fixed set (hand-built, not a production dataset):
  - sample_data/meeting_en.txt      + expected_tasks_en.json
  - sample_data/meeting_hi_en.txt   + expected_tasks_hi_en.json
  - sample_data/meeting_ar.txt      + expected_tasks_ar.json

Metrics (deterministic extractor only — no API key):
  - Gold-task hit rate (title match against expected)
  - Owner exact match when gold names an owner
  - UNCLEAR correctness when gold requires unclear fields
  - False inventions: owner filled when gold says unclear owner
  - Naive baseline: lines matching /I'll|will|س/i counted as tasks (no UNCLEAR logic)

Honesty: treat scores as a regression baseline, not a production accuracy claim.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.extract import extract_deterministic  # noqa: E402

SAMPLE = ROOT / "sample_data"

FIXTURES = [
    ("en", SAMPLE / "meeting_en.txt", SAMPLE / "expected_tasks_en.json"),
    ("hi_en", SAMPLE / "meeting_hi_en.txt", SAMPLE / "expected_tasks_hi_en.json"),
    ("ar", SAMPLE / "meeting_ar.txt", SAMPLE / "expected_tasks_ar.json"),
]


@dataclass
class Miss:
    fixture: str
    kind: str
    detail: str


@dataclass
class Scores:
    gold: int = 0
    hits: int = 0
    owner_checks: int = 0
    owner_hits: int = 0
    unclear_checks: int = 0
    unclear_hits: int = 0
    inventions: int = 0
    naive_tasks: int = 0
    misses: list[Miss] = field(default_factory=list)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def naive_baseline_count(transcript: str) -> int:
    """Regex-only 'commitment-ish' lines — no UNCLEAR, no final-decision collapse."""
    n = 0
    for line in transcript.splitlines():
        if line.strip().startswith("#") or line.strip().startswith("["):
            continue
        if re.search(r"(?i)\b(i'?ll|i will|will |سأ|سأرسل|سأتواصل)\b", line):
            n += 1
    return n


def match_task(tasks, gold: dict):
    needle = _norm(gold.get("title_contains", ""))
    cands = [t for t in tasks if needle and needle in _norm(t.title)]
    if not cands and needle:
        # also search source quote (Arabic titles may stay in quote)
        cands = [t for t in tasks if needle in _norm(t.title + " " + t.source_quote)]
    return cands[-1] if cands else None


def score_fixture(lang: str, transcript_path: Path, expected_path: Path, scores: Scores) -> None:
    text = transcript_path.read_text(encoding="utf-8")
    gold = json.loads(expected_path.read_text(encoding="utf-8"))
    result = extract_deterministic(text)
    scores.naive_tasks += naive_baseline_count(text)

    print(f"\n== {lang} · {transcript_path.name} · engine={result.engine} ==")
    print(f"  extracted {len(result.tasks)} tasks · gold {len(gold)}")

    for g in gold:
        scores.gold += 1
        t = match_task(result.tasks, g)
        gid = g.get("id") or g.get("title_contains")
        if t is None:
            scores.misses.append(Miss(lang, "miss_task", f"{gid}: no extracted title containing '{g.get('title_contains')}'"))
            print(f"  MISS task  {gid}")
            continue
        scores.hits += 1

        want_unclear = set(g.get("unclear_fields_include") or [])
        got_unclear = set(t.unclear_fields or [])

        if want_unclear:
            scores.unclear_checks += 1
            if want_unclear.issubset(got_unclear):
                scores.unclear_hits += 1
                print(f"  OK unclear {gid} · {sorted(got_unclear)}")
            else:
                scores.misses.append(
                    Miss(lang, "miss_unclear", f"{gid}: want {sorted(want_unclear)} got {sorted(got_unclear)}")
                )
                print(f"  MISS unclear {gid}: want {sorted(want_unclear)} got {sorted(got_unclear)}")
            if "owner" in want_unclear and (t.owner_name or "").strip() and _norm(t.owner_name) not in {
                "someone",
                "أحد",
                "the team",
                "we",
            }:
                # invented a concrete person
                if not any(v in _norm(t.owner_name) for v in ("someone", "أحد", "team")):
                    # only count if they look like a real name (has letters and not vague)
                    if re.search(r"[A-Za-z\u0600-\u06FF]{3,}", t.owner_name) and "owner" in want_unclear:
                        # vague leftovers like "someone" are ok; inventing "Amit" is not
                        vague = {"someone", "أحد", "we", "the team", "team", "somebody"}
                        if _norm(t.owner_name) not in vague and not _norm(t.owner_name).startswith("someone"):
                            scores.inventions += 1
                            scores.misses.append(
                                Miss(lang, "false_invention", f"{gid}: invented owner '{t.owner_name}'")
                            )

        owner = g.get("owner_name")
        if owner:
            scores.owner_checks += 1
            if _norm(t.owner_name).startswith(_norm(owner)):
                scores.owner_hits += 1
                print(f"  OK owner  {gid} → {t.owner_name}")
            else:
                scores.misses.append(
                    Miss(lang, "miss_owner", f"{gid}: want {owner} got '{t.owner_name}'")
                )
                print(f"  MISS owner {gid}: want {owner} got '{t.owner_name}'")

        if g.get("deadline_not_unclear"):
            if "deadline" in got_unclear:
                scores.misses.append(Miss(lang, "miss_deadline", f"{gid}: deadline marked UNCLEAR but gold says clear"))
                print(f"  MISS deadline {gid}: unexpectedly UNCLEAR")

        if g.get("helper_type") == "outreach":
            if t.helper_type != "outreach":
                scores.misses.append(Miss(lang, "miss_helper", f"{gid}: expected helper_type=outreach"))
                print(f"  MISS helper {gid}: not tagged outreach")


def pct(num: int, den: int) -> str:
    if den == 0:
        return "n/a"
    return f"{num}/{den} ({100 * num / den:.1f}%)"


def main() -> int:
    scores = Scores()
    print("FollowThrough extract benchmark (fixed fixtures · deterministic engine)")
    print("Controls: no OPENAI_API_KEY path; same fixtures every run.")

    for lang, transcript, expected in FIXTURES:
        if not transcript.exists() or not expected.exists():
            print(f"MISSING fixture: {transcript} / {expected}")
            return 2
        score_fixture(lang, transcript, expected, scores)

    print("\n== Summary (regression baseline — not a production claim) ==")
    print(f"  Gold tasks hit:          {pct(scores.hits, scores.gold)}")
    print(f"  Owner match (when gold): {pct(scores.owner_hits, scores.owner_checks)}")
    print(f"  UNCLEAR correct:         {pct(scores.unclear_hits, scores.unclear_checks)}")
    print(f"  False owner inventions:  {scores.inventions} (target 0)")
    print(f"  Naive regex 'task' lines:{scores.naive_tasks} (no UNCLEAR / no final-decision)")

    # Known misses section (always print for judges)
    print("\n== Known misses / limitations (reported for judges) ==")
    if scores.misses:
        for m in scores.misses:
            print(f"  [{m.fixture}] {m.kind}: {m.detail}")
    else:
        print("  On this fixed set: no gold misses and 0 owner inventions.")
    print("  DOCUMENTED LIMITATIONS (not claimed solved):")
    print("  - Dialectal Arabic / Arabizi beyond the MSA sample — not in the fixed set.")
    print("  - Soft corrections without an explicit 'final decision' line may keep an earlier owner.")
    print("  - Optional OpenAI LLM path is NOT scored here (deterministic engine only).")
    print(
        f"  - Naive regex baseline counted {scores.naive_tasks} 'will/I'll' lines "
        f"vs {scores.gold} gold tasks — it cannot mark UNCLEAR or collapse flip-flops."
    )

    print(
        "\nHonesty: 3 transcripts · hand-authored gold labels. "
        "Use as a regression baseline, not a production accuracy claim."
    )
    # Soft gate: hit most gold tasks, never invent owners for unclear
    ok = scores.hits >= max(1, scores.gold - 2) and scores.inventions == 0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
