#!/usr/bin/env python3
"""Edit FollowThrough_Redesign_v6.pptx copy with short, judge-friendly text.

Keeps layout/images; rewrites text boxes. Also writes a slim 12-slide speak deck.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent
SRC = Path.home() / "Downloads" / "FollowThrough_Redesign_v6.pptx"
OUT_DL = Path.home() / "Downloads" / "FollowThrough_Pitch.pptx"
OUT_REPO = ROOT / "FollowThrough_Pitch.pptx"
OUT_SLIM = Path.home() / "Downloads" / "FollowThrough_Pitch_Speak.pptx"
IMG = ROOT / "img"

BG = RGBColor(0x0A, 0x0A, 0x0A)
BG_CARD = RGBColor(0x16, 0x16, 0x16)
RED = RGBColor(0xE1, 0x06, 0x00)
WHITE = RGBColor(0xF5, 0xF5, 0xF5)
GRAY = RGBColor(0xA8, 0xA8, 0xA8)
MUTED = RGBColor(0x6E, 0x6E, 0x6E)
W, H = Inches(13.333), Inches(7.5)


def set_shape_text(shape, text: str) -> bool:
    if not shape.has_text_frame:
        return False
    tf = shape.text_frame
    # wipe paragraphs to one clean run
    for i, p in enumerate(tf.paragraphs):
        if i == 0:
            if p.runs:
                p.runs[0].text = text
                for r in p.runs[1:]:
                    r.text = ""
            else:
                run = p.add_run()
                run.text = text
        else:
            for r in p.runs:
                r.text = ""
    return True


def replace_contains(slide, mapping: list[tuple[str, str]]) -> int:
    """If shape text contains key (casefold), replace entire shape text with value."""
    n = 0
    for shape in slide.shapes:
        if not getattr(shape, "has_text_frame", False):
            continue
        raw = (shape.text or "").strip()
        if not raw:
            continue
        low = raw.casefold()
        for key, val in mapping:
            if key.casefold() in low:
                set_shape_text(shape, val)
                n += 1
                break
    return n


def edit_v6(path: Path) -> Path:
    prs = Presentation(str(path))
    slides = list(prs.slides)

    # Slide 1 — title
    replace_contains(
        slides[0],
        [
            ("Meetings in English", "Meetings end. Work should not.\nEN · AR · Hindi+EN · Russian+EN → owners in Slack."),
            ("HACK AFTER HOURS", "HACK AFTER HOURS · FUTURE OF WORK"),
            ("Upload → Split", "Upload → Approve → Slack"),
            ("No silent call", "Consent first · local AI · audio deleted · hash log"),
            ("FollowThrough", "FollowThrough"),
        ],
    )

    # Slide 2 — stories → who hurts
    replace_contains(
        slides[1],
        [
            ("Real stories", "Who feels this?"),
            ("Not abstract", "Clubs and startups — not big enterprise."),
            ("Dubai product", "Campus club"),
            ("Hindi + English in one room", "Fest meeting. Deck “someone’s job.” Friday = panic."),
            ("Agency client", "Small startup"),
            ("Arabic MSA + English", "Standup done. Slack quiet. Founder still chasing."),
            ("5-person startup", "School / uni team"),
            ("Everyone was", "Mixed languages. Names get lost in the notes."),
            ("The pattern", "The pattern"),
            ("Tools write transcripts", "Notes tools stop at the transcript. We close the loop."),
        ],
    )

    # Slide 3 — research
    replace_contains(
        slides[2],
        [
            ("What the research", "The problem in one line"),
            ("Unclear next steps", "People leave meetings unsure who owns what."),
            ("Long meeting", "Long meeting. Vague next steps."),
            ("Chat pile-up", "Chat piles up. Follow-up dies."),
            ("Board empty", "Board empty. No owners."),
            ("HBR", "No clear owner = work stalls."),
        ],
    )

    # Slide 4 — broken loop
    replace_contains(
        slides[3],
        [
            ("The broken loop", "Today’s broken loop"),
            ("Talk → forget", "Talk → forget → chase → more meetings"),
            ("Notes tools stop", "Notes stop at the transcript.\nWe find tasks → you approve → Slack reminds."),
            ("Busy meeting", "Busy meeting"),
            ("Lots of talk", "Lots of talk"),
            ("Notes or recording", "Notes / recording"),
            ("No clear owner", "No clear owner"),
            ("Tasks forgotten", "Tasks forgotten"),
            ("Deadline slips", "Deadline slips"),
            ("Blame + rework", "Blame + rework"),
            ("Another meeting", "Another meeting"),
        ],
    )

    # Slide 5 — numbers (replace bad stats)
    replace_contains(
        slides[4],
        [
            ("The numbers", "Real numbers (sourced)"),
            ("Easy to say", "Atlassian survey · 5,000 workers"),
            ("92%", "54%"),
            ("Workers want AI", "Leave meetings without clear next steps"),
            ("$130M", "72%"),
            ("Avg yearly cost", "Meetings often fail at goal clarity"),
            ("<50%", "78%"),
            ("Action items that", "Too many meetings to get work done"),
        ],
    )

    # Slide 6 — product
    replace_contains(
        slides[5],
        [
            ("The product", "The product"),
            ("Upload → Split by person", "Upload → approve → Slack"),
            ("Consent checkbox", "1. Consent\n2. Upload notes or audio\n3. AI finds tasks\n4. You approve\n5. Slack nudges\n\nNo silent join bot."),
        ],
    )

    # Slide 7 — multilingual
    replace_contains(
        slides[6],
        [
            ("Multilingual is the product", "Works in mixed-language rooms"),
            ("Dubai / MENA", "Same tool for clubs & startups across languages."),
            ("Multilingual by design", "One pipeline · four language styles"),
            ("English standups", "EN — standups & board prep"),
            ("Hindi–English", "HI+EN — common campus / Dubai mix"),
            ("Arabic MSA", "AR — Arabic + English lines"),
            ("EN\n", "Also RU+EN for bilingual clubs."),
        ],
    )

    # Slide 8 — local ML
    replace_contains(
        slides[7],
        [
            ("Works with local ML", "AI that stays on your machine"),
            ("Critical path never", "No paid AI bill on the main path."),
            ("Local ML — $0", "Local AI — simple & private"),
            ("Benchmark scores", "Won’t invent owners. You always approve."),
            ("TF-IDF", "Finds commitment lines"),
            ("Commitment classifier", "Scores “I’ll do X by Friday” talk."),
            ("NER + rules", "Names + deadlines"),
            ("Owners, deadlines", "Marks UNCLEAR when fuzzy."),
            ("Fusion + XAI", "Optional residual\n(not an F1 claim)"),
            ("Honest ablation", "No adapter ≥ full on corpus.\nUNCLEAR is the trust lever."),
            ("Optional LLM", "Optional cloud AI"),
            ("Gray zone only", "Off by default. Privacy first."),
        ],
    )

    # Slide 9 — why wins
    replace_contains(
        slides[8],
        [
            ("Why this wins AI", "Why judges care (AI / data)"),
            ("Deterministic engine", "We measure. We publish limits."),
            ("Why local ML wins", "Local beats “notes only” and “API every time”"),
            ("Notes-only tools", "Notes-only tools"),
            ("Transcripts. No owner", "Transcripts. Still chase people."),
            ("$0 AI · $∞", "Cheap notes · forgotten work"),
            ("Hosted LLM apps", "Hosted LLM apps"),
            ("Every extract = API", "Every extract = API bill + data leaves."),
            ("$ / meeting", "Cost + lock-in"),
            ("FollowThrough", "FollowThrough"),
            ("Local TF-IDF", "Local AI first. UNCLEAR > fake certainty."),
            ("$0 API · full control", "Private · offline · you approve"),
        ],
    )

    # Slide 10 — how it works
    replace_contains(
        slides[9],
        [
            ("How it works", "How it works"),
            ("Flowchart: talk", "Meeting → tasks → Slack → done"),
            ("FollowThrough loop", "Simple loop"),
            ("1. Meeting", "1. Meeting ends"),
            ("2. AI finds", "2. AI finds tasks"),
            ("3. Human approves", "3. You approve"),
            ("4. Slack & email", "4. Slack sends"),
            ("5. Nudge until", "5. Nudge until done"),
            ("Escalate if stuck", "Escalate if stuck · weekly recap"),
            ("Meeting ends", "Meeting ends"),
            ("AI extracts tasks", "AI finds tasks"),
            ("Human approves?", "You approve?"),
        ],
    )

    # Slide 11 — admin
    replace_contains(
        slides[10],
        [
            ("Admin view", "Admin view"),
            ("Accepted · done", "Who owns what — at a glance"),
            ("Totals at a glance", "Cards per person. Accept · Done · Remind.\nTimeline scores the team over time."),
        ],
    )

    # Slide 12 — audit
    replace_contains(
        slides[11],
        [
            ("Proper audit log", "Audit log"),
            ("Immutable trail", "Every step is logged"),
            ("Hash-chain receipts", "SHA-256 chain. Approve · send · nudge.\nSlack lane + local lane."),
        ],
    )

    # Slide 13 — benchmark
    replace_contains(
        slides[12],
        [
            ("AI benchmark", "AI results (honest)"),
            ("EN · HI+EN · AR", "Small tests · we say so. Threshold 0.75."),
            ("10/10", "~0.59"),
            ("Gold tasks hit", "Precision (corpus) — careful threshold"),
            ("7/7", "~0.96"),
            ("Owner match when", "Recall — we catch most gold tasks"),
            ("3/3", "1.00"),
            ("UNCLEAR correct", "Arabic M03 owner accuracy (fixed)"),
            ("0", "8"),
            ("False owner", "Extra held-out meetings (bank)"),
            ("$0", "0.28"),
            ("OpenAI on critical", "Invention rate — we still prefer UNCLEAR"),
        ],
    )

    # Slide 14 — marketing → clubs
    replace_contains(
        slides[13],
        [
            ("Marketing: contact", "Who we sell to first"),
            ("Lead with their story", "Clubs → campus teams → small startups"),
            ("1. Story outbound", "1. Campus clubs"),
            ("LinkedIn / Slack", "Fest / ACM / robotics — deck & site owners vanish."),
            ("2. Contact the buyer", "2. Show a 15-min demo"),
            ("Ops lead · PM", "Their messy notes → owners in Slack."),
            ("3. Show multilingual", "3. 2-week pilot"),
            ("Upload their HI+EN", "One metric: % tasks done in 7 days."),
            ("4. Pilot metric", "4. Then startups"),
            ("Free 2 weeks", "Same loop. Same metric. Referral next."),
        ],
    )

    # Slide 15 — GTM flowchart
    replace_contains(
        slides[14],
        [
            ("Go-to-market flowchart", "Go-to-market"),
            ("Story → contact", "Story → demo → pilot → measure"),
            ("Go-to-market: contact", "Sell to clubs & startups first"),
            ("Sell to startups", "Fast pain. Fast cycles. No big procurement."),
            ("Story", "Story"),
            ("“We closed the call", "“Meeting ended… nothing moved.”"),
            ("Contact", "Contact"),
            ("Ops / PM / founder", "Club lead · founder · mentor intro"),
            ("15-min demo", "15-min demo"),
            ("Their messy notes", "Their notes → Slack owners"),
            ("2-week pilot", "2-week pilot"),
            ("Metric: % tasks", "Metric: % done in 7 days"),
        ],
    )

    # Slide 16 — funnel
    replace_contains(
        slides[15],
        [
            ("Funnel + channels", "How we reach them"),
            ("Meet teams where", "Where clubs & founders already are"),
            ("Outreach funnel", "Simple plan"),
            ("Reach · LinkedIn", "Reach — campus Slack / Discord / LinkedIn"),
            ("Engage · Free demo", "Engage — free demo + waitlist"),
            ("Convert · Pilot", "Convert — 2-week pilots"),
            ("Grow · 50 paying", "Grow — paid seats after proof"),
            ("Slack communities", "Campus clubs"),
            ("Ops / Indie Hackers", "Weekly demo office hours."),
            ("LinkedIn", "LinkedIn / Discord"),
            ("15-sec clips", "Short clips: messy notes → owners."),
            ("Warm intros", "Warm intros"),
        ],
    )

    # Slide 17 — privacy
    replace_contains(
        slides[16],
        [
            ("Privacy first", "Privacy first"),
            ("Upload-only", "You upload. We don’t join the call."),
            ("We never join", "Built for people who fear silent recording"),
            ("No always-on bot", "No always-on bot"),
            ("You upload what", "You choose what to upload"),
            ("SHA-256 + hash", "SHA-256 hash log"),
            ("Prove file", "Prove the file. Delete audio after."),
            ("Companies worry", "Clubs & startups can demo with no Slack token — local outbox still works."),
        ],
    )

    # Slide 18 — pricing
    replace_contains(
        slides[17],
        [
            ("Who pays", "Who pays"),
            ("Startups first", "Clubs free pilot · startups paid seats"),
            ("Starter", "Pilot"),
            ("Free trial", "Free 2 weeks — prove the loop"),
            ("Team ~$8", "Team"),
            ("Slack + nudges", "Slack + nudges + audit"),
            ("Growth ~$18", "Growth"),
            ("Outreach helper", "Outreach helper + escalate"),
            ("Buyers: ops", "Buyers: club leads & startup founders (5–30 people)."),
        ],
    )

    # Slide 19 — ask
    replace_contains(
        slides[18],
        [
            ("Make follow-up", "Make follow-up hard to forget."),
            ("THE ASK", "THE ASK"),
            ("Pilot 2 weeks", "Pilot 2 weeks with a club or startup.\nWatch: upload → approve → Slack.\nJudge the AI on local, honest numbers."),
            ("FollowThrough · multilingual", "FollowThrough · local AI · multilingual · Slack"),
        ],
    )

    dest = OUT_DL
    prs.save(str(dest))
    shutil.copy2(dest, OUT_REPO)
    return dest


def _set_run(run, size=18, bold=False, color=WHITE):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = "Arial"


def tb(slide, l, t, w, h, text, size=18, bold=False, color=WHITE, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(l, t, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    _set_run(run, size=size, bold=bold, color=color)
    return box


def card(slide, l, t, w, h):
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, l, t, w, h)
    sh.fill.solid()
    sh.fill.fore_color.rgb = BG_CARD
    sh.line.color.rgb = RED
    sh.line.width = Pt(1.25)
    return sh


def build_speak_deck() -> Path:
    """Extra slim 10-slide deck for the live pitch (easy words)."""
    prs = Presentation()
    prs.slide_width = W
    prs.slide_height = H
    blank = prs.slide_layouts[6]

    def bg(s):
        sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, H)
        sh.fill.solid()
        sh.fill.fore_color.rgb = BG
        sh.line.fill.background()
        bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, Inches(0.08))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RED
        bar.line.fill.background()

    def foot(s, n, total=10):
        tb(s, Inches(0.5), Inches(7.05), Inches(9), Inches(0.3), "FollowThrough · Hack After Hours · Future of Work", size=11, color=MUTED)
        tb(s, Inches(11.2), Inches(7.05), Inches(1.5), Inches(0.3), f"{n}/{total}", size=11, color=MUTED, align=PP_ALIGN.RIGHT)

    # 1
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(2.2), Inches(12), Inches(1), "FollowThrough", size=54, bold=True)
    tb(s, Inches(0.7), Inches(3.4), Inches(11), Inches(0.6), "Meetings end. Work should not.", size=28, color=GRAY)
    tb(s, Inches(0.7), Inches(4.4), Inches(11), Inches(0.5), "Upload → Approve → Slack  ·  Local AI  ·  Clubs & startups", size=18, color=RED)
    foot(s, 1)

    # 2
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "The problem", size=36, bold=True)
    tb(s, Inches(0.7), Inches(1.4), Inches(12), Inches(1.2), "Notes tools stop at the transcript.\nOwners get lost. Work dies in Slack.", size=24, color=GRAY)
    for i, (a, b) in enumerate(
        [
            ("Meeting", "Lots of talk"),
            ("Notes", "No clear owner"),
            ("Chase", "More meetings"),
        ]
    ):
        left = Inches(0.7) + Inches(i * 4.1)
        card(s, left, Inches(3.2), Inches(3.8), Inches(2.2))
        tb(s, left + Inches(0.25), Inches(3.5), Inches(3.3), Inches(0.5), a, size=22, bold=True, color=RED)
        tb(s, left + Inches(0.25), Inches(4.2), Inches(3.3), Inches(0.8), b, size=18, color=WHITE)
    foot(s, 2)

    # 3
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "Who it’s for", size=36, bold=True)
    items = [
        ("Student clubs", "College · university · school"),
        ("Campus teams", "Fest · green campus · chapters"),
        ("Small startups", "About 5–30 people"),
    ]
    for i, (t, b) in enumerate(items):
        top = Inches(1.6) + Inches(i * 1.6)
        card(s, Inches(0.7), top, Inches(12), Inches(1.4))
        tb(s, Inches(1.0), top + Inches(0.25), Inches(11), Inches(0.45), t, size=24, bold=True, color=RED)
        tb(s, Inches(1.0), top + Inches(0.75), Inches(11), Inches(0.4), b, size=18, color=WHITE)
    foot(s, 3)

    # 4
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "Why it matters", size=36, bold=True)
    tb(s, Inches(0.7), Inches(1.5), Inches(12), Inches(0.5), "Atlassian (2024) · 5,000 workers", size=16, color=MUTED)
    for i, (n, lab) in enumerate(
        [("54%", "Leave meetings\nwithout clear owners"), ("72%", "Meetings often fail\nat goal clarity"), ("78%", "Too many meetings\nto get work done")]
    ):
        left = Inches(0.7) + Inches(i * 4.1)
        card(s, left, Inches(2.4), Inches(3.8), Inches(3.5))
        tb(s, left + Inches(0.2), Inches(2.8), Inches(3.4), Inches(1), n, size=48, bold=True, color=RED, align=PP_ALIGN.CENTER)
        tb(s, left + Inches(0.2), Inches(4.2), Inches(3.4), Inches(1.2), lab, size=18, color=WHITE, align=PP_ALIGN.CENTER)
    foot(s, 4)

    # 5 product
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "What we built", size=36, bold=True)
    steps = ["1 Upload", "2 AI finds tasks", "3 You approve", "4 Slack nudges", "5 Work done"]
    for i, lab in enumerate(steps):
        left = Inches(0.5) + Inches(i * 2.55)
        card(s, left, Inches(2.2), Inches(2.4), Inches(2.0))
        tb(s, left + Inches(0.1), Inches(2.7), Inches(2.2), Inches(1.0), lab, size=18, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    tb(s, Inches(0.7), Inches(4.8), Inches(12), Inches(1.2), "Languages: English · Arabic · Hindi+English · Russian+English\nConsent first. Audio deleted after upload. No silent call bot.", size=18, color=GRAY)
    foot(s, 5)

    # 6 AI simple
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "The AI — in plain words", size=36, bold=True)
    cards = [
        ("Finds promises", "“I’ll send the deck by Friday.”"),
        ("Won’t invent", "If unclear → leave blank."),
        ("Stays local", "Runs on your machine."),
        ("You decide", "Human approve before Slack."),
    ]
    for i, (t, b) in enumerate(cards):
        col, row = i % 2, i // 2
        left = Inches(0.7) + Inches(col * 6.2)
        top = Inches(1.6) + Inches(row * 2.4)
        card(s, left, top, Inches(5.9), Inches(2.1))
        tb(s, left + Inches(0.3), top + Inches(0.35), Inches(5.3), Inches(0.5), t, size=22, bold=True, color=RED)
        tb(s, left + Inches(0.3), top + Inches(1.0), Inches(5.3), Inches(0.7), b, size=18, color=WHITE)
    foot(s, 6)

    # 7 results
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "What we measured", size=36, bold=True)
    tb(s, Inches(0.7), Inches(1.3), Inches(12), Inches(0.4), "Small tests — we say that out loud.", size=16, color=MUTED)
    stats = [
        ("0.75", "Score cutoff we ship\n(better precision)"),
        ("1.00", "Arabic owner accuracy\non M03 after fix"),
        ("8", "Extra held-out meetings\nin the test bank"),
        ("165", "Automated tests\nin CI"),
    ]
    for i, (n, lab) in enumerate(stats):
        left = Inches(0.5) + Inches(i * 3.2)
        card(s, left, Inches(2.2), Inches(3.0), Inches(3.6))
        tb(s, left + Inches(0.15), Inches(2.6), Inches(2.7), Inches(0.9), n, size=36, bold=True, color=RED, align=PP_ALIGN.CENTER)
        tb(s, left + Inches(0.15), Inches(3.7), Inches(2.7), Inches(1.6), lab, size=15, color=WHITE, align=PP_ALIGN.CENTER)
    foot(s, 7)

    # 8 trust
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "Trust", size=36, bold=True)
    for i, line in enumerate(
        [
            "Consent before upload",
            "Audio deleted after ingest",
            "SHA-256 audit chain",
            "No Slack token? Local outbox still works",
        ]
    ):
        top = Inches(1.7) + Inches(i * 1.15)
        card(s, Inches(0.7), top, Inches(12), Inches(1.0))
        tb(s, Inches(1.1), top + Inches(0.28), Inches(11), Inches(0.5), line, size=22, bold=True, color=WHITE)
    foot(s, 8)

    # 9 GTM
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(0.5), Inches(12), Inches(0.6), "Next 90 days", size=36, bold=True)
    steps = [
        ("1", "Demo 3 clubs", "≥2 book a call"),
        ("2", "2-week pilot", "Approve < 3 min"),
        ("3", "Measure", "% done in 7 days"),
        ("4", "Startup pilot", "Same metric"),
        ("5", "Publish proof", "Only real delta"),
    ]
    for i, (n, t, m) in enumerate(steps):
        left = Inches(0.4) + Inches(i * 2.55)
        card(s, left, Inches(2.0), Inches(2.4), Inches(3.8))
        tb(s, left + Inches(0.1), Inches(2.3), Inches(2.2), Inches(0.6), n, size=28, bold=True, color=RED, align=PP_ALIGN.CENTER)
        tb(s, left + Inches(0.1), Inches(3.1), Inches(2.2), Inches(1.0), t, size=16, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        tb(s, left + Inches(0.1), Inches(4.3), Inches(2.2), Inches(1.0), m, size=14, color=GRAY, align=PP_ALIGN.CENTER)
    foot(s, 9)

    # 10 ask
    s = prs.slides.add_slide(blank)
    bg(s)
    tb(s, Inches(0.7), Inches(2.0), Inches(12), Inches(0.8), "The ask", size=28, bold=True, color=RED)
    tb(s, Inches(0.7), Inches(2.9), Inches(12), Inches(1.5), "Pilot 2 weeks with a club or startup.\nWatch upload → approve → Slack.", size=28, bold=True, color=WHITE)
    tb(s, Inches(0.7), Inches(5.0), Inches(12), Inches(0.6), "FollowThrough · local AI · multilingual · Slack", size=18, color=GRAY)
    foot(s, 10)

    prs.save(str(OUT_SLIM))
    return OUT_SLIM


def main():
    if not SRC.exists():
        raise SystemExit(f"Missing {SRC}")
    edited = edit_v6(SRC)
    slim = build_speak_deck()
    print("edited", edited)
    print("repo copy", OUT_REPO)
    print("speak deck", slim)
    print("flow md", ROOT / "PITCH_FLOW.md")


if __name__ == "__main__":
    main()
