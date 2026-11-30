"""Email drafts from Jinja2 text templates. Drafts are never sent without approval."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader

from app.config import TEMPLATE_DIR
from app.services.intel.generators.common import lower_first

RECIPIENT_RE = re.compile(
    r"(?i)\b(?:email|e-mail|mail|write|message|note|letter|reach out)\s+(?:to|for)\s+(?:the\s+)?(.+?)"
    r"(?:\s+(?:about|asking|requesting|regarding|re:|with|to ask|to request|to propose|proposing|explaining|introducing|"
    r"inviting|announcing|on|by|before|tomorrow|today|kal)\b|[.,!?]|$)"
)
ASK_RE = re.compile(r"(?i)\b(?:asking|requesting|to ask|to request|for permission to|asking for)\s+(.+?)(?:[.!?]|$)")
EMAIL_ADDR = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def parse_email_request(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    m = RECIPIENT_RE.search(text or "") or re.search(
        r"(?i)\b(?:email|e-mail|mail|message)\s+(?:the\s+)?(?!an?\b)([A-Za-z][\w ]{1,40}?)\s+(?:about|with|regarding|asking|requesting|to)\b", text or ""
    )
    if m:
        rec = m.group(1).strip(" .")
        out["recipient"] = " ".join(w if w.isupper() else w.capitalize() for w in rec.split())
    a = ASK_RE.search(text or "")
    if a:
        out["ask"] = a.group(1).strip()
    e = EMAIL_ADDR.search(text or "")
    if e:
        out["recipient_email"] = e.group(0)
    return out


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=False, trim_blocks=True, lstrip_blocks=False)
    env.filters["lower_first"] = lower_first
    return env


def build_fields(fields: dict[str, Any], spec: dict[str, Any], *, owner: str, deadline: str = "") -> dict[str, Any]:
    sol = str(fields.get("solution") or "")
    return {
        "recipient": spec.get("recipient") or "",
        "recipient_email": spec.get("recipient_email") or "",
        "ask": spec.get("ask") or "",
        "sender": owner or "The team",
        "name": str(fields.get("name") or ""),
        "solution": sol,
        "solution_short": " ".join(sol.split()[:6]),
        "problem": str(fields.get("problem") or ""),
        "audience": str(fields.get("audience") or ""),
        "features": [str(x) for x in (fields.get("features") or [])],
        "benefits": [str(x) for x in (fields.get("benefits") or [])],
        "decisions": [str(x) for x in (fields.get("decisions") or [])][-6:],
        "tasks": list(fields.get("tasks") or []),
        "timeline": list(fields.get("timeline") or []),
        "deadline": deadline,
    }


def render(template: dict[str, Any], fields: dict[str, Any], out_dir: Path, *, spec: dict[str, Any], owner: str, deadline: str = "", tone: str = "") -> dict[str, Any]:
    data = build_fields(fields, spec, owner=owner, deadline=deadline)
    text = _env().get_template(template["file"]).render(**data).strip()
    subject, _, body = text.partition("\n")
    subject = subject.removeprefix("Subject:").strip()
    body = re.sub(r"\n{3,}", "\n\n", body.strip()) + "\n"
    draft = {
        "to_name": data["recipient"],
        "to_email": data["recipient_email"],
        "subject": subject,
        "body": body,
        "tone": tone or "standard",
        "sent": False,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "email.json").write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "email.txt").write_text(f"To: {draft['to_name']} <{draft['to_email'] or 'address not provided'}>\nSubject: {subject}\n\n{body}", encoding="utf-8")
    return draft
