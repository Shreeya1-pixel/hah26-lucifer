"""Natural-language revision → structured operations (local NLP, no LLM).

Examples:
  "Change the website color to green"   → set_colors(["green"])            (shared context)
  "Add a features section"              → add_section("features")          (artifact override)
  "Make the presentation six slides"    → set_slide_count(6)               (artifact override)
  "Change the startup name to GreenLoop"→ set_field("name", "GreenLoop")   (shared context)
  "Use a dark theme"                    → set_theme("dark")
  "Remove the pricing section"          → remove_section("pricing")
  "Make the email more formal"          → set_tone("formal")
  "Use the product template"            → switch_template("web_product")
"""

from __future__ import annotations

import re
from typing import Any

from app.services.intel import nlp

KIND_WORDS = {
    "presentation": r"presentation|deck|slides?|ppt|powerpoint|pitch",
    "website": r"website|site|landing page|web ?page|homepage|page",
    "document": r"document|doc|report|proposal|plan|docx",
    "email": r"email|e-mail|mail|message",
    "spreadsheet": r"spreadsheet|sheet|csv|excel",
}
TEMPLATE_NAMES = {
    "startup landing": "web_startup_landing", "landing": "web_startup_landing", "product": "web_product",
    "business": "web_business", "portfolio": "web_portfolio", "event": "web_event",
    "startup pitch": "ppt_startup_pitch", "pitch": "ppt_startup_pitch", "strategy": "ppt_business_strategy",
    "academic": "ppt_academic_research", "research": "ppt_academic_research", "proposal": "ppt_project_proposal",
    "general": "ppt_general",
}
FIELD_SYNONYMS = {
    "name": r"(?:startup|project|brand|product|company|app)?\s*name|title",
    "tagline": r"tagline|slogan|subtitle",
    "audience": r"(?:target )?audience|target users|users",
    "problem": r"problem|pain point",
    "solution": r"solution|description",
    "pricing": r"pricing|price",
    "contact_email": r"contact(?: email)?|email address",
}


def target_kind(text: str) -> str | None:
    low = (text or "").lower()
    for kind, pat in KIND_WORDS.items():
        if re.search(rf"\b(?:{pat})\b", low):
            return kind
    return None


def _value_after_to(text: str) -> str | None:
    m = re.search(r"(?i)\b(?:to|as|:)\s+[\"“']?(.+?)[\"”']?\s*[.!]?$", text.strip())
    return m.group(1).strip() if m else None


def parse_revision(text: str) -> list[dict[str, Any]]:
    t = (text or "").strip()
    low = t.lower()
    ops: list[dict[str, Any]] = []

    if re.search(r"(?i)colou?r|palette|rang|لون", t):
        cols = nlp.colors_mentioned(t)
        if cols:
            ops.append({"op": "set_colors", "value": cols, "shared": True})

    m = re.search(r"(?i)\b(dark(?:er)?|light(?:er)?)\s+(?:theme|mode|background|version)", t)
    if m:
        ops.append({"op": "set_theme", "value": "dark" if m.group(1).lower().startswith("dark") else "light"})

    n = nlp.slide_count(t)
    if n and re.search(r"(?i)slides?|deck|presentation", t):
        ops.append({"op": "set_slide_count", "value": n})
    elif re.search(r"(?i)\b(?:shorter|fewer slides|cut (?:it|them) down)\b", t) and not n:
        ops.append({"op": "set_slide_count", "value": "fewer"})

    add = re.search(r"(?i)\b(?:add|include|show)\s+(?:an?\s+|the\s+)?(.+?)\s+(?:section|slide|part)\b", t)
    if add:
        for sec in nlp.sections_mentioned(add.group(1)) or [add.group(1).strip().lower()]:
            ops.append({"op": "add_section", "value": sec})
    rem = re.search(r"(?i)\b(?:remove|drop|delete|hide|take out)\s+(?:the\s+)?(.+?)\s*(?:section|slide|part)?\s*(?:from .+)?[.!]?$", t)
    if rem and not add:
        secs = nlp.sections_mentioned(rem.group(1))
        for sec in secs:
            ops.append({"op": "remove_section", "value": sec})

    m = re.search(r"(?i)\b(more |less )?(formal|friendly|friendlier|casual|warmer|professional|concise|shorter)\b", t)
    if m and re.search(r"(?i)tone|email|mail|message|formal|friendl", t):
        tone = m.group(2).lower()
        tone = {"friendlier": "friendly", "casual": "friendly", "warmer": "friendly", "professional": "formal", "shorter": "concise"}.get(tone, tone)
        ops.append({"op": "set_tone", "value": tone})

    m = re.search(r"(?i)\buse (?:the |a )?(.+?) template\b|\bswitch to (?:the |a )?(.+?) (?:template|layout)\b", t)
    if m:
        key = (m.group(1) or m.group(2) or "").lower().strip()
        tid = TEMPLATE_NAMES.get(key) or next((v for k, v in TEMPLATE_NAMES.items() if k in key), None)
        if tid:
            ops.append({"op": "switch_template", "value": tid})

    # field updates: "change/rename/set the startup name to X", "make the tagline 'X'"
    for field, pat in FIELD_SYNONYMS.items():
        fm = re.search(rf"(?i)\b(?:change|set|update|rename|make|replace|swap)\s+(?:the\s+)?(?:{pat})\b(.*)$", t)
        if not fm:
            continue
        val = _value_after_to(fm.group(1) or "")
        if val and len(val) <= 200:
            ops.append({"op": "set_field", "field": field, "value": val.rstrip("."), "shared": True})
            break
        if field in {"name", "tagline"}:
            # "Change the startup name." — we must ask, never invent a new name
            ops.append({"op": "need_value", "field": field})
            break
    if not any(o["op"] in {"set_field", "need_value"} for o in ops):
        m = re.search(r"(?i)\brename (?:it|the (?:startup|project|app|product|brand)) to\s+[\"“]?([A-Z][\w-]*(?:\s[A-Z][\w-]*)?)", t)
        if m:
            ops.append({"op": "set_field", "field": "name", "value": m.group(1), "shared": True})
    # list updates: "features are A, B and C" / "add X as a feature"
    facts = nlp.extract_project_facts(t)
    for k in ("features", "benefits", "objectives"):
        if k in facts and not any(o.get("field") == k for o in ops):
            ops.append({"op": "set_field", "field": k, "value": facts[k], "shared": True})
    return ops


def describe(ops: list[dict[str, Any]]) -> str:
    parts = []
    for o in ops:
        if o["op"] == "set_colors":
            parts.append(f"colours → {', '.join(o['value'])}")
        elif o["op"] == "set_slide_count":
            parts.append(f"slides → {o['value']}")
        elif o["op"] == "set_field":
            v = o["value"] if not isinstance(o["value"], list) else ", ".join(o["value"])
            parts.append(f"{o['field']} → {v}")
        elif o["op"] == "need_value":
            parts.append(f"{o['field']} → ?")
        else:
            parts.append(f"{o['op'].replace('_', ' ')} → {o['value']}")
    return "; ".join(parts)
