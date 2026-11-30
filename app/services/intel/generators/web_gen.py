"""Template-based website builder (Jinja2 → index.html + styles.css + script.js + ZIP).

Content comes only from the shared project context. Sections without data are
omitted (no fake testimonials, pricing, contact details or forms). Overrides
(theme, removed/added sections, template switch) come from revisions.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.config import TEMPLATE_DIR
from app.services.intel.generators.common import lower_first, palette, present

LABELS = {
    "hero": "Home",
    "about": "About",
    "problem": "The problem",
    "features": "How it works",
    "audience": "Who it's for",
    "benefits": "Benefits",
    "pricing": "Pricing",
    "faq": "FAQ",
    "contact": "Contact",
    "details": "Details",
    "schedule": "Schedule",
    "cta": "",
}
SECTION_DATA = {
    "hero": ("name",),
    "about": ("solution",),
    "problem": ("problem",),
    "features": ("features",),
    "audience": ("audience",),
    "benefits": ("benefits",),
    "pricing": ("pricing",),
    "faq": ("faq",),
    "contact": ("contact_email",),
    "details": ("event_date", "location"),
    "schedule": ("timeline",),
    "cta": ("name",),
}


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=lambda name: bool(name and name.endswith(".html.j2")),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["lower_first"] = lower_first
    return env


def present_sections(fields: dict[str, Any], overrides: dict[str, Any]) -> list[str]:
    removed = set(overrides.get("removed_sections") or [])
    out = []
    for sec, keys in SECTION_DATA.items():
        if sec in removed:
            continue
        if any(present(fields, k) for k in keys):
            out.append(sec)
    return out


def render(template: dict[str, Any], fields: dict[str, Any], out_dir: Path, *, overrides: dict[str, Any] | None = None, version: int = 1) -> dict[str, Any]:
    overrides = overrides or {}
    env = _env()
    theme = overrides.get("theme") or fields.get("theme") or "light"
    pal = palette(fields.get("brand_colors"), theme)
    sections_present = present_sections(fields, overrides)
    features = [str(x) for x in (fields.get("features") or [])]
    benefits = [str(x) for x in (fields.get("benefits") or [])]
    primary_anchor = next((s for s in ("features", "about", "details", "problem") if s in sections_present), "")
    labels = dict(LABELS)
    labels.update(overrides.get("labels") or {})
    ctx = {
        "template_id": template["id"],
        "version": version,
        "lang": "en",
        "name": str(fields.get("name") or ""),
        "tagline": str(fields.get("tagline") or ""),
        "solution": str(fields.get("solution") or ""),
        "problem": str(fields.get("problem") or "").rstrip("."),
        "audience": str(fields.get("audience") or ""),
        "features": features,
        "benefits": benefits,
        "pricing": str(fields.get("pricing") or ""),
        "contact_email": str(fields.get("contact_email") or ""),
        "event_date": str(fields.get("event_date") or ""),
        "location": str(fields.get("location") or ""),
        "timeline": list(fields.get("timeline") or []),
        "metrics": [str(m) for m in (fields.get("metrics") or [])],
        "faq": list(fields.get("faq") or []),
        "present": sections_present,
        "labels": labels,
        "theme": "dark" if pal["is_dark"] else "light",
        "primary_anchor": primary_anchor,
        "cta_label": "See how it works" if "features" in sections_present else "Learn more",
        "cta_heading": str(fields.get("tagline") or f"Interested in {fields.get('name', 'this project')}?"),
        "meta_description": str(fields.get("tagline") or fields.get("solution") or fields.get("name") or "")[:160],
    }
    html = env.get_template(template["file"]).render(**ctx)
    css = env.get_template("web/styles.css.j2").render(palette=pal)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    (out_dir / "styles.css").write_text(css, encoding="utf-8")
    shutil.copyfile(TEMPLATE_DIR / "web" / "script.js", out_dir / "script.js")
    return {"sections": [s for s in _section_order(template, env) if s in sections_present], "palette": pal, "theme": ctx["theme"]}


def _section_order(template: dict[str, Any], env: Environment) -> list[str]:
    src = env.loader.get_source(env, template["file"])[0]
    import re

    m = re.search(r"set sections = \[(.*?)\]", src)
    return [s.strip(' "\'') for s in m.group(1).split(",")] if m else []


def make_zip(site_dir: Path, zip_path: Path) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(site_dir.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(site_dir))
    return zip_path
