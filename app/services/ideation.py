"""Ideation assistant for Slack DMs / owner UI.

Default: local template planner grounded in source_quote + deadline.
Optional OpenAI only when OPENAI_API_KEY is set (IDEATION_USE_LLM=1).
"""

from __future__ import annotations

import os
import re
from typing import Any

from app.config import settings
from app.models import Task


def _local_plan(task: Task) -> dict[str, Any]:
    title = (task.title or "").strip()
    quote = (task.source_quote or "").strip()
    due = task.deadline.isoformat(sep=" ", timespec="minutes") if task.deadline else "TBD"
    low = title.lower()

    if re.search(r"website|landing|page|site", low):
        steps = [
            "List pages (home, about, pricing/contact)",
            "Pick stack (static vs Next/React)",
            "Wireframe hero + CTA",
            "Draft copy from meeting quote",
            "Ship preview before deadline",
        ]
        tip = "Start with one page that unblocks the rest."
    elif re.search(r"ppt|deck|pitch|slides|عرض|presentation", low):
        steps = [
            "Outline 6–8 slides from the meeting decision",
            "Assign who owns each section",
            "Draft titles + one bullet per slide",
            "Add proof (numbers / quotes)",
            "Rehearse once before the deadline",
        ]
        tip = "Lock the narrative before polishing visuals."
    elif re.search(r"outreach|vendor|contact|linkedin|gmail", low):
        steps = [
            "Finalize contact list / CSV",
            "Write one Gmail + LinkedIn + Instagram variant",
            "Approve templates",
            "Send first batch",
            "Log replies and follow-ups",
        ]
        tip = "One message quality > blasting noise."
    elif re.search(r"security|review|audit", low):
        steps = [
            "Scope: auth, secrets, deps",
            "Check high-risk paths first",
            "Write findings list",
            "Propose fixes with owners",
            "Confirm done before deadline",
        ]
        tip = "Time-box the review — ship a written note."
    else:
        steps = [
            f"Restate the outcome in one sentence (from quote)",
            "Break into 3 concrete sub-tasks",
            "Identify blockers / who else is needed",
            "Do the smallest first step today",
            f"Check in before {due}",
        ]
        tip = "Make the next physical action obvious."

    body_lines = [
        f"*Plan for:* {title}",
        f"*Due:* {due}",
        f"*From the meeting:* _{quote or 'n/a'}_",
        "",
        "*Suggested steps:*",
        *[f"{i}. {s}" for i, s in enumerate(steps, 1)],
        "",
        f"_Tip:_ {tip}",
        "",
        "_Local planner — no API required._",
    ]
    return {
        "engine": "local",
        "steps": steps,
        "tip": tip,
        "text": "\n".join(body_lines),
    }


def _llm_plan(task: Task) -> dict[str, Any] | None:
    if not settings.openai_api_key:
        return None
    if os.getenv("IDEATION_USE_LLM", "0") not in {"1", "true", "True", "yes"}:
        return None
    try:
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key)
        prompt = (
            "Break this meeting commitment into 5 concrete steps. "
            "Stay grounded in the source quote and deadline. Short bullets only.\n"
            f"Title: {task.title}\nDeadline: {task.deadline}\nQuote: {task.source_quote}\n"
        )
        resp = client.chat.completions.create(
            model=settings.openai_model,
            temperature=0.3,
            messages=[
                {"role": "system", "content": "You are a concise execution coach."},
                {"role": "user", "content": prompt},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
        return {"engine": "openai", "text": text, "steps": [], "tip": ""}
    except Exception:  # noqa: BLE001
        return None


def ideate_task(task: Task) -> dict[str, Any]:
    llm = _llm_plan(task)
    if llm:
        return llm
    return _local_plan(task)


HELP_TRIGGERS = re.compile(
    r"(?i)^(help(\s+me)?(\s+with\s+this)?|need help|stuck|how do i|ideate)\b"
)


def looks_like_help(text: str) -> bool:
    return bool(HELP_TRIGGERS.search((text or "").strip()))
