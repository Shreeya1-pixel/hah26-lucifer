"""AI_ASSIST outputs: spreadsheet starters and guided brainstorming (local idea bank)."""

from __future__ import annotations

import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import TEMPLATE_DIR

COLUMNS_RE = re.compile(r"(?i)\bcolumns?\s+(?:for|of|:)?\s*(.+?)(?:[.!?]|$)")


def spreadsheet_columns(request_text: str, fields: dict[str, Any]) -> tuple[list[str], list[list[str]], str]:
    m = COLUMNS_RE.search(request_text or "")
    if m:
        cols = [c.strip().title() for c in re.split(r"\s*(?:,|\band\b|&)\s*", m.group(1)) if c.strip()]
        return cols, [], "columns from request"
    low = (request_text or "").lower()
    tasks = fields.get("tasks") or []
    if any(w in low for w in ("task", "tracker", "owner", "status", "progress")) and tasks:
        rows = [[t.get("title", ""), t.get("owner", ""), t.get("deadline", ""), t.get("status", "")] for t in tasks]
        return ["Task", "Owner", "Deadline", "Status"], rows, "prefilled with tracked tasks"
    if any(w in low for w in ("budget", "expense", "cost")):
        return ["Item", "Category", "Estimated cost", "Actual cost", "Owner", "Notes"], [], "budget starter (amounts left blank)"
    if any(w in low for w in ("point", "leaderboard", "score")):
        return ["Participant", "Date", "Action", "Points", "Running total"], [], "points log starter"
    return ["Item", "Owner", "Status", "Notes"], [], "generic tracker starter"


def render_sheet(request_text: str, fields: dict[str, Any], out_path: Path) -> dict[str, Any]:
    cols, rows, how = spreadsheet_columns(request_text, fields)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    return {"columns": cols, "rows": len(rows), "how": how}


# ---------------------------------------------------------------------------
# Guided brainstorming — curated idea bank + frameworks (no generative AI)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def idea_bank() -> list[dict[str, Any]]:
    return json.loads((TEMPLATE_DIR / "ideas" / "idea_bank.json").read_text(encoding="utf-8"))["ideas"]


FRAMEWORKS = [
    "How might we make {topic} measurably better for the people who use it every day?",
    "What is the smallest version of {topic} we could test with 20 people this week?",
    "Who loses time or money today because {topic} doesn't exist yet?",
    "What would make people choose {topic} over doing nothing?",
]


def brainstorm_local(topic: str, k: int = 5) -> dict[str, Any]:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    bank = idea_bank()
    docs = [f"{i['title']} {i['pitch']} {' '.join(i['tags'])}" for i in bank]
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2)).fit(docs + [topic])
    sims = cosine_similarity(vec.transform([topic]), vec.transform(docs))[0]
    ranked = sorted(zip(sims, bank), key=lambda x: -x[0])
    picks = [dict(i, score=round(float(s), 3)) for s, i in ranked[:k] if s > 0]
    return {
        "topic": topic,
        "ideas": picks,
        "questions": [q.format(topic=topic) for q in FRAMEWORKS],
        "engine": "local idea bank (curated) + TF-IDF ranking",
        "matched": len(picks),
    }
