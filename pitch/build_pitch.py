#!/usr/bin/env python3
"""Build FollowThrough Hack After Hours pitch deck (black / red).

Stresses: multilingual (EN · HI+EN · AR), local ML ($0 OpenAI on critical path),
judging map (100 pts), real-story GTM, flowcharts + live UI screenshots.
"""

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent
IMG = ROOT / "img"
OUT = ROOT / "FollowThrough_Pitch.pptx"
DESKTOP = Path.home() / "Desktop" / "FollowThrough_Pitch.pptx"
PDF = ROOT / "FollowThrough_Pitch.pdf"

BG = RGBColor(0x0A, 0x0A, 0x0A)
BG_CARD = RGBColor(0x16, 0x16, 0x16)
RED = RGBColor(0xE1, 0x06, 0x00)
RED_SOFT = RGBColor(0xFF, 0x4D, 0x4D)
WHITE = RGBColor(0xF5, 0xF5, 0xF5)
GRAY = RGBColor(0xA8, 0xA8, 0xA8)
MUTED = RGBColor(0x6E, 0x6E, 0x6E)

W, H = Inches(13.333), Inches(7.5)


def _set_run(run, size=18, bold=False, color=WHITE, name="Arial"):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = name


def add_bg(slide, color=BG):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, H)
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    spTree = slide.shapes._spTree
    sp = shape._element
    spTree.remove(sp)
    spTree.insert(2, sp)
    return shape


def accent_bar(slide, top=Inches(0), height=Inches(0.08)):
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, top, W, height)
    bar.fill.solid()
    bar.fill.fore_color.rgb = RED
    bar.line.fill.background()
    return bar


def red_line(slide, left, top, width):
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, Pt(3))
    line.fill.solid()
    line.fill.fore_color.rgb = RED
    line.line.fill.background()
    return line


def textbox(slide, left, top, width, height, text, size=18, bold=False, color=WHITE, align=PP_ALIGN.LEFT, name="Arial"):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    _set_run(run, size=size, bold=bold, color=color, name=name)
    return box


def bullets(slide, left, top, width, height, items, size=16, color=WHITE, spacing=8):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        p.space_after = Pt(spacing)
        run = p.add_run()
        run.text = f"•  {item}"
        _set_run(run, size=size, bold=False, color=color)
    return box


def card(slide, left, top, width, height, fill=BG_CARD, border=RED):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.color.rgb = border
    shape.line.width = Pt(1.5)
    try:
        shape.adjustments[0] = 0.08
    except Exception:
        pass
    return shape


def section_title(slide, title, subtitle=None):
    accent_bar(slide)
    textbox(slide, Inches(0.6), Inches(0.35), Inches(12), Inches(0.6), title, size=32, bold=True, color=WHITE)
    red_line(slide, Inches(0.6), Inches(0.95), Inches(1.4))
    if subtitle:
        textbox(slide, Inches(0.6), Inches(1.1), Inches(12), Inches(0.45), subtitle, size=16, bold=False, color=GRAY)


def footer(slide, page, total):
    textbox(
        slide,
        Inches(0.5),
        Inches(7.05),
        Inches(8),
        Inches(0.3),
        "FollowThrough  ·  Hack After Hours  ·  Future of Work  ·  Local ML · Multilingual",
        size=10,
        color=MUTED,
    )
    textbox(slide, Inches(11.5), Inches(7.05), Inches(1.3), Inches(0.3), f"{page}/{total}", size=10, color=MUTED, align=PP_ALIGN.RIGHT)


def add_picture_safe(slide, path, left, top, width=None, height=None):
    p = Path(path)
    if not p.exists():
        return None
    kwargs = {}
    if width is not None:
        kwargs["width"] = width
    if height is not None:
        kwargs["height"] = height
    return slide.shapes.add_picture(str(p), left, top, **kwargs)


def build():
    prs = Presentation()
    prs.slide_width = W
    prs.slide_height = H
    blank = prs.slide_layouts[6]
    total = 20
    page = 0

    def next_page():
        nonlocal page
        page += 1
        return page

    # 1 Title
    s = prs.slides.add_slide(blank)
    add_bg(s)
    add_picture_safe(s, IMG / "ft_hero.jpg", 0, 0, width=W)
    left_panel = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(7.4), H)
    left_panel.fill.solid()
    left_panel.fill.fore_color.rgb = RGBColor(0x0A, 0x0A, 0x0A)
    left_panel.line.fill.background()
    accent_bar(s)
    textbox(s, Inches(0.7), Inches(1.5), Inches(6.2), Inches(0.4), "HACK AFTER HOURS  ·  FUTURE OF WORK", size=12, bold=True, color=RED)
    textbox(s, Inches(0.7), Inches(2.0), Inches(6.4), Inches(1.0), "FollowThrough", size=52, bold=True, color=WHITE)
    textbox(
        s,
        Inches(0.7),
        Inches(3.2),
        Inches(6.2),
        Inches(1.2),
        "Meetings in English, Hindi+English, Arabic →\nnamed owners in Slack. Local ML. $0 OpenAI.",
        size=18,
        color=GRAY,
    )
    textbox(s, Inches(0.7), Inches(4.7), Inches(6.2), Inches(0.4), "Upload → Split by person → Slack · Admin · Audit", size=14, bold=True, color=RED_SOFT)
    textbox(s, Inches(0.7), Inches(5.4), Inches(6.2), Inches(0.6), "No silent call bot · consent · SHA-256 hash chain", size=13, color=MUTED)
    footer(s, next_page(), total)

    # 2 Judging map
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Judging map — aim 100/100", "Every criterion → live demo step or one-command check (JUDGING.md).")
    add_picture_safe(s, IMG / "flow_judging.png", Inches(0.35), Inches(1.35), width=Inches(12.5))
    footer(s, next_page(), total)

    # 3 Real stories
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Real stories we hear", "Not abstract productivity — this is what ops / PMs / founders say.")
    stories = [
        ("Dubai product standup", "Hindi + English in one room. Notes in English. Owner names get lost. Friday arrives — pitch deck still “someone’s job.”"),
        ("Agency client call", "Arabic MSA + English. Recap email goes out. Three vendors never get contacted. Client asks “what happened?”"),
        ("5-person startup", "Everyone was “in the meeting.” Nobody was DRI. Slack scrolls. Work dies quietly."),
        ("The pattern", "Tools write transcripts. Humans still chase. Multilingual teams pay the tax twice."),
    ]
    for i, (t, b) in enumerate(stories):
        col, row = i % 2, i // 2
        left = Inches(0.5) + Inches(col * 6.4)
        top = Inches(1.6) + Inches(row * 2.5)
        card(s, left, top, Inches(6.15), Inches(2.25))
        textbox(s, left + Inches(0.3), top + Inches(0.3), Inches(5.5), Inches(0.4), t, size=18, bold=True, color=RED)
        textbox(s, left + Inches(0.3), top + Inches(0.9), Inches(5.5), Inches(1.1), b, size=14, color=WHITE)
    footer(s, next_page(), total)

    # 4 Research faces
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "What the research keeps saying", "Unclear next steps = wasted meetings.")
    pics = [
        (IMG / "ft_news_meeting.jpg", "Long meeting. Vague next steps."),
        (IMG / "ft_news_overload.jpg", "Chat pile-up. Follow-up lost."),
        (IMG / "ft_news_forgotten.jpg", "Board empty. No owners."),
        (IMG / "ft_news_no_owner.jpg", "HBR: no DRI = stall."),
    ]
    for i, (path, caption) in enumerate(pics):
        col, row = i % 2, i // 2
        left = Inches(0.5) + Inches(col * 6.4)
        top = Inches(1.45) + Inches(row * 2.7)
        add_picture_safe(s, path, left, top, width=Inches(6.1))
        shade = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top + Inches(2.05), Inches(6.1), Inches(0.4))
        shade.fill.solid()
        shade.fill.fore_color.rgb = RGBColor(0x0A, 0x0A, 0x0A)
        shade.line.fill.background()
        textbox(s, left + Inches(0.15), top + Inches(2.08), Inches(5.8), Inches(0.35), caption, size=13, bold=True, color=RED)
    footer(s, next_page(), total)

    # 5 Broken loop
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "The broken loop", "Talk → forget → rework → more meetings.")
    add_picture_safe(s, IMG / "mermaid_problem.png", Inches(0.5), Inches(1.4), height=Inches(5.3))
    bullets(
        s,
        Inches(5.4),
        Inches(1.8),
        Inches(7.3),
        Inches(4.5),
        [
            "Notes tools stop at the transcript.",
            "Multilingual rooms make ownership even fuzzier.",
            "Hosted LLM note apps add API cost — still no chase.",
            "FollowThrough: extract → name owners → Slack → audit.",
        ],
        size=16,
        spacing=14,
    )
    footer(s, next_page(), total)

    # 6 Numbers
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "The numbers", "Easy to say. Hard to ignore.")
    add_picture_safe(s, IMG / "chart_stats.png", Inches(0.5), Inches(1.5), width=Inches(8.2))
    callouts = [
        ("92%", "Workers want AI help with follow-up (ClickUp)"),
        ("$130M", "Avg yearly cost of bad meetings (Jabra)"),
        ("<50%", "Action items that get done (iBabs)"),
    ]
    for i, (n, lab) in enumerate(callouts):
        top = Inches(1.7) + Inches(i * 1.6)
        card(s, Inches(9.0), top, Inches(3.8), Inches(1.4))
        textbox(s, Inches(9.15), top + Inches(0.2), Inches(3.5), Inches(0.5), n, size=28, bold=True, color=RED, align=PP_ALIGN.CENTER)
        textbox(s, Inches(9.15), top + Inches(0.75), Inches(3.5), Inches(0.55), lab, size=12, color=GRAY, align=PP_ALIGN.CENTER)
    footer(s, next_page(), total)

    # 7 Solution + UI
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "The product (live UI)", "Upload → Split by person → Send to Slack.")
    add_picture_safe(s, IMG / "ui_upload.png", Inches(0.4), Inches(1.35), height=Inches(5.5))
    bullets(
        s,
        Inches(8.3),
        Inches(1.7),
        Inches(4.5),
        Inches(5.0),
        [
            "Consent checkbox first.",
            "Paste HI+EN / EN / AR transcript or upload audio.",
            "Split by person — local ML.",
            "Send to Slack (#ft-priya…).",
            "Admin + Audit for the lead.",
            "Outreach lives in Slack — not a cluttered dashboard.",
        ],
        size=15,
        spacing=12,
    )
    footer(s, next_page(), total)

    # 8 Multilingual (STRESS)
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Multilingual is the product", "Dubai / MENA / India teams don’t meet in one language.")
    add_picture_safe(s, IMG / "flow_multilingual.png", Inches(0.35), Inches(1.35), width=Inches(12.5))
    footer(s, next_page(), total)

    # 9 Local ML $0
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Works with local ML — $0 OpenAI", "Critical path never needs a hosted LLM bill.")
    add_picture_safe(s, IMG / "flow_local_ml.png", Inches(0.35), Inches(1.35), width=Inches(12.5))
    footer(s, next_page(), total)

    # 10 Cost compare
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Why this wins AI / data (25 pts)", "Deterministic engine scored. LLM optional gray-zone only.")
    add_picture_safe(s, IMG / "flow_cost_compare.png", Inches(0.45), Inches(1.35), width=Inches(12.3))
    footer(s, next_page(), total)

    # 11 How it works
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "How it works", "Flowchart: talk → own → do.")
    add_picture_safe(s, IMG / "flow_core.png", Inches(0.4), Inches(1.35), width=Inches(12.4))
    add_picture_safe(s, IMG / "mermaid_product.png", Inches(0.5), Inches(4.35), width=Inches(12.2))
    footer(s, next_page(), total)

    # 12 Admin UI
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Admin view", "Accepted · done · pending — by person.")
    add_picture_safe(s, IMG / "ui_admin.png", Inches(0.35), Inches(1.3), height=Inches(5.55))
    bullets(
        s,
        Inches(8.4),
        Inches(1.7),
        Inches(4.4),
        Inches(5.0),
        [
            "Totals at a glance.",
            "Cards per owner (Priya / Amit / Sara).",
            "Accept · Done · Blocked.",
            "Remind on Slack.",
            "One login — separate #ft-* chats.",
        ],
        size=15,
        spacing=12,
    )
    footer(s, next_page(), total)

    # 13 Audit UI
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Proper audit log", "Immutable trail — time · event · meeting · status · detail.")
    add_picture_safe(s, IMG / "ui_audit.png", Inches(0.35), Inches(1.3), height=Inches(5.55))
    bullets(
        s,
        Inches(8.4),
        Inches(1.8),
        Inches(4.4),
        Inches(5.0),
        [
            "Hash-chain receipts.",
            "Nudges + escalations logged.",
            "Distribute / approve / recap.",
            "Judges can falsify: refresh Audit after demo.",
        ],
        size=15,
        spacing=14,
    )
    footer(s, next_page(), total)

    # 14 Benchmark
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "AI benchmark (fixed set)", "EN · HI+EN · AR — local-ml engine. Known limits published.")
    metrics = [
        ("10/10", "Gold tasks hit\n(EN · HI-EN · AR)"),
        ("7/7", "Owner match\nwhen gold names one"),
        ("3/3", "UNCLEAR correct\nvague never invented"),
        ("0", "False owner\ninventions"),
        ("$0", "OpenAI on\ncritical path"),
    ]
    for i, (n, lab) in enumerate(metrics):
        left = Inches(0.4) + Inches(i * 2.55)
        card(s, left, Inches(1.55), Inches(2.4), Inches(2.4))
        textbox(s, left + Inches(0.1), Inches(1.7), Inches(2.2), Inches(0.7), n, size=28, bold=True, color=RED, align=PP_ALIGN.CENTER)
        textbox(s, left + Inches(0.1), Inches(2.5), Inches(2.2), Inches(1.2), lab, size=12, color=GRAY, align=PP_ALIGN.CENTER)
    bullets(
        s,
        Inches(0.6),
        Inches(4.2),
        Inches(12),
        Inches(2.4),
        [
            "TF-IDF + gazetteer NER + Dempster-Shafer fusion + XAI + verifier. LLM only if you opt into gray zone.",
            "Reproduce: PYTHONPATH=. python scripts/extract_benchmark.py · pytest · /api/ml/stats",
            "Limits we report: dialectal Arabic/Arabizi not claimed; soft corrections without “final decision”; LLM unscored.",
            "Honesty posture (local): small fixed set = regression baseline, not a production accuracy claim.",
        ],
        size=14,
        spacing=8,
    )
    footer(s, next_page(), total)

    # 15 Marketing / contact businesses
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Marketing: contact the businesses", "Lead with their story — then a 15-minute demo on their notes.")
    add_picture_safe(s, IMG / "ft_outreach.jpg", Inches(0.4), Inches(1.5), width=Inches(5.6))
    steps = [
        ("1. Story outbound", "LinkedIn / Slack / Discord: “We closed the call… then nothing moved.” Tag ops + PMs in Dubai / Bangalore / MENA."),
        ("2. Contact the buyer", "Ops lead · PM · founder (5–30 seats). Warm intros via mentors + agency partners who run client standups."),
        ("3. Show multilingual", "Upload their HI+EN or AR notes live. Owners appear. Slack #ft-* lights up."),
        ("4. Pilot metric", "Free 2 weeks. One number: % tasks done on time. Referral = 1 free month."),
    ]
    for i, (t, b) in enumerate(steps):
        top = Inches(1.5) + Inches(i * 1.25)
        card(s, Inches(6.3), top, Inches(6.5), Inches(1.15))
        textbox(s, Inches(6.5), top + Inches(0.12), Inches(6.1), Inches(0.35), t, size=14, bold=True, color=RED)
        textbox(s, Inches(6.5), top + Inches(0.48), Inches(6.1), Inches(0.55), b, size=12, color=WHITE)
    footer(s, next_page(), total)

    # 16 GTM flowchart
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Go-to-market flowchart", "Story → contact → demo → pilot → referral.")
    add_picture_safe(s, IMG / "flow_gtm_contact.png", Inches(0.35), Inches(1.35), width=Inches(12.5))
    footer(s, next_page(), total)

    # 17 Funnel + channels
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Funnel + channels", "Meet teams where they already work.")
    add_picture_safe(s, IMG / "flow_funnel.png", Inches(0.4), Inches(1.4), width=Inches(6.2))
    channels = [
        ("Slack communities", "Ops / Indie Hackers — weekly “action item autopsy.”"),
        ("LinkedIn", "15-sec clips: messy HI+EN notes → Slack owners. 3×/week."),
        ("Warm intros", "Hack mentors, alumni, agencies with client calls."),
        ("Pilot playbook", "One champion. Join 1 standup. Prove lift in 14 days."),
    ]
    for i, (t, b) in enumerate(channels):
        top = Inches(1.5) + Inches(i * 1.25)
        card(s, Inches(7.0), top, Inches(5.8), Inches(1.1))
        textbox(s, Inches(7.2), top + Inches(0.15), Inches(5.4), Inches(0.35), t, size=14, bold=True, color=RED)
        textbox(s, Inches(7.2), top + Inches(0.55), Inches(5.4), Inches(0.45), b, size=12, color=WHITE)
    footer(s, next_page(), total)

    # 18 Privacy
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Privacy first", "Upload-only. No silent bot in Zoom/Meet.")
    add_picture_safe(s, IMG / "flow_privacy.png", Inches(0.4), Inches(1.4), width=Inches(12.4))
    footer(s, next_page(), total)

    # 19 Revenue + who’s first
    s = prs.slides.add_slide(blank)
    add_bg(s)
    section_title(s, "Who pays · how we charge", "Startups first — multilingual teams feel the pain daily.")
    tiers = [
        ("Starter", "Free trial — prove the loop on real notes."),
        ("Team ~$8–12/seat", "Slack + nudges + audit + hash-chain."),
        ("Growth ~$18–25/seat", "Outreach helper + escalate rules."),
    ]
    for i, (t, b) in enumerate(tiers):
        left = Inches(0.5) + Inches(i * 4.2)
        card(s, left, Inches(1.6), Inches(4.0), Inches(1.8))
        textbox(s, left + Inches(0.25), Inches(1.85), Inches(3.5), Inches(0.4), t, size=16, bold=True, color=RED)
        textbox(s, left + Inches(0.25), Inches(2.4), Inches(3.5), Inches(0.7), b, size=13, color=WHITE)
    bullets(
        s,
        Inches(0.6),
        Inches(3.8),
        Inches(12),
        Inches(2.8),
        [
            "Buyers: ops / product leads at 5–30 person startups; agencies with client recordings they already trust.",
            "Why this order: fast cycles, loud pain, case studies → bigger seats. Local ML keeps COGS near zero.",
            "Pilot KPI: % tasks done on time. Privacy story unlocks legal-nervous buyers.",
        ],
        size=15,
        spacing=12,
    )
    footer(s, next_page(), total)

    # 20 Ask / close
    s = prs.slides.add_slide(blank)
    add_bg(s)
    accent_bar(s)
    add_picture_safe(s, IMG / "ui_admin.png", Inches(7.4), Inches(1.4), width=Inches(5.5))
    textbox(s, Inches(0.7), Inches(1.6), Inches(6.4), Inches(0.4), "THE ASK", size=14, bold=True, color=RED)
    textbox(s, Inches(0.7), Inches(2.1), Inches(6.4), Inches(1.4), "Make follow-up\nimpossible to forget.", size=32, bold=True, color=WHITE)
    bullets(
        s,
        Inches(0.7),
        Inches(3.8),
        Inches(6.4),
        Inches(2.4),
        [
            "Pilot 2 weeks with a multilingual team.",
            "Intros to ops / product leads.",
            "Judge the AI on local ML + published limits.",
            "Watch Upload → Admin → Audit → Slack.",
        ],
        size=16,
        spacing=10,
    )
    textbox(s, Inches(0.7), Inches(6.3), Inches(6.4), Inches(0.4), "FollowThrough  ·  multilingual  ·  local ML  ·  $0 OpenAI", size=14, bold=True, color=RED)
    footer(s, next_page(), total)

    prs.save(OUT)
    prs.save(DESKTOP)
    print(f"Saved: {OUT}")
    print(f"Saved: {DESKTOP}")

    # Best-effort PDF for /pitch submit
    try:
        import subprocess

        subprocess.run(
            ["osascript", "-e", f'tell application "Keynote" to quit'],
            check=False,
            capture_output=True,
        )
    except Exception:
        pass
    try:
        # LibreOffice if available
        import shutil
        import subprocess

        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(ROOT), str(OUT)],
                check=False,
                capture_output=True,
                timeout=120,
            )
            if PDF.exists():
                print(f"Saved: {PDF}")
    except Exception as e:
        print(f"PDF export skipped: {e}")


if __name__ == "__main__":
    build()
