#!/usr/bin/env python3
"""Light edit of FollowThrough_Redesign_v6.pptx.

Keeps every picture, flowchart, and layout. Only refreshes numbers,
market strategy, and next steps — plus tiny multilingual / honesty tweaks.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pptx import Presentation

SRC = Path.home() / "Downloads" / "FollowThrough_Redesign_v6.pptx"
OUT_PPTX = Path.home() / "Downloads" / "FollowThrough_Pitch.pptx"
OUT_REPO = Path(__file__).resolve().parent / "FollowThrough_Pitch.pptx"
OUT_DESKTOP_PPTX = Path.home() / "Desktop" / "FollowThrough_Pitch.pptx"


def set_shape_text(shape, text: str) -> None:
    """Replace text but keep paragraph/run structure for multi-line boxes."""
    tf = shape.text_frame
    lines = text.split("\n")
    paras = list(tf.paragraphs)
    for i, p in enumerate(paras):
        line = lines[i] if i < len(lines) else ""
        if p.runs:
            p.runs[0].text = line
            for r in p.runs[1:]:
                r.text = ""
        elif line:
            p.add_run().text = line
    # if more lines than paragraphs, append (rare)
    for i in range(len(paras), len(lines)):
        p = tf.add_paragraph()
        p.add_run().text = lines[i]


def replace_exact_or_contains(slide, pairs: list[tuple[str, str]], *, exact: bool = False) -> int:
    n = 0
    for shape in slide.shapes:
        if not getattr(shape, "has_text_frame", False):
            continue
        raw = (shape.text or "").strip()
        if not raw:
            continue
        for key, val in pairs:
            hit = raw == key if exact else key.casefold() in raw.casefold()
            if hit:
                set_shape_text(shape, val)
                n += 1
                break
    return n


def main() -> None:
    if not SRC.exists():
        raise SystemExit(f"missing source: {SRC}")

    shutil.copy2(SRC, OUT_PPTX)
    prs = Presentation(str(OUT_PPTX))
    s = list(prs.slides)

    # --- Slide 1: tiny tagline refresh (keep structure) ---
    replace_exact_or_contains(
        s[0],
        [
            (
                "Meetings in English",
                "Meetings in English, Hindi+English, Arabic, Russian+EN →\nnamed owners in Slack. Local ML. $0 OpenAI.",
            ),
            (
                "Upload → Split",
                "Upload → Approve → Slack · Admin · Audit",
            ),
            (
                "No silent call",
                "No silent call bot · consent · SHA-256 hash chain",
            ),
        ],
    )

    # --- Slide 2: keep stories; nudge market to clubs + startups ---
    replace_exact_or_contains(
        s[1],
        [
            ("Not abstract", "Clubs & startups — ops / PMs / founders say this daily."),
            ("Dubai product", "Campus club fest / ACM"),
            (
                "Hindi + English in one room",
                "Hindi + English in one room. Notes in English. Owner names get lost. Friday — pitch deck still “someone’s job.”",
            ),
            ("Agency client", "Early startup standup"),
            (
                "Arabic MSA + English",
                "Arabic MSA + English. Recap goes out. Vendors never contacted. Founder asks “what happened?”",
            ),
            ("5-person startup", "School / uni team"),
            (
                "Everyone was",
                "Everyone was “in the meeting.” Nobody was DRI. Slack scrolls. Work dies quietly.",
            ),
            (
                "Tools write transcripts",
                "Tools write transcripts. Humans still chase. Clubs & startups pay the tax twice.",
            ),
        ],
    )

    # --- Slide 5: update sourced market numbers (same 3-card layout) ---
    replace_exact_or_contains(
        s[4],
        [
            ("The numbers", "The numbers"),
            ("Easy to say", "Sourced. Hard to ignore. (Atlassian Workplace Woes · Meetings)"),
            ("92%", "54%"),
            (
                "Workers want AI help",
                "Leave meetings without clear next steps / owners (Atlassian)",
            ),
            ("$130M", "72%"),
            (
                "Avg yearly cost",
                "Meetings often fail at goal clarity (Atlassian)",
            ),
            ("<50%", "78%"),
            (
                "Action items that get done",
                "Meeting overload blocks real work (Atlassian)",
            ),
        ],
    )

    # --- Slide 7: add RU+EN without killing the 3-column diagram ---
    replace_exact_or_contains(
        s[6],
        [
            (
                "Dubai / MENA",
                "Clubs & startups don’t meet in one language.",
            ),
            (
                "One local ML pipeline",
                "One local ML pipeline · EN · HI+EN · AR · RU+EN",
            ),
            (
                "Arabic MSA sample",
                "Arabic MSA sample with UNCLEAR when talk is fuzzy — honest limits. Also RU+EN fixtures.",
            ),
        ],
    )

    # --- Slide 8: drop SafeO name; optional residual honesty ---
    replace_exact_or_contains(
        s[7],
        [
            (
                "SafeO-style",
                "Evidence fusion + explainability on every task.",
            ),
            (
                "Optional LLM",
                "Optional residual",
            ),
            (
                "Gray zone only. Default = skip",
                "Gray-zone residual optional. Not a corpus F1 claim. Default path = local ML.",
            ),
        ],
    )

    # --- Slide 9: tiny honesty ---
    replace_exact_or_contains(
        s[8],
        [
            (
                "Local TF-IDF + NER first",
                "Local TF-IDF + NER first.\nUNCLEAR > fake certainty.\nResidual optional (ablation: no win on F1).",
            ),
        ],
    )

    # --- Slide 13: NEW AI numbers (keep 5-stat layout + footer) ---
    replace_exact_or_contains(
        s[12],
        [
            ("AI benchmark", "AI results (honest · small sample)"),
            (
                "EN · HI+EN · AR — local-ml",
                "EN · HI+EN · AR · RU+EN — threshold 0.75. Limits published.",
            ),
            ("10/10", "~0.59"),
            ("Gold tasks hit", "Precision (corpus)\ncareful threshold"),
            ("7/7", "~0.96"),
            ("Owner match", "Recall — catch\nmost gold tasks"),
            ("3/3", "1.00"),
            ("UNCLEAR correct", "Arabic M03 owner\naccuracy (fixed)"),
            ("False owner", "Extra held-out\nmeetings (bank)"),
            ("OpenAI on", "Invention rate\n(prefer UNCLEAR)"),
        ],
    )
    # Fix the two numeric cells that were "0" and "$0" by position
    for shape in s[12].shapes:
        if not getattr(shape, "has_text_frame", False):
            continue
        t = (shape.text or "").strip()
        if t == "0":
            set_shape_text(shape, "8")
        elif t == "$0":
            set_shape_text(shape, "0.28")
        elif t.startswith("TF-IDF + gazetteer"):
            set_shape_text(
                shape,
                "Local: TF-IDF + optional residual + UNCLEAR + SHA-256 hash log.\n"
                "Reproduce: PYTHONPATH=. python scripts/judge_eval.py · pytest · /api/ml/stats\n"
                "Ablation: no adapter ≥ full on corpus — residual is optional. UNCLEAR is the trust lever.\n"
                "Small fixed set = regression baseline, not a production accuracy claim.",
            )

    # --- Slide 14: market strategy more explicit (keep outreach picture) ---
    replace_exact_or_contains(
        s[13],
        [
            ("Marketing: contact", "Market strategy: clubs → startups"),
            (
                "Lead with their story",
                "Explicit order: campus clubs first, then early startups (5–30).",
            ),
            ("1. Story outbound", "1. Clubs first"),
            (
                "LinkedIn / Slack / Discord",
                "Fest / ACM / robotics / school clubs. Pain is loud; cycles are fast. No procurement.",
            ),
            ("2. Contact the buyer", "2. Then startups"),
            (
                "Ops lead · PM · founder",
                "Ops / PM / founder (5–30 seats). Same demo: their notes → owners in Slack.",
            ),
            ("3. Show multilingual", "3. Live multilingual demo"),
            (
                "Upload their HI+EN or AR",
                "Upload HI+EN / AR / RU+EN notes live. Owners appear. Slack #ft-* lights up.",
            ),
            ("4. Pilot metric", "4. Pilot metric (explicit)"),
            (
                "Free 2 weeks",
                "Free 2 weeks. One number: % tasks done ≤7 days vs baseline. Referral = 1 free month.",
            ),
        ],
    )

    # --- Slide 15: GTM flowchart labels — more explicit ---
    replace_exact_or_contains(
        s[14],
        [
            (
                "Sell to startups",
                "Sell to clubs first, then startups (5–30) — loud pain, fast cycles",
            ),
            (
                "“We closed the call… then nothing moved.” Real ops pain.",
                "Club / startup pain: “We closed the call… then nothing moved.”",
            ),
            (
                "Ops / PM / founder — LinkedIn + Slack communities + warm intros.",
                "Campus clubs → founders. LinkedIn + Slack + warm intros.",
            ),
            (
                "Their messy notes → owners in Slack (#ft-priya…).",
                "Their notes → approve → Slack (#ft-*). 15 minutes.",
            ),
            (
                "Metric: % tasks done on time. Then referral.",
                "Metric: % done ≤7 days. Then one startup pilot.",
            ),
        ],
    )

    # --- Slide 16: funnel — club-first numbers ---
    replace_exact_or_contains(
        s[15],
        [
            ("Outreach funnel", "Club → startup funnel (explicit Year 1)"),
            (
                "Reach  ·  LinkedIn + Slack communities  ·  5,000 people",
                "Reach  ·  campus clubs + Slack/LinkedIn  ·  5,000 people",
            ),
            (
                "Engage  ·  Free demo + waitlist  ·  500 signups",
                "Engage  ·  15-min club demos + waitlist  ·  500 signups",
            ),
            (
                "Convert  ·  Pilot with 20 teams  ·  40% close",
                "Convert  ·  2-week pilots (clubs then startups)  ·  20 teams",
            ),
            (
                "Grow  ·  50 paying teams  ·  Year 1",
                "Grow  ·  50 paying seats / teams  ·  Year 1",
            ),
            (
                "Ops / Indie Hackers — weekly “action item autopsy.”",
                "Campus Discord / Slack + Indie Hackers — weekly autopsy.",
            ),
            (
                "15-sec clips: messy HI+EN notes → Slack owners. 3×/week.",
                "15-sec clips: messy club notes → Slack owners. 3×/week.",
            ),
            (
                "Hack mentors, alumni, agencies with client calls.",
                "Hack mentors, alumni, club faculty advisors.",
            ),
            (
                "One champion. Join 1 standup. Prove lift in 14 days.",
                "One champion. 1 meeting. Prove % done ≤7 days in 14 days.",
            ),
        ],
    )

    # --- Slide 18: who pays — clubs free pilot, startups seats ---
    replace_exact_or_contains(
        s[17],
        [
            (
                "Startups first — multilingual",
                "Clubs pilot free → startups pay seats. Multilingual pain daily.",
            ),
            ("Starter", "Club pilot"),
            (
                "Free trial — prove the loop on real notes.",
                "Free 2 weeks — prove upload → approve → Slack on real notes.",
            ),
            ("Team ~$8–12/seat", "Startup Team ~$8–12/seat"),
            ("Growth ~$18–25/seat", "Startup Growth ~$18–25/seat"),
            (
                "Buyers: ops / product leads",
                "Buyers: club leads & faculty advisors first; then ops/PMs at 5–30 person startups.\n"
                "Why this order: campus cycles are fast, pain is loud, case studies travel to startups.",
            ),
        ],
    )

    # --- Slide 19: next steps more explicit (90-day) ---
    replace_exact_or_contains(
        s[18],
        [
            (
                "Pilot 2 weeks with a multilingual team",
                "Next 90 days (explicit):\n"
                "1) Demo 3 campus clubs → ≥2 pilot calls\n"
                "2) 2-week club pilot → approve < 3 min\n"
                "3) Measure % tasks done ≤7 days\n"
                "4) One startup pilot → same metric\n"
                "Watch: Upload → Admin → Audit → Slack.",
            ),
            (
                "FollowThrough  ·  multilingual",
                "FollowThrough  ·  multilingual  ·  local ML  ·  $0 OpenAI",
            ),
        ],
    )

    prs.save(str(OUT_PPTX))
    shutil.copy2(OUT_PPTX, OUT_REPO)
    shutil.copy2(OUT_PPTX, OUT_DESKTOP_PPTX)

    # sanity: every slide still has pictures if original did
    src_prs = Presentation(str(SRC))
    out_prs = Presentation(str(OUT_PPTX))
    for i, (a, b) in enumerate(zip(src_prs.slides, out_prs.slides)):
        ap = sum(1 for sh in a.shapes if "PICTURE" in str(sh.shape_type))
        bp = sum(1 for sh in b.shapes if "PICTURE" in str(sh.shape_type))
        at = sum(1 for sh in a.shapes if getattr(sh, "has_text_frame", False) and (sh.text or "").strip())
        bt = sum(1 for sh in b.shapes if getattr(sh, "has_text_frame", False) and (sh.text or "").strip())
        if ap != bp or bt == 0:
            print(f"WARN slide {i+1}: pics {ap}->{bp} texts {at}->{bt}")
        else:
            print(f"ok slide {i+1}: pics={bp} texts={bt}")
    print("wrote", OUT_PPTX)
    print("wrote", OUT_DESKTOP_PPTX)


if __name__ == "__main__":
    main()
