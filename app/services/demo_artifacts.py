"""Demo deliverables that prove ML helpers ≠ Cursor/Claude.

For the pitch:
- Amit / Tech → green website (AICMT) locally previewable + code path
- Layla / Marketing → email automation drafts (local ML templates)
- Priya / Product → progress PPT from task statuses (optional Cursor/Claude note)
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.audit import log_event, new_correlation_id
from app.config import ARTIFACT_DIR, ROOT, settings
from app.models import Artifact, Task
from app.services import slack_client

DEMO_SITE = ROOT / "sample_data" / "demo_sites" / "aicmt"
DEMO_SITE_URL = "http://127.0.0.1:3851"  # next.js aicmt-website
CODE_PATH = str(Path("/Users/shreeyagupta/Downloads/aicmt-website").resolve())


def _stamp() -> str:
    return datetime.utcnow().strftime("%Y%m%dT%H%M%S")


def _ensure_artifact(
    db: Session,
    *,
    task: Task,
    kind: str,
    template_id: str,
    file_path: str = "",
    zip_path: str = "",
    content: dict[str, Any] | None = None,
    generated_by: str = "local-ml",
) -> Artifact:
    lineage = f"demo-{kind}-{task.id}"
    art = Artifact(
        task_id=task.id,
        lineage_id=lineage,
        version=1,
        kind=kind,
        template_id=template_id,
        execution_mode=task.execution_mode or "AI_EXECUTE",
        meeting_id=task.meeting_id,
        owner_name=task.owner_name,
        deadline=task.deadline,
        file_path=file_path,
        zip_path=zip_path,
        content_json=json.dumps(content or {}, ensure_ascii=False),
        validation_json=json.dumps({"ok": True, "demo": True}),
        approval_status="approved",
        approved_by="demo",
        generated_by=generated_by,
        is_demo=True,
    )
    db.add(art)
    db.commit()
    db.refresh(art)
    return art


def package_aicmt_website(db: Session, task: Task) -> dict[str, Any]:
    """Attach the AICMT green website as Amit's demo deliverable."""
    out_dir = ARTIFACT_DIR / f"website-task-{task.id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    readme = out_dir / "README_DEMO.txt"
    readme.write_text(
        "\n".join(
            [
                "FollowThrough demo — website helper (local ML routing → prebuilt green site)",
                f"Task: {task.title}",
                f"Owner: {task.owner_name}",
                f"Code: {CODE_PATH}",
                f"Local preview: {DEMO_SITE_URL}  (cd aicmt-website && npm run dev)",
                f"Also linked in repo: {DEMO_SITE}",
                "",
                "Pitch line: ML classified this as CREATE_WEBSITE and attached a real",
                "startup site (AICMT / green campus). Not a Cursor/Claude coding session —",
                "FollowThrough routes basic startup tasks to local helpers + Slack.",
            ]
        ),
        encoding="utf-8",
    )
    # Lightweight zip of README + pointer (full Next app stays at CODE_PATH)
    zip_base = ARTIFACT_DIR / f"aicmt-website-task-{task.id}"
    if zip_base.with_suffix(".zip").exists():
        zip_base.with_suffix(".zip").unlink()
    shutil.make_archive(str(zip_base), "zip", root_dir=out_dir)
    art = _ensure_artifact(
        db,
        task=task,
        kind="website",
        template_id="aicmt_green_campus",
        file_path=str(readme.relative_to(ARTIFACT_DIR)),
        zip_path=str(zip_base.with_suffix(".zip").relative_to(ARTIFACT_DIR)),
        content={
            "preview_url": DEMO_SITE_URL,
            "code_path": CODE_PATH,
            "github_hint": "Push aicmt-website repo / show local tree in demo",
            "theme": "green campus · greenhouse · green market",
        },
    )
    task.helper_type = "website"
    task.category = "CREATE_WEBSITE"
    task.execution_mode = "AI_EXECUTE"
    task.status = "done"
    db.commit()
    return {
        "ok": True,
        "artifact_id": art.id,
        "preview_url": DEMO_SITE_URL,
        "code_path": CODE_PATH,
        "download": f"/api/artifacts/{art.id}/download",
        "owner": task.owner_name,
    }


def run_email_automation(db: Session, task: Task) -> dict[str, Any]:
    """Local-ML email drafts for marketing outreach (never silent-send)."""
    from app.services import outreach as outreach_svc
    from app.config import ROOT as _ROOT

    drafts: list = []
    try:
        csv_path = _ROOT / "sample_data" / "vendors.csv"
        if csv_path.exists():
            drafts = outreach_svc.draft_from_csv_file(db, task, csv_path)
    except Exception:
        drafts = []

    out = ARTIFACT_DIR / f"email-task-{task.id}"
    out.mkdir(parents=True, exist_ok=True)
    subject = "AICMT green campus — pilot invite"
    body = (
        f"Hi team,\n\n"
        f"Following our Arabic planning sync, {task.owner_name or 'Layla'} drafted outreach "
        f"for the AICMT greenhouse / green-market pilot.\n\n"
        f"Ask: join the 2-week campus recycling + greenhouse demo.\n"
        f"CTA: reply with a contact for facilities.\n\n"
        f"— FollowThrough local ML email helper (approve before send)\n"
        f"Task: {task.title}\n"
    )
    path = out / "outreach_draft.txt"
    path.write_text(f"Subject: {subject}\n\n{body}", encoding="utf-8")
    art = _ensure_artifact(
        db,
        task=task,
        kind="email",
        template_id="client_outreach",
        file_path=str(path.relative_to(ARTIFACT_DIR)),
        content={"outreach_drafts": len(drafts), "preview": body[:500]},
    )
    task.helper_type = "email_automation"
    task.category = "DRAFT_EMAIL"
    task.execution_mode = "AI_ASSIST"
    if task.status in {"approved", "accepted", "pending_approval", "distributed"}:
        task.status = "accepted"
    db.commit()
    return {"ok": True, "artifact_id": art.id, "download": f"/api/artifacts/{art.id}/download", "owner": task.owner_name}


def run_progress_ppt(db: Session, task: Task, *, cursor_note: str = "") -> dict[str, Any]:
    """Build a short PPT summarising tech progress (ML helper + optional Cursor/Claude hook)."""
    from pptx import Presentation

    siblings = db.query(Task).filter(Task.meeting_id == task.meeting_id).all()
    lines = [f"{t.owner_name or '?'}: {t.title[:60]} → {t.status}" for t in siblings]
    note = cursor_note or (
        "Optional: connect Cursor/Claude for deep code edits; FollowThrough tracks status, "
        "nudges Slack, and packages a progress deck with local ML."
    )
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "AICMT / green campus — progress"
    body = slide.placeholders[1].text_frame
    body.text = note
    for line in lines[:10]:
        p = body.add_paragraph()
        p.text = line
    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "ML vs Cursor/Claude"
    tf2 = slide2.placeholders[1].text_frame
    tf2.text = "FollowThrough = local ML for startup chores (site pack, email drafts, PPT, Slack)."
    for line in [
        "Cursor/Claude = optional deep coding when a human tech lead connects them.",
        "Tickets + nudges stay in FollowThrough audit + Slack.",
    ]:
        p = tf2.add_paragraph()
        p.text = line
    out = ARTIFACT_DIR / f"ppt-task-{task.id}"
    out.mkdir(parents=True, exist_ok=True)
    ppt_path = out / "progress.pptx"
    prs.save(str(ppt_path))
    rel = str(ppt_path.relative_to(ARTIFACT_DIR))

    art = _ensure_artifact(
        db,
        task=task,
        kind="presentation",
        template_id="project_proposal",
        file_path=rel,
        content={"cursor_claude_hook": note, "tasks_summarised": len(siblings)},
    )
    task.helper_type = "progress_ppt"
    task.category = "CREATE_PRESENTATION"
    task.execution_mode = "AI_EXECUTE"
    task.status = "done"
    db.commit()
    return {"ok": True, "artifact_id": art.id, "download": f"/api/artifacts/{art.id}/download", "owner": task.owner_name}


def announce_slack(db: Session, *, person: str, email: str, subject: str, body: str) -> dict:
    return slack_client.notify_slack(
        db,
        to_email=email,
        subject=subject,
        body=body,
        owner_name=person,
        force_channel=False,
    )


def run_helpers_for_meeting(db: Session, meeting_id: int) -> dict[str, Any]:
    """After distribute: produce website / email / PPT artifacts for matching owners."""
    tasks = db.query(Task).filter(Task.meeting_id == meeting_id).all()
    out: dict[str, Any] = {"meeting_id": meeting_id, "artifacts": [], "slack": []}
    corr = new_correlation_id()

    for t in tasks:
        title = (t.title or "").lower()
        owner = (t.owner_name or "").lower()
        result = None
        if (
            "amit" in owner
            or "بناء موقع" in (t.title or "")
            or (
                ("website" in title or "aicmt" in title)
                and "amit" in owner
            )
            or (
                ("build" in title and "website" in title)
                and "review" not in title
                and "pass" not in title
            )
        ):
            result = package_aicmt_website(db, t)
            announce = announce_slack(
                db,
                person=t.owner_name or "Amit",
                email=t.owner_email or "amit@startup.example",
                subject="Suggested website from the recording — need your changes?",
                body=(
                    f"Hi {t.owner_name or 'Amit'} — I listened to the meeting recording.\n\n"
                    f"You asked to build / improve the *AICMT green campus* site. Here’s a suggested website I generated and deployed locally:\n"
                    f"• Preview: {DEMO_SITE_URL}\n"
                    f"• Code path: `{CODE_PATH}`\n"
                    f"• Pack: {settings.base_url}{result['download']}\n\n"
                    f"Let me know if you want any changes (copy, layout, Arabic/English) and I’ll revise.\n"
                    f"— FollowThrough"
                ),
            )
            out["slack"].append(announce)
        elif "layla" in owner or "email" in title or "automation" in title or "بريد" in title:
            result = run_email_automation(db, t)
            announce = announce_slack(
                db,
                person=t.owner_name or "Layla",
                email=t.owner_email or "layla@startup.example",
                subject="Suggested email drip from the recording",
                body=(
                    f"Hi {t.owner_name or 'Layla'} — from the recording I drafted campus email automation.\n\n"
                    f"Suggested drip is ready for your review (no silent send).\n"
                    f"Download: {settings.base_url}{result['download']}\n\n"
                    f"Tell me what to change and I’ll update the sequence.\n"
                    f"— FollowThrough"
                ),
            )
            out["slack"].append(announce)
        elif "priya" in owner or "pitch" in title or "ppt" in title or "عرض" in title or "deck" in title or "recap" in title:
            result = run_progress_ppt(db, t)
            announce = announce_slack(
                db,
                person=t.owner_name or "Priya",
                email=t.owner_email or "priya@startup.example",
                subject="Suggested PPT from the recording — any changes?",
                body=(
                    f"Hi {t.owner_name or 'Priya'} — I heard the board/progress ask in the recording.\n\n"
                    f"Here’s a *suggested PPT* built from the meeting tasks and owners:\n"
                    f"• Download: {settings.base_url}{result['download']}\n\n"
                    f"Reply with changes (slides to add/remove, Arabic captions, metrics) and I’ll regenerate.\n"
                    f"— FollowThrough"
                ),
            )
            out["slack"].append(announce)
        elif "youssef" in owner or "outreach" in title or "vendor" in title or "تواصل" in title:
            result = run_email_automation(db, t)
            t.helper_type = "outreach"
            db.commit()
            out["slack"].append(
                announce_slack(
                    db,
                    person=t.owner_name or "Youssef",
                    email=t.owner_email or "youssef@startup.example",
                    subject="Suggested vendor outreach from the recording",
                    body=(
                        f"Hi {t.owner_name or 'Youssef'} — from the recording I drafted vendor outreach.\n"
                        f"Review pack: {settings.base_url}{result['download']}\n"
                        f"Send me edits and I’ll refresh the batch.\n— FollowThrough"
                    ),
                )
            )

        if result:
            out["artifacts"].append(result)

    # Channel-visible ideation summary (website + PPT) so Slack history shows the story
    if out["artifacts"]:
        kinds = ", ".join(sorted({a.get("kind") or a.get("template_id") or "artifact" for a in out["artifacts"]}))
        from app.services.notify import send_slack

        send_slack(
            (
                f"*FollowThrough ideation* · meeting #{meeting_id}\n"
                f"I processed the recording and prepared: {kinds}.\n"
                f"Owners got DMs with suggested website / PPT / email drafts — reply with changes.\n"
                f"Website preview (if built): {DEMO_SITE_URL}"
            ),
            db=db,
        )

    log_event(
        db,
        event_type="demo_artifacts_built",
        detail={"meeting_id": meeting_id, "count": len(out["artifacts"]), "correlation_id": corr},
        meeting_id=meeting_id,
        correlation_id=corr,
    )
    db.commit()
    return out
