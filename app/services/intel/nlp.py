"""Local NLP pipeline: regex + dateparser + spaCy (optional) + TF-IDF + roster.

Extracts from a single message (with conversation context):
  intent (via the ML classifier), owner (Slack mention / vocative / "X will" /
  "assign to X" / first person), deadline, deliverables (multi-deliverable
  splitting), slide count, website type, sections, colours, commitment status
  (confirmed | hypothetical | question) and project facts (name, audience,
  problem, solution, features, …).

Nothing here calls a hosted LLM. Missing information is reported as missing
(``unclear``) — never invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

from app.services.intel import intent as intent_mod
from app.services.members import members

# --------------------------------------------------------------------------
# Roster / identity resolution
# --------------------------------------------------------------------------

MENTION_RE = re.compile(r"<@([A-Z0-9_]+)(?:\|([^>]+))?>")
BOT_NAMES = {"followthrough", "follow through", "ft"}


def roster() -> list[dict[str, str]]:
    return members()


def member_by_slack_id(uid: str) -> dict[str, str] | None:
    for m in roster():
        if m.get("slack_user_id") == uid:
            return m
    return None


def member_by_name(name: str) -> dict[str, str] | None:
    key = (name or "").strip().lower()
    if not key:
        return None
    for m in roster():
        full = m.get("name", "").lower()
        if full == key or full.split()[0] == key.split()[0]:
            return m
    return None


def resolve_mentions(text: str, bot_user_id: str = "") -> tuple[str, list[dict[str, str]]]:
    """Replace ``<@U123>`` with display names; return (clean_text, mentions)."""
    found: list[dict[str, str]] = []

    def _sub(m: re.Match) -> str:
        uid, label = m.group(1), m.group(2) or ""
        if bot_user_id and uid == bot_user_id:
            found.append({"slack_id": uid, "name": "FollowThrough", "bot": "1"})
            return "@FollowThrough"
        mem = member_by_slack_id(uid)
        name = (mem or {}).get("name") or label or uid
        found.append({"slack_id": uid, "name": name, "email": (mem or {}).get("email", ""), "bot": ""})
        return name

    clean = MENTION_RE.sub(_sub, text or "")
    return clean, found


def strip_bot_mention(text: str) -> tuple[str, bool]:
    t = re.sub(r"^\s*@?\s*follow\s*through\b[,:]?\s*", "", text, flags=re.I)
    return t.strip(), t != text


# --------------------------------------------------------------------------
# Language + spaCy
# --------------------------------------------------------------------------

HINGLISH_MARKERS = re.compile(
    r"(?i)\b(kar do|karo|bana do|banao|banana|chahiye|kal|parso|tak|aur|ke liye|hai|hain|"
    r"accha|theek|chalo|yeh|woh|mein|ka|ki|ko|do na|jaldi|agle hafte|aaj)\b"
)


def detect_language(text: str) -> str:
    if re.search(r"[؀-ۿ]", text or ""):
        return "ar"
    if re.search(r"[ऀ-ॿ]", text or ""):
        return "hi"
    if len(HINGLISH_MARKERS.findall(text or "")) >= 2:
        return "hi_en"
    return "en"


@lru_cache(maxsize=1)
def _spacy():
    try:
        import spacy

        try:
            return spacy.load("en_core_web_sm", disable=["lemmatizer"])
        except OSError:
            return spacy.blank("en")
    except Exception:  # noqa: BLE001
        return None


def spacy_status() -> str:
    nlp = _spacy()
    if nlp is None:
        return "unavailable"
    return "en_core_web_sm" if "ner" in nlp.pipe_names else "blank-en (no NER model)"


def person_entities(text: str) -> list[str]:
    nlp = _spacy()
    if nlp is None or "ner" not in nlp.pipe_names:
        return []
    return [e.text for e in nlp(text).ents if e.label_ == "PERSON"]


def noun_chunks(text: str) -> list[str]:
    nlp = _spacy()
    if nlp is None or "parser" not in nlp.pipe_names:
        return []
    return [c.text for c in nlp(text).noun_chunks]


# --------------------------------------------------------------------------
# Deadlines
# --------------------------------------------------------------------------

VAGUE_DEADLINE = re.compile(r"(?i)\b(soon|asap|later|whenever|eventually|sometime|jaldi)\b|قريبا|عاجلا")
HINGLISH_DATES = [
    (re.compile(r"(?i)\bparso\b"), "in 2 days"),
    (re.compile(r"(?i)\bkal\b"), "tomorrow"),
    (re.compile(r"(?i)\baaj\b"), "today"),
    (re.compile(r"(?i)\bagle hafte\b"), "next week"),
]
DEADLINE_SPAN = re.compile(
    r"(?i)(?:\b(?:by|before|until|till|due(?: on| by)?|deadline(?: is)?:?|no later than)\s+"
    r"(?P<a>(?:the\s+)?(?:end of (?:the )?(?:day|week|month)|eod|eow|tomorrow(?: (?:morning|evening|night))?|tonight|today|"
    r"next (?:week|month|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:this |next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?|"
    r"in \d+ (?:days?|weeks?|hours?))(?:\s+at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)?)"
    r"|\b(?P<b>tomorrow|tonight|today|next week|end of (?:the )?(?:day|week)|eod|in \d+ (?:days?|weeks?))\b"
    r"|\b(?P<c>kal|parso|aaj|agle hafte)(?:\s+tak)?\b"
    r"|(?P<d>(?:بحلول|قبل)\s+\S+(?:\s+\S+)?|غدا|غداً|اليوم|الأسبوع القادم))"
)


def find_deadline_text(text: str) -> str | None:
    m = DEADLINE_SPAN.search(text or "")
    if not m:
        if VAGUE_DEADLINE.search(text or ""):
            return VAGUE_DEADLINE.search(text).group(0)
        return None
    return (m.group("a") or m.group("b") or m.group("c") or m.group("d") or "").strip()


def parse_deadline_text(span: str | None, *, now: datetime | None = None) -> datetime | None:
    """Parse a deadline phrase. Vague phrases → None (caller marks UNCLEAR)."""
    if not span or VAGUE_DEADLINE.fullmatch(span.strip()):
        return None
    now = now or datetime.utcnow()
    s = span.strip()
    for pat, repl in HINGLISH_DATES:
        s = pat.sub(repl, s)
    s = re.sub(r"(?i)\s+tak$", "", s)
    s = re.sub(r"^(بحلول|قبل)\s+", "", s)
    low = s.lower()
    eod = now.replace(hour=17, minute=0, second=0, microsecond=0)
    if low in {"eod", "end of day", "end of the day", "today", "tonight"} or low in {"اليوم"}:
        return eod if low != "tonight" else now.replace(hour=21, minute=0, second=0, microsecond=0)
    if low in {"eow", "end of week", "end of the week"}:
        return (eod + timedelta(days=(4 - now.weekday()) % 7))
    if low in {"غدا", "غداً"}:
        return eod + timedelta(days=1)
    if low in {"الأسبوع القادم"}:
        return eod + timedelta(days=7)
    if low.startswith("next week"):
        return eod + timedelta(days=7)
    try:
        import dateparser

        parsed = dateparser.parse(
            s,
            languages=["en", "ar"],
            settings={
                "PREFER_DATES_FROM": "future",
                "RELATIVE_BASE": now,
                "RETURN_AS_TIMEZONE_AWARE": False,
            },
        )
    except Exception:  # noqa: BLE001
        parsed = None
    if parsed is None:
        from app.services.extract import parse_deadline

        return parse_deadline(s, now=now)
    if not re.search(r"\d{1,2}(:\d{2})?\s*(am|pm)|\d{1,2}:\d{2}|morning|evening|night", low):
        parsed = parsed.replace(hour=17, minute=0, second=0, microsecond=0)
    return parsed


# --------------------------------------------------------------------------
# Commitment status (confirmed vs hypothetical vs question)
# --------------------------------------------------------------------------

HYPOTHETICAL = re.compile(
    r"(?i)\b(maybe|perhaps|what if|might|could we|we could|should we|how about|would it|possibly|"
    r"not sure|i wonder|any chance|in the future|someday|shayad|kya hum)\b|ربما|يمكن أن"
)
CONFIRMED = re.compile(
    r"(?i)\b(let'?s (?:go with|choose|pick|call|use|do|name|build|make)|we (?:decided|agreed|chose|will)|"
    r"final(?:ly|ised|ized)?|agreed|confirmed|done deal|go with|please|will|i'?ll|must|"
    r"kar do|bana do|karo|banao|final hai)\b|تم|سن|قررنا"
)


def commitment_status(text: str) -> str:
    t = (text or "").strip()
    if HYPOTHETICAL.search(t):
        return "hypothetical"
    if t.endswith("?") and not re.search(r"(?i)^(can|could|would|will) you\b", t):
        return "question"
    return "confirmed"


# --------------------------------------------------------------------------
# Owner detection
# --------------------------------------------------------------------------

NON_NAMES = {
    "ok", "okay", "yes", "no", "hey", "hi", "hello", "thanks", "sure", "great", "team", "also",
    "so", "and", "then", "please", "now", "guys", "everyone", "folks", "followthrough", "students",
    "users", "we", "i", "you", "it", "this", "that", "let", "lets", "maybe", "haan", "chalo", "theek",
}


def _known_person(name: str, mentions: list[dict[str, str]]) -> dict[str, str] | None:
    for m in mentions:
        if m.get("name", "").lower() == name.lower() and not m.get("bot"):
            return {"name": m["name"], "slack_id": m.get("slack_id", ""), "email": m.get("email", "")}
    mem = member_by_name(name)
    if mem:
        uid = mem.get("slack_user_id", "")
        return {"name": mem["name"], "slack_id": uid, "email": mem.get("email", "")}
    return None


def detect_owner(text: str, *, speaker: str = "", mentions: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Return {name, slack_id, email, method, resolved}. Empty name = no owner found."""
    mentions = mentions or []
    t = text.strip()
    person_mentions = [m for m in mentions if not m.get("bot")]

    patterns = [
        ("assign", r"(?i)\bassign(?:ed)?(?: this| it)? to\s+@?([A-Z][a-zA-Z]+)"),
        ("vocative", r"^@?([A-Z][a-zA-Z]+)\s*[,:\-–]\s*(?:can you |could you |please |pls )?\w"),
        ("will", r"\b([A-Z][a-zA-Z]+)\s+(?:will|should|can|is going to|to)\s+(?:own|make|build|create|draft|write|prepare|design|do|handle|visit|send|email|put|set|take|meet|call|go|get|run|pick)\b"),
        ("owns", r"\b([A-Z][a-zA-Z]+)\s+(?:owns|takes|handles|is on)\b"),
        ("for", r"(?i)\bfor\s+@?([A-Z][a-zA-Z]+)\s*[:\-–]"),
        ("hinglish", r"^([A-Z][a-zA-Z]+)\s+(?:tum|aap|tu)\b"),
    ]
    for method, pat in patterns:
        m = re.search(pat, t)
        if not m:
            continue
        cand = m.group(1)
        if cand.lower() in NON_NAMES:
            continue
        known = _known_person(cand, person_mentions)
        if known:
            return {**known, "method": method, "resolved": True}
        if cand in person_entities(t) or method in {"assign", "vocative"}:
            return {"name": cand, "slack_id": "", "email": "", "method": method, "resolved": False}

    if person_mentions:
        m0 = person_mentions[0]
        return {
            "name": m0["name"],
            "slack_id": m0.get("slack_id", ""),
            "email": m0.get("email", ""),
            "method": "slack_mention",
            "resolved": bool(member_by_slack_id(m0.get("slack_id", "")) or m0.get("email")),
        }

    if speaker and re.search(r"(?i)\b(i'?ll|i will|let me|i can take|i'm on it|main karunga|main karungi)\b|سأ", t):
        known = _known_person(speaker, [])
        if known:
            return {**known, "method": "first_person", "resolved": True}
        return {"name": speaker, "slack_id": "", "email": "", "method": "first_person", "resolved": False}

    return {"name": "", "slack_id": "", "email": "", "method": "", "resolved": False}


# --------------------------------------------------------------------------
# Deliverable splitting + per-segment ML classification
# --------------------------------------------------------------------------

SPLIT_RE = re.compile(r"\s*(?:,\s*(?:and\s+)?|\s+and\s+|\s*&\s*|\s+aur\s+|\s+plus\s+|\s+as well as\s+|\s+also\s+|\s+و)\s*", re.I)
LEAD_VERB = re.compile(
    r"(?i)^(?:please\s+|can you\s+|could you\s+)?(make|build|create|prepare|draft|write|design|put together|"
    r"do|set up|generate|produce|send|bana|banao|bana do)\b"
)


def _clean_assignment_clause(text: str, owner_name: str) -> str:
    t = text
    if owner_name:
        t = re.sub(rf"^@?{re.escape(owner_name)}\s*[,:\-–]?\s*", "", t)
        t = re.sub(rf"\b{re.escape(owner_name)}\s+(will|should|can|to|is going to)\s+", "", t)
    t = re.sub(r"(?i)\b(please|pls|can you|could you)\b\s*", "", t)
    span = find_deadline_text(t)
    if span:
        t = re.sub(rf"(?i)\s*(?:by|before|until|till|due|deadline)?\s*{re.escape(span)}(\s+tak)?", "", t)
    t = re.sub(r"(?i)\s+for (?:this|that|it|the project|the startup)\b", "", t)
    return t.strip(" .!,")


def split_deliverables(clause: str) -> list[dict[str, Any]]:
    """Split “make a website and a pitch deck” → two classified segments.

    A split is accepted only if ≥2 parts are confidently classified into
    *different* actionable labels; otherwise the clause is kept whole.
    """
    whole = intent_mod.predict(clause)
    parts = [p.strip(" .") for p in SPLIT_RE.split(clause) if p and p.strip(" .")]
    if len(parts) >= 2:
        verb_m = LEAD_VERB.match(parts[0])
        verb = verb_m.group(1) if verb_m else ""
        segs = []
        for p in parts:
            text = p if (LEAD_VERB.match(p) or not verb) else f"{verb} {p}"
            segs.append((p, text, intent_mod.predict(text)))
        actionable = [
            s for s in segs
            if s[2].label in intent_mod.DELIVERABLE_LABELS | {"HUMAN_TASK"} and not s[2].uncertain
        ]
        if len(actionable) >= 2 and len({s[2].label for s in actionable}) >= 2:
            return [
                {"text": t, "label": pr.label, "confidence": round(pr.confidence, 4), "top": pr.to_dict()["top"]}
                for _, t, pr in actionable
            ]
    return [{"text": clause, "label": whole.label, "confidence": round(whole.confidence, 4), "top": whole.to_dict()["top"]}]


# --------------------------------------------------------------------------
# Deliverable parameters
# --------------------------------------------------------------------------

NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "do": 2, "teen": 3, "char": 4, "paanch": 5, "chhe": 6,
}
COLOR_HEX = {
    "green": "#2E7D32", "dark green": "#1B5E20", "light green": "#66BB6A", "emerald": "#059669",
    "white": "#FFFFFF", "black": "#111111", "blue": "#1D4ED8", "navy": "#1E3A8A", "light blue": "#60A5FA",
    "red": "#C62828", "orange": "#EA580C", "yellow": "#EAB308", "purple": "#7C3AED", "pink": "#DB2777",
    "teal": "#0F766E", "grey": "#6B7280", "gray": "#6B7280", "gold": "#B8860B", "brown": "#7C4A2D",
    "beige": "#E8DCC4", "cream": "#FFF8E7", "maroon": "#7F1D1D", "cyan": "#0891B2", "indigo": "#4338CA",
    "hara": "#2E7D32", "safed": "#FFFFFF", "neela": "#1D4ED8", "laal": "#C62828",
    "أخضر": "#2E7D32", "الأخضر": "#2E7D32", "أبيض": "#FFFFFF", "الأبيض": "#FFFFFF", "أزرق": "#1D4ED8", "الأزرق": "#1D4ED8",
}
_COLOR_ALIASES = {"hara": "green", "safed": "white", "neela": "blue", "laal": "red", "أخضر": "green", "الأخضر": "green",
                  "أبيض": "white", "الأبيض": "white", "أزرق": "blue", "الأزرق": "blue", "gray": "grey"}
COLOR_RE = re.compile(
    r"(?i)\b(dark green|light green|light blue|" + "|".join(sorted((k for k in COLOR_HEX if " " not in k and k.isascii()), key=len, reverse=True)) + r")\b"
    r"|(" + "|".join(k for k in COLOR_HEX if not k.isascii()) + r")"
)
WEBSITE_TYPES = {
    "landing": "startup_landing",
    "startup": "startup_landing",
    "waitlist": "startup_landing",
    "product": "product_site",
    "app": "product_site",
    "business": "business_site",
    "company": "business_site",
    "cafe": "business_site",
    "shop": "business_site",
    "portfolio": "portfolio_site",
    "event": "event_site",
    "conference": "event_site",
    "hackathon": "event_site",
    "workshop": "event_site",
}
SECTION_WORDS = {
    "hero": "hero", "about": "about", "features": "features", "feature": "features", "benefits": "benefits",
    "pricing": "pricing", "prices": "pricing", "contact": "contact", "faq": "faq", "audience": "audience",
    "how it works": "how_it_works", "team": "team", "schedule": "schedule", "agenda": "schedule",
    "projects": "projects", "gallery": "projects", "timeline": "timeline", "problem": "problem",
    "solution": "solution", "objectives": "objectives", "conclusion": "conclusion", "risks": "risks",
    "budget": "budget", "implementation": "implementation", "call to action": "cta", "cta": "cta",
}


def slide_count(text: str) -> int | None:
    m = re.search(r"(?i)\b(\d{1,2}|" + "|".join(NUM_WORDS) + r")[\s-]*(?:slides?|page deck|slide deck)\b", text or "")
    if not m:
        return None
    raw = m.group(1).lower()
    n = int(raw) if raw.isdigit() else NUM_WORDS.get(raw)
    return n if n and 1 <= n <= 30 else None


def website_type(text: str) -> str | None:
    low = (text or "").lower()
    for word, tid in WEBSITE_TYPES.items():
        if re.search(rf"\b{word}\b", low) and re.search(r"(?i)site|page|web", low):
            return tid
    return None


def sections_mentioned(text: str) -> list[str]:
    low = (text or "").lower()
    out = []
    for word, key in SECTION_WORDS.items():
        if re.search(rf"\b{re.escape(word)}\b", low) and key not in out:
            out.append(key)
    return out


def colors_mentioned(text: str) -> list[str]:
    out = []
    for m in COLOR_RE.finditer(text or ""):
        c = (m.group(1) or m.group(2) or "").lower()
        c = _COLOR_ALIASES.get(c, c)
        if c and c not in out:
            out.append(c)
    return out


# --------------------------------------------------------------------------
# Project facts (shared context) — only confirmed statements are applied
# --------------------------------------------------------------------------

def _clean_value(v: str) -> str:
    v = re.sub(r"\s+", " ", v or "").strip(" .!\"'“”")
    return v[:1].upper() + v[1:] if v else v


def _split_list(v: str) -> list[str]:
    parts = re.split(r"\s*(?:,|;|\band\b|\baur\b|&|\+)\s*", v)
    return [_clean_value(p) for p in parts if p and len(p.strip()) > 1]


FACT_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("name", re.compile(r"(?i)\b(?:let'?s )?(?:call|name) (?:it|the (?:startup|project|app|product|brand))\s+[\"“]?([A-Z][\w-]*(?:\s[A-Z][\w-]*)?)")),
    ("name", re.compile(r"(?i)\b(?:startup|project|brand|product|company|app) name(?: is|:| will be)\s+[\"“]?([A-Z][\w-]*(?:\s[A-Z][\w-]*)?)")),
    ("name", re.compile(r"\b(?:called|named)\s+[\"“]?([A-Z][\w-]*(?:\s[A-Z][\w-]*)?)")),
    ("name", re.compile(r"(?i)\brename (?:it|the (?:startup|project|app|product|brand)) to\s+[\"“]?([A-Z][\w-]*(?:\s[A-Z][\w-]*)?)")),
    ("audience", re.compile(r"(?i)\b(?:(?:our |the )?target (?:audience|users?|market|customers?)|(?:our |the )?audience|(?:our )?users)\s*(?:is|are|will be|will mainly be|:|-)\s*(.+)")),
    ("audience", re.compile(r"(?i)\b(?:aimed at|targeting|built for|designed for)\s+(.+)")),
    ("problem", re.compile(r"(?i)\b(?:the |our )?(?:main |core |key |big )?(?:problem|pain point|challenge|issue)(?: we(?:'re| are) solving)?\s*(?:is|:|-)\s*(.+)")),
    ("solution", re.compile(r"(?i)\b(?:the |our )?(?:solution|idea|concept|product)\s*(?:is|will be|:|-)\s*(?:an? |the )?(.+)")),
    ("solution", re.compile(r"(?i)\blet'?s (?:choose|go with|pick|build|do)\s+(?:an? |the )?(.+)")),
    ("features", re.compile(r"(?i)\b(?:key )?features?\s*(?:are|include|will be|:|-)\s*(.+)")),
    ("benefits", re.compile(r"(?i)\bbenefits?\s*(?:are|include|will be|:|-)\s*(.+)")),
    ("objectives", re.compile(r"(?i)\b(?:our |the )?(?:goal|objective|aim)s?\s*(?:is|are|:|-)\s*(?:to )?(.+)")),
    ("tagline", re.compile(r"(?i)\b(?:tagline|slogan)\s*(?:is|will be|:|-)\s*[\"“]?(.+?)[\"”]?$")),
    ("pricing", re.compile(r"(?i)\b(?:price|pricing|cost to users|subscription)\s*(?:is|will be|:|-)\s*(.+)")),
    ("location", re.compile(r"(?i)\b(?:venue|location)\s*(?:is|will be|:|-)\s*(.+)")),
    ("event_date", re.compile(r"(?i)\bevent (?:date|day) (?:is|will be|:)\s*(.+)")),
]
ACTOR_FEATURES = re.compile(
    r"(?i)^(?:the )?(?:students|users|customers|members|people|players|visitors|attendees)\s+(?:should|can|will|could|must|get to)\s+(.+)"
)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL_RE = re.compile(r"https?://[^\s>]+")
METRIC_RE = re.compile(r"(?i)([^.]*?\b(\d+(?:\.\d+)?)\s*(%|percent|students|users|bins|kg|tonnes|dirhams|aed|usd|\$)[^.]*)")
MILESTONE_RE = re.compile(
    r"(?i)\b(pilot|beta|launch|mvp|phase \d|rollout|demo day|go live)\b[^.]*?\b(?:in|by|on|during)\s+([^.,;]+)"
)


def extract_project_facts(text: str, *, colors: list[str] | None = None) -> dict[str, Any]:
    """Pull project-level facts from one message. Returns {field: value}."""
    facts: dict[str, Any] = {}
    t = (text or "").strip()
    first_sentence_split = re.split(r"(?<=[.!?])\s+", t)
    for sent in first_sentence_split:
        s = sent.strip()
        for field_name, pat in FACT_PATTERNS:
            if field_name in facts:
                continue
            m = pat.search(s)
            if not m:
                continue
            val = m.group(1).strip()
            if field_name in {"features", "benefits", "objectives"}:
                items = _split_list(val)
                if items:
                    facts[field_name] = items
            elif field_name == "name":
                if val.lower() not in NON_NAMES:
                    facts["name"] = _clean_value(val)
            elif field_name == "audience":
                # avoid catching "users should …" (feature statements)
                if not re.match(r"(?i)(should|can|will|could)\b", val):
                    facts["audience"] = _clean_value(re.split(r"(?i)\b(?:who|that|because)\b", val)[0])
            elif field_name == "solution":
                # “let's choose the green palette” is about colours, not the solution
                if not COLOR_RE.search(val) or len(val.split()) > 4:
                    facts["solution"] = _clean_value(val)
            else:
                facts[field_name] = _clean_value(val)
        fm = ACTOR_FEATURES.search(s)
        if fm and "features" not in facts:
            facts["features"] = _split_list(fm.group(1))
            facts.setdefault("audience_hint", _clean_value(s.split()[0] if not s.lower().startswith("the ") else s.split()[1]))
    cols = colors if colors is not None else colors_mentioned(t)
    if cols and re.search(r"(?i)colou?rs?|palette|theme|brand|rang|لون|ألوان", t):
        facts["brand_colors"] = cols
    emails = EMAIL_RE.findall(t)
    if emails and re.search(r"(?i)contact|reach|email us|mail us|write to", t):
        facts["contact_email"] = emails[0]
    urls = URL_RE.findall(t)
    if urls and re.search(r"(?i)site|website|link|url", t):
        facts["website_url"] = urls[0]
    metrics = [m.group(1).strip() for m in METRIC_RE.finditer(t) if len(m.group(1).strip()) > 6]
    if metrics:
        facts["metrics"] = [_clean_value(x) for x in metrics]
    miles = [{"milestone": _clean_value(m.group(1)), "when": m.group(2).strip()} for m in MILESTONE_RE.finditer(t)]
    if miles:
        facts["timeline"] = miles
    return facts


# --------------------------------------------------------------------------
# Keywords (TF-IDF against the intent corpus as background)
# --------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _background() -> list[str]:
    texts, _, _ = intent_mod.load_dataset(intent_mod.TRAIN_PATH)
    return texts


def keywords(texts: list[str], k: int = 8) -> list[str]:
    docs = [t for t in texts if t and t.strip()]
    if not docs:
        return []
    from sklearn.feature_extraction.text import TfidfVectorizer

    joined = " ".join(docs)
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=4000, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]{2,}\b")
    try:
        mat = vec.fit_transform(_background() + [joined])
    except ValueError:
        return []
    row = mat[-1].toarray()[0]
    terms = vec.get_feature_names_out()
    ranked = sorted(((row[i], terms[i]) for i in row.nonzero()[0]), reverse=True)
    out: list[str] = []
    for _, term in ranked:
        if any(term in o or o in term for o in out):
            continue
        out.append(term)
        if len(out) >= k:
            break
    return out


def topic_of(text: str) -> str:
    """Topic phrase for brainstorming: “ideas for a sustainable campus startup” → that phrase."""
    m = re.search(r"(?i)\b(?:ideas?|concepts?|options|names|ways)\s+(?:for|about|around|on|to)\s+(.+?)[.?!]?$", text or "")
    if m:
        return re.sub(r"(?i)^(an?|the)\s+", "", m.group(1)).strip()
    m = re.search(r"(?i)\b(?:brainstorm|ideate|think about)\s+(?:on\s+)?(.+?)[.?!]?$", text or "")
    if m:
        return m.group(1).strip()
    chunks = noun_chunks(text or "")
    return chunks[-1] if chunks else (text or "").strip()[:80]


# --------------------------------------------------------------------------
# Top-level message analysis
# --------------------------------------------------------------------------

@dataclass
class MessageAnalysis:
    text: str
    clean_text: str
    language: str
    addressed_to_bot: bool
    intent: dict[str, Any]
    commitment: str
    owner: dict[str, Any]
    deadline_text: str | None
    deadline: datetime | None
    deadline_vague: bool
    deliverables: list[dict[str, Any]] = field(default_factory=list)
    slide_count: int | None = None
    website_type: str | None = None
    sections: list[str] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    mentions: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean_text": self.clean_text,
            "language": self.language,
            "addressed_to_bot": self.addressed_to_bot,
            "intent": self.intent,
            "commitment": self.commitment,
            "owner": self.owner,
            "deadline_text": self.deadline_text,
            "deadline": self.deadline.isoformat() if self.deadline else None,
            "deadline_vague": self.deadline_vague,
            "deliverables": self.deliverables,
            "slide_count": self.slide_count,
            "website_type": self.website_type,
            "sections": self.sections,
            "colors": self.colors,
            "facts": self.facts,
            "mentions": self.mentions,
        }


def analyze_message(
    text: str,
    *,
    speaker: str = "",
    bot_user_id: str = "",
    now: datetime | None = None,
) -> MessageAnalysis:
    clean, mentions = resolve_mentions(text, bot_user_id)
    clean, addressed = strip_bot_mention(clean)
    addressed = addressed or any(m.get("bot") for m in mentions)
    lang = detect_language(clean)
    pred = intent_mod.predict(clean)
    status = commitment_status(clean)
    owner = detect_owner(clean, speaker=speaker, mentions=mentions)
    dl_text = find_deadline_text(clean)
    dl = parse_deadline_text(dl_text, now=now) if dl_text else None
    vague = bool(dl_text and dl is None)

    deliverables: list[dict[str, Any]] = []
    actionable = pred.label in intent_mod.DELIVERABLE_LABELS | {"HUMAN_TASK"}
    has_owner = bool(owner.get("name"))
    if actionable or has_owner:
        clause = _clean_assignment_clause(clean, owner.get("name", ""))
        if clause:
            deliverables = [
                d for d in split_deliverables(clause)
                if d["label"] in intent_mod.DELIVERABLE_LABELS | {"HUMAN_TASK", "SUMMARIZE"}
            ]

    colors = colors_mentioned(clean)
    return MessageAnalysis(
        text=text,
        clean_text=clean,
        language=lang,
        addressed_to_bot=addressed,
        intent=pred.to_dict(),
        commitment=status,
        owner=owner,
        deadline_text=dl_text,
        deadline=dl,
        deadline_vague=vague,
        deliverables=deliverables,
        slide_count=slide_count(clean),
        website_type=website_type(clean),
        sections=sections_mentioned(clean),
        colors=colors,
        facts=extract_project_facts(clean, colors=colors),
        mentions=mentions,
    )
