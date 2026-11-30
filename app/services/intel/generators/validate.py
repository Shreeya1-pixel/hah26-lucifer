"""Artifact validation — every artifact is re-opened / parsed before delivery."""

from __future__ import annotations

import csv
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

UNRESOLVED = re.compile(r"\{\{|\{%|\{name\}|\bNone\b|\bundefined\b")


def validate_pptx(path: Path, rules: dict[str, Any]) -> dict[str, Any]:
    from pptx import Presentation

    errors: list[str] = []
    prs = Presentation(str(path))
    slides = list(prs.slides)
    texts = []
    for i, s in enumerate(slides, 1):
        t = " ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame)
        for sh in s.shapes:
            if sh.has_table:
                t += " " + " ".join(c.text for r in sh.table.rows for c in r.cells)
        if not t.strip() and not any(sh.has_chart for sh in s.shapes):
            errors.append(f"slide {i} has no text")
        if UNRESOLVED.search(t):
            errors.append(f"slide {i} has an unresolved placeholder")
        texts.append(t)
    lo, hi = rules.get("min_slides", 1), rules.get("max_slides", 30)
    if not lo <= len(slides) <= hi:
        errors.append(f"slide count {len(slides)} outside {lo}–{hi}")
    return {"ok": not errors, "errors": errors, "slides": len(slides), "bytes": path.stat().st_size,
            "charts": sum(1 for s in slides for sh in s.shapes if sh.has_chart)}


class _SiteParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: set[str] = set()
        self.anchors: list[str] = []
        self.forms = 0
        self.has_viewport = False
        self.stylesheets: list[str] = []
        self.scripts: list[str] = []
        self.sections: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "section" and a.get("id"):
            self.sections.append(a["id"])
        if tag == "a" and (a.get("href") or "").startswith("#"):
            self.anchors.append(a["href"][1:])
        if tag == "form":
            self.forms += 1
        if tag == "meta" and a.get("name") == "viewport":
            self.has_viewport = True
        if tag == "link" and a.get("rel") == "stylesheet":
            self.stylesheets.append(a.get("href", ""))
        if tag == "script" and a.get("src"):
            self.scripts.append(a["src"])


def validate_site(site_dir: Path, rules: dict[str, Any], zip_path: Path | None = None) -> dict[str, Any]:
    errors: list[str] = []
    html = (site_dir / "index.html").read_text(encoding="utf-8")
    p = _SiteParser()
    p.feed(html)
    if UNRESOLVED.search(html):
        errors.append("unresolved template placeholder in index.html")
    for anchor in p.anchors:
        if anchor and anchor not in p.ids:
            errors.append(f"broken in-page link #{anchor}")
    for req in rules.get("required_sections", []):
        sec = "top" if req == "hero" else req
        if sec not in p.ids:
            errors.append(f"required section '{req}' missing")
    if rules.get("no_fake_forms") and p.forms:
        errors.append("site contains a <form> without a backend")
    if rules.get("responsive") and not p.has_viewport:
        errors.append("missing responsive viewport meta")
    for ref in p.stylesheets + p.scripts:
        if not (site_dir / ref).exists():
            errors.append(f"referenced file missing: {ref}")
    css = (site_dir / "styles.css").read_text(encoding="utf-8")
    if "@media" not in css:
        errors.append("stylesheet has no responsive breakpoints")
    if zip_path is not None:
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
            if not {"index.html", "styles.css"} <= names:
                errors.append("zip missing index.html/styles.css")
            if zf.testzip() is not None:
                errors.append("zip is corrupt")
    return {"ok": not errors, "errors": errors, "sections": p.sections, "links_checked": len(p.anchors), "forms": p.forms}


def validate_docx(path: Path, rules: dict[str, Any]) -> dict[str, Any]:
    from docx import Document

    errors: list[str] = []
    d = Document(str(path))
    heads = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    body = "\n".join(p.text for p in d.paragraphs)
    if len(heads) < rules.get("min_headings", 1):
        errors.append(f"only {len(heads)} headings (min {rules.get('min_headings', 1)})")
    if UNRESOLVED.search(body):
        errors.append("unresolved placeholder in document")
    return {"ok": not errors, "errors": errors, "headings": heads, "tables": len(d.tables), "bytes": path.stat().st_size}


def validate_email(path: Path, rules: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    d = json.loads(path.read_text(encoding="utf-8"))
    if not d.get("subject"):
        errors.append("empty subject")
    if not d.get("to_name"):
        errors.append("no recipient")
    if len(d.get("body", "")) > rules.get("max_body_chars", 3000):
        errors.append("body too long")
    if UNRESOLVED.search(d.get("subject", "") + d.get("body", "")):
        errors.append("unresolved placeholder")
    return {"ok": not errors, "errors": errors, "chars": len(d.get("body", "")), "has_address": bool(d.get("to_email"))}


def validate_csv(path: Path, rules: dict[str, Any]) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        rows = list(csv.reader(f))
    errors = [] if rows and len(rows[0]) >= rules.get("min_columns", 1) else ["too few columns"]
    return {"ok": not errors, "errors": errors, "columns": rows[0] if rows else [], "rows": max(len(rows) - 1, 0)}
