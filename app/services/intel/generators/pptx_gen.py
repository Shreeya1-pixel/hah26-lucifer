"""Deterministic PowerPoint rendering with python-pptx (16:9, brand palette).

Slides come from the template spec (``app/templates/ppt/*.json``). A slide is
rendered only when its fields have real content; requested slide counts select
slides by priority. Charts are drawn only from numeric metrics stated in the
conversation. Speaker notes record where each slide's content came from.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from app.services.intel.generators.common import numeric_metrics, palette, present

W, H = Inches(13.333), Inches(7.5)


def _rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h.lstrip("#").upper())


def _text(slide, x, y, w, h, text, *, size=18, bold=False, color="#0F172A", align=PP_ALIGN.LEFT, font="Calibri", middle=False):
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    if middle:
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    lines = text if isinstance(text, list) else [text]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = str(line)
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.name = font
        r.font.color.rgb = _rgb(color)
    return box


def _rect(slide, x, y, w, h, fill, *, shape=MSO_SHAPE.RECTANGLE, line=None):
    s = slide.shapes.add_shape(shape, x, y, w, h)
    s.fill.solid()
    s.fill.fore_color.rgb = _rgb(fill)
    if line:
        s.line.color.rgb = _rgb(line)
    else:
        s.line.fill.background()
    s.shadow.inherit = False
    return s


def _fit(text: str, base: int, *, long_at: int = 140) -> int:
    n = len(text or "")
    if n > long_at * 2:
        return max(base - 10, 14)
    if n > long_at:
        return max(base - 6, 16)
    return base


class DeckBuilder:
    def __init__(self, fields: dict[str, Any], pal: dict[str, str], *, owner: str = ""):
        self.f = fields
        self.p = pal
        self.owner = owner
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = W, H
        self.blank = self.prs.slide_layouts[6]
        self.n = 0

    # chrome shared by content slides
    def _content_slide(self, title: str):
        s = self.prs.slides.add_slide(self.blank)
        self.n += 1
        _rect(s, 0, 0, W, H, "#FFFFFF")
        _rect(s, 0, 0, Inches(0.22), H, self.p["primary"])
        _text(s, Inches(0.7), Inches(0.45), Inches(11.5), Inches(0.9), title, size=34, bold=True, color=self.p["primary_dark"])
        _rect(s, Inches(0.7), Inches(1.32), Inches(1.4), Emu(54000), self.p["accent"])
        name = str(self.f.get("name") or "")
        _text(s, Inches(0.7), Inches(6.85), Inches(8), Inches(0.4), name, size=11, color="#64748B")
        _text(s, Inches(11.6), Inches(6.85), Inches(1.2), Inches(0.4), str(self.n), size=11, color="#64748B", align=PP_ALIGN.RIGHT)
        return s

    def _notes(self, slide, text: str):
        slide.notes_slide.notes_text_frame.text = text

    # ---- layouts --------------------------------------------------------
    def title(self, spec, prov):
        s = self.prs.slides.add_slide(self.blank)
        self.n += 1
        _rect(s, 0, 0, W, H, self.p["primary"])
        _rect(s, 0, Inches(5.6), W, Inches(1.9), self.p["primary_dark"])
        _rect(s, Inches(0.9), Inches(2.05), Inches(1.6), Emu(70000), self.p["accent"])
        _text(s, Inches(0.9), Inches(2.3), Inches(11.5), Inches(1.6), self.f.get("name", ""), size=66, bold=True, color=self.p["on_primary"])
        sub = self.f.get("tagline") or self.f.get("solution") or ""
        if sub:
            _text(s, Inches(0.9), Inches(3.75), Inches(11), Inches(1.2), sub, size=_fit(sub, 26, long_at=70), color=self.p["on_primary"])
        meta = " · ".join(x for x in [f"Prepared by {self.owner}" if self.owner else "", datetime.utcnow().strftime("%d %B %Y")] if x)
        _text(s, Inches(0.9), Inches(6.2), Inches(11), Inches(0.6), meta, size=16, color=self.p["on_primary"])
        self._notes(s, f"Title from project context. {prov}")

    def statement(self, spec, prov):
        field = spec["fields"][0]
        val = str(self.f.get(field) or "").rstrip(".") + "."
        s = self._content_slide(spec["title"])
        _rect(s, Inches(0.7), Inches(2.0), Inches(11.9), Inches(3.6), self.p["surface"], shape=MSO_SHAPE.ROUNDED_RECTANGLE, line=self.p["border"])
        _rect(s, Inches(0.7), Inches(2.0), Inches(0.14), Inches(3.6), self.p["primary"])
        _text(s, Inches(1.3), Inches(2.2), Inches(10.9), Inches(2.6), val, size=_fit(val, 40, long_at=100), bold=True, color=self.p["text"], middle=True)
        if field == "problem" and self.f.get("audience"):
            _text(s, Inches(1.3), Inches(4.85), Inches(10.9), Inches(0.5), f"Affects: {self.f['audience']}", size=18, color=self.p["muted"])
        elif field == "solution" and self.f.get("features"):
            _text(s, Inches(1.3), Inches(4.85), Inches(10.9), Inches(0.5), "Built on: " + ", ".join(map(str, self.f["features"][:4])), size=18, color=self.p["muted"])
        self._notes(s, prov)

    def bullets(self, spec, prov):
        items: list[str] = []
        for fld in spec["fields"]:
            v = self.f.get(fld)
            items += [str(x) for x in v] if isinstance(v, list) else ([str(v)] if v else [])
        items = items[:7]
        s = self._content_slide(spec["title"])
        y = Inches(1.9)
        step = Inches(min(0.82, 4.6 / max(len(items), 1)))
        for it in items:
            _rect(s, Inches(0.8), y + Inches(0.14), Inches(0.16), Inches(0.16), self.p["primary"], shape=MSO_SHAPE.OVAL)
            _text(s, Inches(1.15), y, Inches(11.2), step, it, size=_fit(it, 24, long_at=90), color=self.p["text"])
            y += step
        self._notes(s, prov)

    def cards(self, spec, prov):
        items = [str(x) for x in (self.f.get(spec["fields"][0]) or [])][:6]
        s = self._content_slide(spec["title"])
        cols = min(len(items), 3) or 1
        rows = (len(items) + cols - 1) // cols
        gap = Inches(0.35)
        cw = int((Inches(11.9) - gap * (cols - 1)) / cols)
        ch = int(min(Inches(2.2), (Inches(4.6) - gap * (rows - 1)) / max(rows, 1)))
        for i, it in enumerate(items):
            r, c = divmod(i, cols)
            x = Inches(0.7) + (cw + gap) * c
            y = Inches(1.85) + (ch + gap) * r
            _rect(s, x, y, cw, ch, self.p["surface"], shape=MSO_SHAPE.ROUNDED_RECTANGLE, line=self.p["border"])
            _rect(s, x, y, cw, Inches(0.12), self.p["primary"])
            _text(s, x + Inches(0.3), y + Inches(0.3), Inches(0.8), Inches(0.6), f"{i + 1:02d}", size=22, bold=True, color=self.p["primary"])
            _text(s, x + Inches(0.3), y + Inches(0.9), cw - Inches(0.6), ch - Inches(1.0), it, size=_fit(it, 22, long_at=60), bold=True, color=self.p["text"])
        self._notes(s, prov)

    def two_column(self, spec, prov):
        left_f, right_f = spec["fields"][0], spec["fields"][1]
        s = self._content_slide(spec["title"])
        cols = [(left_f, self.f.get(left_f)), (right_f, self.f.get(right_f))]
        cols = [(k, v) for k, v in cols if v]
        width = Inches(11.9) if len(cols) == 1 else Inches(5.75)
        for i, (k, v) in enumerate(cols):
            x = Inches(0.7) + i * Inches(6.15)
            _rect(s, x, Inches(1.85), width, Inches(4.6), self.p["surface"], shape=MSO_SHAPE.ROUNDED_RECTANGLE, line=self.p["border"])
            _text(s, x + Inches(0.35), Inches(2.1), width - Inches(0.7), Inches(0.5), k.replace("_", " ").title(), size=16, bold=True, color=self.p["primary"])
            lines = [f"• {x}" for x in v] if isinstance(v, list) else [str(v)]
            _text(s, x + Inches(0.35), Inches(2.7), width - Inches(0.7), Inches(3.6), lines[:6], size=22 if isinstance(v, list) else 28, bold=not isinstance(v, list), color=self.p["text"])
        self._notes(s, prov)

    def metrics_chart(self, spec, prov):
        metrics = [str(m) for m in (self.f.get("metrics") or [])]
        nums = numeric_metrics(metrics)
        s = self._content_slide(spec["title"])
        units = {u for _, _, u in nums}
        if len(nums) >= 2 and len(units) == 1:
            cd = CategoryChartData()
            cd.categories = [lbl for lbl, _, _ in nums]
            cd.add_series("Value" + (" (%)" if "%" in units else ""), [v for _, v, _ in nums])
            gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.9), Inches(1.8), Inches(11.5), Inches(4.8), cd)
            ch = gf.chart
            ch.has_legend = False
            plot = ch.plots[0]
            plot.has_data_labels = True
            plot.series[0].format.fill.solid()
            plot.series[0].format.fill.fore_color.rgb = _rgb(self.p["primary"])
            self._notes(s, f"Chart drawn from numeric metrics stated in the conversation: {metrics}. {prov}")
        else:
            # Not enough comparable numbers for a chart → stat callouts of the stated metrics
            for i, m in enumerate(metrics[:3]):
                x = Inches(0.7) + i * Inches(4.05)
                _rect(s, x, Inches(2.0), Inches(3.8), Inches(3.6), self.p["surface"], shape=MSO_SHAPE.ROUNDED_RECTANGLE, line=self.p["border"])
                nm = numeric_metrics([m])
                big = f"{nm[0][1]:g}{nm[0][2]}" if nm else "•"
                _text(s, x + Inches(0.3), Inches(2.3), Inches(3.2), Inches(1.3), big, size=54, bold=True, color=self.p["primary"])
                _text(s, x + Inches(0.3), Inches(3.7), Inches(3.2), Inches(1.7), m, size=16, color=self.p["text"])
            self._notes(s, f"No chart: fewer than two comparable numeric metrics. {prov}")

    def timeline_table(self, spec, prov):
        rows = list(self.f.get("timeline") or [])[:8]
        s = self._content_slide(spec["title"])
        tbl = s.shapes.add_table(len(rows) + 1, 2, Inches(0.9), Inches(1.9), Inches(11.5), Inches(0.5) * (len(rows) + 1)).table
        tbl.columns[0].width = Inches(5.5)
        tbl.columns[1].width = Inches(6.0)
        for j, hdr in enumerate(["Milestone", "When"]):
            tbl.cell(0, j).text = hdr
        for i, m in enumerate(rows, start=1):
            tbl.cell(i, 0).text = str(m.get("milestone", "")) if isinstance(m, dict) else str(m)
            tbl.cell(i, 1).text = str(m.get("when", "")) if isinstance(m, dict) else ""
        self._style_table(tbl)
        self._notes(s, prov)

    def next_steps(self, spec, prov):
        tasks = list(self.f.get("tasks") or [])[:8]
        s = self._content_slide(spec["title"])
        tbl = s.shapes.add_table(len(tasks) + 1, 3, Inches(0.9), Inches(1.9), Inches(11.5), Inches(0.5) * (len(tasks) + 1)).table
        for j, (hdr, w) in enumerate([("Owner", 2.6), ("Deliverable", 6.6), ("Due", 2.3)]):
            tbl.columns[j].width = Inches(w)
            tbl.cell(0, j).text = hdr
        for i, t in enumerate(tasks, start=1):
            tbl.cell(i, 0).text = t.get("owner", "")
            tbl.cell(i, 1).text = t.get("title", "")
            tbl.cell(i, 2).text = t.get("deadline", "") or "TBD"
        self._style_table(tbl)
        self._notes(s, f"Owners and deadlines are the tasks FollowThrough tracks for this conversation. {prov}")

    def closing(self, spec, prov):
        s = self.prs.slides.add_slide(self.blank)
        self.n += 1
        _rect(s, 0, 0, W, H, self.p["primary_dark"])
        _text(s, Inches(0.9), Inches(2.5), Inches(11.5), Inches(1.4), self.f.get("name", "Thank you"), size=60, bold=True, color="#FFFFFF")
        sub = self.f.get("tagline") or self.f.get("solution") or ""
        if sub:
            _text(s, Inches(0.9), Inches(3.9), Inches(11.5), Inches(0.9), sub, size=24, color="#FFFFFF")
        _rect(s, Inches(0.9), Inches(2.3), Inches(1.6), Emu(70000), self.p["accent"])
        if self.f.get("contact_email"):
            _text(s, Inches(0.9), Inches(5.2), Inches(11.5), Inches(0.6), str(self.f["contact_email"]), size=20, color="#FFFFFF")
        self._notes(s, prov)

    def _style_table(self, tbl):
        for r in range(len(tbl.rows)):
            for c in range(len(tbl.columns)):
                cell = tbl.cell(r, c)
                cell.fill.solid()
                cell.fill.fore_color.rgb = _rgb(self.p["primary"] if r == 0 else (self.p["surface"] if r % 2 else "#FFFFFF"))
                for p in cell.text_frame.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(16 if r else 15)
                        run.font.bold = r == 0
                        run.font.color.rgb = _rgb(self.p["on_primary"] if r == 0 else self.p["text"])


def plan_slides(spec: dict[str, Any], fields: dict[str, Any], requested: int | None) -> dict[str, Any]:
    """Pick slides that have real content; honour requested count by priority."""
    available, skipped = [], []
    for sl in spec.get("slides", []):
        flds = sl.get("fields", [])
        if sl["layout"] == "two_column":
            ok = any(present(fields, f) for f in flds)
        elif sl["layout"] == "closing":
            ok = present(fields, "name")
        else:
            ok = all(present(fields, f) for f in flds[:1]) and (sl["layout"] != "title" or present(fields, "name"))
        (available if ok else skipped).append(sl)
    chosen = list(available)
    note = ""
    if requested:
        if requested < len(chosen):
            keep = sorted(chosen, key=lambda s: s.get("priority", 99))[:requested]
            chosen = [s for s in available if s in keep]
        elif requested > len(chosen):
            note = (
                f"Requested {requested} slides but the conversation only has content for {len(chosen)}. "
                f"Add details (e.g. {', '.join(sorted({f for s in skipped for f in s.get('fields', [])})[:4]) or 'more context'}) to grow the deck."
            )
    return {"slides": chosen, "skipped": [s["title"] for s in skipped], "note": note}


def render(spec: dict[str, Any], fields: dict[str, Any], out_path: Path, *, overrides: dict[str, Any] | None = None, owner: str = "") -> dict[str, Any]:
    overrides = overrides or {}
    pal = palette(fields.get("brand_colors"), overrides.get("theme", fields.get("theme", "light")))
    plan = plan_slides(spec, fields, overrides.get("slide_count"))
    deck = DeckBuilder(fields, pal, owner=owner)
    prov = fields.get("_provenance", {})
    rendered = []
    for sl in plan["slides"]:
        title = sl["title"].replace("{name}", str(fields.get("name", "")))
        src = "; ".join(
            f"{f} ← {prov[f].get('user', '?')}: “{str(prov[f].get('text', ''))[:90]}”" for f in sl.get("fields", []) if f in prov
        )
        getattr(deck, sl["layout"])({**sl, "title": title}, f"Source: {src}" if src else "Source: project context")
        rendered.append({"layout": sl["layout"], "title": title})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    deck.prs.save(out_path)
    return {"slides": rendered, "skipped": plan["skipped"], "note": plan["note"], "palette": pal}
