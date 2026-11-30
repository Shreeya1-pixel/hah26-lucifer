"""DOCX rendering with python-docx from JSON section specs (app/templates/docx)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Pt, RGBColor

from app.services.intel.generators.common import lower_first, palette, present


def _summary(f: dict[str, Any]) -> str:
    """Template sentence assembled only from stated facts."""
    parts = []
    name = f.get("name") or "This project"
    if f.get("solution"):
        s = f"{name} is {lower_first(f['solution'])}"
        if f.get("audience"):
            s += f" for {lower_first(f['audience'])}"
        parts.append(s + ".")
    if f.get("problem"):
        parts.append(f"It addresses the following problem: {lower_first(f['problem'])}.")
    if f.get("features"):
        parts.append("Key elements: " + ", ".join(lower_first(x) for x in f["features"]) + ".")
    tasks = f.get("tasks") or []
    if tasks:
        parts.append(f"{len(tasks)} action item(s) are tracked with named owners.")
    if not parts and f.get("conversation"):
        parts.append(f"Summary of a {len(f['conversation'])}-message discussion.")
    return " ".join(parts)


def render(spec: dict[str, Any], fields: dict[str, Any], out_path: Path, *, overrides: dict[str, Any] | None = None, owner: str = "") -> dict[str, Any]:
    overrides = overrides or {}
    pal = palette(fields.get("brand_colors"))
    primary = RGBColor.from_string(pal["primary_dark"].lstrip("#"))
    removed = set(overrides.get("removed_sections") or [])

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    title = spec.get("title", "{name}").replace("{name}", str(fields.get("name") or "Project"))
    h = doc.add_heading(title, level=0)
    for r in h.runs:
        r.font.color.rgb = primary
    meta = doc.add_paragraph()
    meta_run = meta.add_run(
        " · ".join(
            x for x in [
                f"Prepared by {owner}" if owner else "",
                datetime.utcnow().strftime("%d %B %Y"),
                f"Source: FollowThrough project context v{fields.get('_context_version', 0)}",
            ] if x
        )
    )
    meta_run.font.size = Pt(9)
    meta_run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    rendered, skipped = [], []
    for sec in spec.get("sections", []):
        typ, fld, heading = sec["type"], sec.get("field"), sec["heading"]
        if fld in removed or heading.lower() in removed:
            skipped.append(heading)
            continue
        if typ == "summary":
            text = _summary(fields)
            if not text:
                skipped.append(heading)
                continue
            doc.add_heading(heading, level=1)
            doc.add_paragraph(text)
        elif not present(fields, fld):
            skipped.append(heading)
            continue
        elif typ == "paragraph":
            doc.add_heading(heading, level=1)
            doc.add_paragraph(str(fields[fld]).rstrip(".") + ".")
        elif typ == "bullets":
            doc.add_heading(heading, level=1)
            vals = fields[fld] if isinstance(fields[fld], list) else [fields[fld]]
            for v in vals:
                doc.add_paragraph(str(v), style="List Bullet")
        elif typ == "timeline_table":
            doc.add_heading(heading, level=1)
            _table(doc, ["Milestone", "When"], [[m.get("milestone", ""), m.get("when", "")] for m in fields[fld]])
        elif typ == "tasks_table":
            doc.add_heading(heading, level=1)
            _table(doc, ["Owner", "Deliverable", "Due", "Status"],
                   [[t.get("owner", ""), t.get("title", ""), t.get("deadline") or "TBD", t.get("status", "")] for t in fields[fld]])
        elif typ == "transcript":
            doc.add_heading(heading, level=1)
            for m in fields[fld][:200]:
                p = doc.add_paragraph()
                r = p.add_run(f"{m.get('user', '')}: ")
                r.bold = True
                p.add_run(m.get("text", ""))
        rendered.append(heading)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    return {"sections": rendered, "skipped": skipped}


def _table(doc, headers: list[str], rows: list[list[str]]) -> None:
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Light Grid Accent 1"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, hdr in enumerate(headers):
        t.rows[0].cells[i].text = hdr
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v)
