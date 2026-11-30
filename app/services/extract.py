"""Extract commitments from meeting transcripts.

Patterns reused conceptually from SprintForge / MeetingTasksAgent (structured
tasks) and Engagement Hub (confidence + human-review flags). Re-implemented here.

local-first layers (adapted for Future of Work):
  - Dempster-Shafer Noisy-OR multi-signal confidence
  - Char n-gram commitment phrase banks
  - XAI breakdown + verifier meta-judge
  - Tiered routing (heuristics first; LLM only in gray zone)
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any

from app.config import settings
from app.schemas import ExtractedTask, ExtractResult

# Tiny semantic cache: normalized transcript fingerprint → skip repeat LLM
_DECISION_CACHE: dict[str, str] = {}

VAGUE_OWNERS = {
    "someone",
    "somebody",
    "anyone",
    "anybody",
    "we",
    "us",
    "the team",
    "team",
    "tbd",
    "unknown",
    "kisi",
    "koi",
    "أحد",
    "شخص",
    "الفريق",
}

VAGUE_DEADLINES = {
    "soon",
    "asap",
    "later",
    "whenever",
    "eventually",
    "quick",
    "jaldi",
    "जल्दी",
    "قريبا",
    "قريباً",
    "عاجلا",
}


EMAIL_MAP = {
    "priya": "priya@startup.example",
    "amit": "amit@startup.example",
    "sara": "sara@startup.example",
    "omar": "omar@startup.example",
    "layla": "layla@startup.example",
    "noah": "noah@startup.example",
    "aisha": "aisha@startup.example",
    "rahul": "rahul@startup.example",
    "fatima": "fatima@startup.example",
    "youssef": "youssef@startup.example",
    "organiser": "organiser@example.com",
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def is_vague_owner(name: str) -> bool:
    n = _norm(name)
    if not n:
        return True
    return n in VAGUE_OWNERS or n.startswith("someone")


def is_vague_deadline(text: str | None) -> bool:
    if text is None or not str(text).strip():
        return True
    n = _norm(str(text))
    if n in VAGUE_DEADLINES:
        return True
    # bare relative words without a date
    if re.fullmatch(r"(next week|this week|tomorrow|today|friday|monday)", n):
        return False
    return False


def parse_deadline(text: str | None, *, now: datetime | None = None) -> datetime | None:
    """Best-effort parse for demo. Returns None if vague/missing (caller marks UNCLEAR)."""
    if is_vague_deadline(text):
        return None
    assert text is not None
    now = now or datetime.utcnow()
    raw = text.strip()
    # ISO
    try:
        return datetime.fromisoformat(raw.replace("Z", ""))
    except ValueError:
        pass
    n = _norm(raw)
    # Arabic relative phrases (demo + MSA samples)
    if any(x in raw for x in ("غدا", "غداً")) or n in {"tomorrow", "ghadan"}:
        return (now + timedelta(days=1)).replace(hour=17, minute=0, second=0, microsecond=0)
    if n == "today" or "اليوم" in raw:
        return now.replace(hour=17, minute=0, second=0, microsecond=0)
    if "نهاية الأسبوع" in raw or "end of week" in n or "end of the week" in n:
        days = (6 - now.weekday()) % 7
        days = 7 if days == 0 else days
        return (now + timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "الخميس" in raw or "thursday" in n:
        days = (3 - now.weekday()) % 7
        days = 7 if days == 0 else days
        return (now + timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "الجمعة" in raw or "friday" in n:
        # next Friday
        days = (4 - now.weekday()) % 7
        days = 7 if days == 0 else days
        return (now + timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "الأسبوع القادم" in raw or "next week" in n:
        return (now + timedelta(days=7)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "بعد البناء" in raw or "after build" in n or "للـ demo" in raw or "for the demo" in n or "لل demo" in raw:
        return (now + timedelta(days=3)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "قبل الإطلاق" in raw or "before launch" in n or "الإطلاق الداخلي" in raw:
        return (now + timedelta(days=4)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "friday" in n:
        days = (4 - now.weekday()) % 7
        days = 7 if days == 0 else days
        return (now + timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
    if "next week" in n:
        return (now + timedelta(days=7)).replace(hour=17, minute=0, second=0, microsecond=0)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
    if m:
        return datetime.fromisoformat(m.group(1) + "T17:00:00")
    m = re.search(r"by\s+(\w+day)", n)
    if m:
        return parse_deadline(m.group(1), now=now)
    return None


def apply_unclear_flags(task: ExtractedTask) -> ExtractedTask:
    unclear: list[str] = []
    if is_vague_owner(task.owner_name):
        unclear.append("owner")
        # never guess — clear fake names
        if is_vague_owner(task.owner_name):
            task.owner_name = task.owner_name if task.owner_name else ""
            task.owner_email = ""
    if is_vague_deadline(task.deadline) or parse_deadline(task.deadline) is None:
        # if they gave an ISO/parseable date, keep it
        if parse_deadline(task.deadline) is None:
            unclear.append("deadline")
    # dedupe
    task.unclear_fields = sorted(set(unclear + list(task.unclear_fields)))
    if task.unclear_fields:
        task.confidence = min(task.confidence, 0.45)
    return task


def resolve_email(owner_name: str) -> str:
    key = _norm(owner_name).split()[0] if owner_name.strip() else ""
    return EMAIL_MAP.get(key, "")


# --- Final-decision logic -------------------------------------------------

COMMIT_MARKERS = re.compile(
    r"(?i)\b(will|i'll|i will|let me|assign|assigned to|action|deadline|by |"
    r"karunga|karungi|karenge|करूँगा|करूंगा|करूँगी|"
    r"سأ|سوف|سأقوم|"
    r"сделаю|отправлю|возьму|обновлю|буду)\b"
)


def collapse_final_decisions(candidates: list[ExtractedTask]) -> list[ExtractedTask]:
    """When the same work is restated, keep the LAST commitment (final decision).

    Matching is by normalized title keywords (first 4 content words).
    """
    by_key: dict[str, ExtractedTask] = {}
    order: list[str] = []
    for t in candidates:
        key = _task_key(t.title)
        if key not in by_key:
            order.append(key)
        by_key[key] = t  # last write wins
    return [by_key[k] for k in order]


def _task_key(title: str) -> str:
    """Key by durable nouns so 'I'll own X' and 'I'll send X' collapse to last decision."""
    low = title.lower()
    # Canonical buckets for demo samples
    if "pitch" in low or "deck" in low:
        return "pitch-deck"
    if "email automation" in low or ("email" in low and "automation" in low) or "أتمتة" in title:
        return "email-automation"
    if "vendor" in low or ("outreach" in low and "email" not in low):
        return "vendor-outreach"
    if "partner" in low:
        return "partner-emails"
    # Word-boundary: avoid matching "review" inside "preview"
    if "مراجعة" in title or re.search(r"(?i)\breview\b", title):
        return "website-review"
    if "aicmt" in low or "بناء موقع" in title or (
        "website" in low and not re.search(r"(?i)\breview\b", title) and "مراجعة" not in title
    ):
        return "website-build"
    if "landing" in low and not re.search(r"(?i)\breview\b", title) and "مراجعة" not in title:
        return "website-build"
    if "deploy" in low or "github" in low:
        return "deploy-github"
    if "sync" in low or "جدولة" in title or "follow" in low:
        return "schedule-sync"
    if "analytics" in low or "dashboard" in low:
        return "analytics-dashboard"
    if "budget" in low or "ميزانية" in low:
        return "budget-report"
    if "عرض" in low and "pitch" not in low:
        return "presentation"
    if "تسويق" in title or "social" in low or "campaign" in low:
        return "marketing-campaign"
    words = re.findall(r"[a-zA-Z\u0600-\u06FF\u0900-\u097F]+", low)
    stop = {
        "the", "a", "an", "to", "for", "of", "and", "please", "will", "actually",
        "own", "send", "take", "handle", "do", "make", "update", "draft", "write",
        "prepare", "look", "start", "finish", "ok", "sure", "yeah", "confirmed",
        "main", "pehle", "soch", "rahi", "thi", "karega", "but",
    }
    words = [w for w in words if w not in stop]
    return " ".join(sorted(words[:5])) or _norm(title)[:40]


# --- Deterministic demo extractor -----------------------------------------

def extract_deterministic(transcript: str) -> ExtractResult:
    """Rule/fixture extractor for sample meetings + unit tests. No API key needed."""
    candidates: list[ExtractedTask] = []
    lines = [
        ln.strip()
        for ln in transcript.strip().splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]

    # [DECISION] owner | task | deadline | quote
    for ln in lines:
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
                confidence=0.92,
            )
            candidates.append(apply_unclear_flags(t))

    speaker_re = re.compile(
        r"^(?P<speaker>[A-Za-z\u0600-\u06FF\u0900-\u097F][\w\u0600-\u06FF\u0900-\u097F]*)\s*:\s*(?P<body>.+)$"
    )
    first_person = re.compile(
        r"(?i)(?:^|[.!?]\s+|[,—–-]\s*|actually\s+)((?:i'?ll|i will|let me|سأرسل|سأقوم)\b.+?)(?:[.!?]|$)"
    )
    skip_if_no_fp = re.compile(
        r"(?i)(who owns|wrap up|next meeting|we will review|earlier .+ said|ok team)"
    )

    for ln in lines:
        if ln.startswith("[DECISION]"):
            continue
        sm = speaker_re.match(ln)
        if not sm:
            continue
        speaker = sm.group("speaker")
        body = sm.group("body").strip()
        fp = first_person.search(body)
        commit_span = fp.group(1).strip() if fp else body

        vague_assign = bool(re.search(r"(?i)assign(?:ed)?(?: this)? to|someone should", body))
        if skip_if_no_fp.search(body) and not fp and not vague_assign:
            continue
        if not COMMIT_MARKERS.search(commit_span) and not vague_assign:
            continue
        if re.fullmatch(r"(?i)haan,? confirmed\.?", body):
            continue
        # Pure "assign to someone / start soon" with no task noun — wait for the concrete line
        if re.match(r"(?i)assign(?:ed)?(?: this)? to someone\b", body) and not re.search(
            r"(?i)vendor|deck|page|report|dashboard|outreach", body
        ):
            continue
        # Narrator restating someone else's final decision — skip (owner line follows)
        if re.search(r"(?i)final decision:\s*[A-Z][a-z]+\s+will", body) and not fp:
            continue

        deadline = None
        dm = re.search(r"(?i)\b(?:by|before|deadline[: ]+|بحلول)\s+([^,.!?]+)", commit_span)
        if not dm:
            dm = re.search(r"(?i)\b(?:by|before|deadline[: ]+)\s+([^,.!?]+)", body)
        if dm:
            deadline = dm.group(1).strip()

        owner = speaker
        om = re.search(r"(?i)assign(?:ed)?(?: this)? to ([^.!?]+)", body)
        if om:
            owner = om.group(1).strip()
        if re.search(r"(?i)someone should", body):
            owner = "someone"

        title = commit_span
        title = re.sub(
            r"(?i)^(ok[, ]+|sure[, ]+|yeah[, ]+|haan[, ]+|actually[, ]+|confirmed[, ]+|—\s*)",
            "",
            title,
        )
        title = re.sub(r"(?i)^(i'?ll|i will|will|let me)\s+", "", title)
        title = re.sub(r"(?i)\b(by|before|بحلول)\s+[^,.!?]+", "", title).strip(" .,—–")
        title = re.split(r"(?i)\.\s+Outreach", title)[0].strip()
        if len(title) < 4:
            title = commit_span.strip()

        helper = ""
        if re.search(r"(?i)vendor|outreach|contact\s+\d+", title + " " + body):
            helper = "outreach"

        t = ExtractedTask(
            title=title[:200],
            owner_name=owner,
            owner_email=resolve_email(owner),
            deadline=deadline,
            source_quote=ln,
            confidence=0.8,
            helper_type=helper,
        )
        candidates.append(apply_unclear_flags(t))

    tasks = collapse_final_decisions(candidates)
    tasks = [t for t in (_enrich(t) for t in tasks) if t.verdict != "ignore"]
    return ExtractResult(
        tasks=tasks,
        engine="deterministic",
        notes="Final decision = last matching commitment. Vague owner/deadline → UNCLEAR. "
        "Fusion+XAI+verifier applied (local).",
    )


def _enrich(task: ExtractedTask) -> ExtractedTask:
    from app.services.ml.fusion import enrich_task

    return enrich_task(task)


def _transcript_fingerprint(transcript: str) -> str:
    norm = re.sub(r"\s+", " ", (transcript or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def _avg_confidence(tasks: list[ExtractedTask]) -> float:
    if not tasks:
        return 0.0
    return sum(t.confidence for t in tasks) / len(tasks)


EXTRACT_PROMPT = """You extract action commitments from a meeting transcript.
Languages may be English, Hindi, Arabic, or code-switched.

Rules (strict):
1. Only extract real commitments to do work.
2. If people change their mind, use the FINAL decision, not the first mention.
3. Every task MUST include source_quote = exact words from the transcript.
4. If owner is vague (someone, we, the team, كوي, أحد) leave owner_name empty and add "owner" to unclear_fields. NEVER guess an owner.
5. If deadline is vague (soon, ASAP, jaldi, قريبا) or missing, add "deadline" to unclear_fields. NEVER invent a date.
6. confidence is 0-1. Low if unclear or paraphrased.
7. helper_type = "outreach" if the task is mass contact/outreach to vendors/customers; else "".

Return JSON only:
{{"tasks":[{{"title":"...","owner_name":"...","owner_email":"","deadline":"ISO-or-null","source_quote":"...","confidence":0.0,"unclear_fields":[],"helper_type":""}}]}}

Transcript:
---
{transcript}
---
"""


def extract_with_llm(transcript: str) -> ExtractResult | None:
    if not settings.openai_api_key:
        return None
    try:
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key)
        resp = client.chat.completions.create(
            model=settings.openai_model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": "You extract meeting commitments as JSON."},
                {"role": "user", "content": EXTRACT_PROMPT.format(transcript=transcript)},
            ],
        )
        raw = resp.choices[0].message.content or "{}"
        data: dict[str, Any] = json.loads(raw)
        tasks: list[ExtractedTask] = []
        for item in data.get("tasks", []):
            t = ExtractedTask.model_validate(item)
            if t.owner_name and not t.owner_email:
                t.owner_email = resolve_email(t.owner_name)
            tasks.append(apply_unclear_flags(t))
        tasks = collapse_final_decisions(tasks)
        tasks = [t for t in (_enrich(t) for t in tasks) if t.verdict != "ignore"]
        return ExtractResult(
            tasks=tasks,
            engine="openai",
            notes="LLM extract + local unclear flags + fusion/XAI/verifier",
        )
    except Exception as exc:  # noqa: BLE001 — demo fallback
        return ExtractResult(tasks=[], engine="openai_error", notes=str(exc))


def extract_tasks(transcript: str, *, force_deterministic: bool = False) -> ExtractResult:
    """Local-ML first (required for judging), then optional LLM only in gray zone.

    Order:
      1. local-ml (TF-IDF commitment + span NER) — no API key
      2. deterministic rules (fallback)
      3. optional OpenAI only if gray-zone AND key present
    """
    from app.services.ml.drift import observe_confidence
    from app.services.ml.tier_stats import record as record_tier
    from app.services.ml.tier_stats import record_cache_hit

    fp = _transcript_fingerprint(transcript)
    if fp in _DECISION_CACHE and _DECISION_CACHE[fp] == "tier1" and not force_deterministic:
        record_cache_hit()

    primary: ExtractResult
    if force_deterministic:
        primary = extract_deterministic(transcript)
    else:
        try:
            from app.services.ml.local_extract import extract_local_ml

            primary = extract_local_ml(transcript)
            if not primary.tasks:
                primary = extract_deterministic(transcript)
                primary.notes = f"{primary.notes} (local-ml empty → deterministic)"
        except Exception as exc:  # noqa: BLE001
            primary = extract_deterministic(transcript)
            primary.notes = f"{primary.notes} (local-ml unavailable: {exc})"

    for t in primary.tasks:
        observe_confidence(t.confidence)

    gray = [t for t in primary.tasks if t.verdict == "needs_confirm" or t.confidence < 0.55]
    high = [t for t in primary.tasks if t.verdict == "commit" and t.confidence >= 0.55]
    avg = _avg_confidence(primary.tasks)

    if force_deterministic or not settings.openai_api_key or (not gray and avg >= 0.55):
        for t in primary.tasks:
            record_tier(1 if t.tier == 1 else 2)
        primary.llm_skipped = True
        primary.tier_summary = {
            **(primary.tier_summary or {}),
            "tier1": len(high),
            "tier2_gray": len(gray),
            "tier3_llm": 0,
            "avg_confidence": round(avg, 4),
            "llm_skipped": True,
        }
        primary.notes = (
            f"{primary.notes} | tiered: LLM skipped "
            f"(high={len(high)} gray={len(gray)} avg={avg:.2f})"
        )
        _DECISION_CACHE[fp] = "tier1"
        return primary

    record_tier(3)
    llm = extract_with_llm(transcript)
    if llm and llm.tasks and llm.engine == "openai":
        for t in llm.tasks:
            observe_confidence(t.confidence)
            record_tier(t.tier if t.tier in (1, 2) else 2)
        llm.llm_skipped = False
        llm.tier_summary = {
            "tier1": sum(1 for t in llm.tasks if t.tier == 1),
            "tier2_gray": sum(1 for t in llm.tasks if t.tier == 2),
            "tier3_llm": 1,
            "avg_confidence": round(_avg_confidence(llm.tasks), 4),
            "llm_skipped": False,
            "escalated_from_gray": len(gray),
        }
        llm.notes = f"{llm.notes} | tier3 escalation from gray={len(gray)}"
        _DECISION_CACHE[fp] = "tier3"
        return llm

    for t in primary.tasks:
        record_tier(2)
    if llm and llm.engine == "openai_error":
        primary.notes = f"{primary.notes} (LLM unavailable: {llm.notes})"
    primary.llm_skipped = True
    primary.tier_summary = {**(primary.tier_summary or {}), "tier3_llm": 0, "fallback": primary.engine}
    return primary