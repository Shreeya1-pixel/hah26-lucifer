from __future__ import annotations

import json
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.audit import log_event, new_correlation_id
from app.config import ROOT, UPLOAD_DIR, settings
from app.db import get_db, init_db
from app.models import AuditEvent, Meeting, OutreachDraft, Task
from app import owner_pages
from app.schemas import (
    MeetingCreate,
    MeetingOut,
    RecapOut,
    TaskOut,
    TaskPatch,
)
from app.services import chat as chat_svc
from app.services import escalate as escalate_svc
from app.services import nudge as nudge_svc
from app.services import outreach as outreach_svc
from app.services import recap as recap_svc
from app.services.extract import extract_tasks, parse_deadline
from app.services.hash_chain import append_chain, sha256_text, verify_chain
from app.services.helpers import list_helpers
from app.services import slack_client
from app.services.ml.drift import get_drift_status
from app.services.ml.feedback import get_feedback_stats, record_feedback
from app.services.ml.tier_stats import get_stats as get_tier_stats
from app.services.notify import list_outbox, notify_person
from app.services.transcribe import discard_audio, transcribe_audio

app = FastAPI(title="FollowThrough", version="0.2.0")
from app.api_intel import router as intel_router  # noqa: E402
app.include_router(intel_router)

STATIC = ROOT / "static"
SAMPLE = ROOT / "sample_data"


def task_links(t: Task) -> dict[str, str]:
    base = settings.base_url.rstrip("/")
    tok = t.accept_token
    return {
        "open": f"{base}/t/{t.id}?token={tok}",
        "accept": f"{base}/api/tasks/{t.id}/respond?token={tok}&action=accept",
        "decline": f"{base}/api/tasks/{t.id}/respond?token={tok}&action=decline",
        "done": f"{base}/api/tasks/{t.id}/reply?token={tok}&text=done",
        "blocked": f"{base}/api/tasks/{t.id}/reply?token={tok}&text=blocked:%20need%20help",
    }


def _parse_xai_blob(raw: str) -> tuple[dict, dict]:
    if not raw:
        return {}, {}
    try:
        data = json.loads(raw)
        return data.get("xai") or {}, data.get("evidence") or {}
    except json.JSONDecodeError:
        return {}, {}


def task_to_out(t: Task) -> TaskOut:
    xai, evidence = _parse_xai_blob(getattr(t, "xai_json", "") or "")
    return TaskOut(
        id=t.id,
        meeting_id=t.meeting_id,
        title=t.title,
        owner_name=t.owner_name,
        owner_email=t.owner_email,
        deadline=t.deadline,
        status=t.status,
        source_quote=t.source_quote,
        confidence=t.confidence,
        unclear_fields=[x for x in t.unclear_fields.split(",") if x],
        blocker_reason=t.blocker_reason,
        helper_type=t.helper_type,
        ignored_nudges=t.ignored_nudges,
        accept_token=t.accept_token,
        links=task_links(t),
        verdict=getattr(t, "verdict", "") or "",
        tier=int(getattr(t, "tier", 1) or 1),
        xai=xai,
        evidence=evidence,
    )


def wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    # Slack link buttons / browser navigation prefer HTML
    if "text/html" in accept and "application/json" not in accept.split(",")[0]:
        return True
    if "application/json" in accept:
        return False
    return "text/html" in accept or "Mozilla" in request.headers.get("user-agent", "")


def meeting_to_out(m: Meeting) -> MeetingOut:
    return MeetingOut(
        id=m.id,
        title=m.title,
        language_note=m.language_note,
        transcript=m.transcript,
        organiser_name=m.organiser_name,
        organiser_email=m.organiser_email,
        consent_accepted=m.consent_accepted,
        status=m.status,
        next_meeting_at=m.next_meeting_at,
        audio_discarded=m.audio_discarded,
        tasks=[task_to_out(t) for t in m.tasks],
    )


@app.on_event("startup")
def _startup() -> None:
    init_db()
    # Seed GreenLoop pilot corpus (M01–M04) once so Timeline has history
    try:
        from app.audit import classify_lane
        from app.db import SessionLocal
        from app.models import AuditEvent
        from app.services.timeline import ensure_corpus

        db = SessionLocal()
        try:
            ensure_corpus(db)
            # Backfill audit lane on legacy rows (NULL / empty)
            dirty = False
            for e in db.query(AuditEvent).filter((AuditEvent.lane == None) | (AuditEvent.lane == "")).limit(2000).all():  # noqa: E711
                e.lane = classify_lane(e.event_type, e.detail)
                dirty = True
            # Also reclassify rows still at default 'local' that are clearly Slack
            for e in (
                db.query(AuditEvent)
                .filter(AuditEvent.lane == "local")
                .order_by(AuditEvent.id.desc())
                .limit(800)
                .all()
            ):
                lane = classify_lane(e.event_type, e.detail)
                if lane == "slack":
                    e.lane = "slack"
                    dirty = True
            if dirty:
                db.commit()
        finally:
            db.close()
    except Exception:
        pass


@app.get("/health")
@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> dict:
    """Liveness for demos / CI. Missing Slack → outbox fallback (still ok)."""
    st = slack_client.status(db)
    slack_ok = bool(st.get("bot_configured") or st.get("webhook_configured"))
    return {
        "ok": True,
        "base_url": settings.base_url,
        "slack_configured": slack_ok,
        "outbox_fallback": not slack_ok,
        "slack_mode": st.get("mode") or "outbox",
    }


@app.get("/api/company")
def api_company() -> dict:
    from app.services.timeline import load_company, load_manifest

    company = load_company()
    manifest = load_manifest()
    return {
        "company": company,
        "corpus_id": manifest.get("corpus_id"),
        "current_sequence": manifest.get("current_sequence"),
        "description": manifest.get("description"),
    }


@app.get("/api/timeline")
def api_timeline(db: Session = Depends(get_db)) -> dict:
    """Admin timeline: company pilot history + live meetings + ML eval series."""
    from app.services.timeline import build_timeline, ensure_corpus, recent_followup_activity

    ensure_corpus(db)
    payload = build_timeline(db)
    payload["activity"] = recent_followup_activity(db, limit=30)
    try:
        from app.services.employee_analytics import build_employee_analytics

        payload["employees"] = build_employee_analytics(db)
    except Exception as exc:  # noqa: BLE001
        payload["employees"] = {"employees": [], "error": str(exc)}
    return payload


@app.post("/api/timeline/seed")
def api_timeline_seed(force: bool = False, db: Session = Depends(get_db)) -> dict:
    """Re-seed M01–M04 corpus meetings (force=1 replaces prior corpus rows)."""
    from app.services.timeline import seed_corpus

    return seed_corpus(db, force=force)


@app.get("/api/timeline/eval")
def api_timeline_eval() -> dict:
    """Offline extract + intent eval reports (technically heavy metrics)."""
    from app.services.timeline import load_extract_eval, load_intent_eval

    return {
        "extract_corpus": load_extract_eval(),
        "intent": load_intent_eval(),
    }


@app.get("/api/timeline/employees")
def api_timeline_employees(db: Session = Depends(get_db)) -> dict:
    """Per-employee specialty, cycle-time, and completion trajectories."""
    from app.services.employee_analytics import build_employee_analytics
    from app.services.timeline import ensure_corpus

    ensure_corpus(db)
    return build_employee_analytics(db)


@app.post("/api/timeline/train")
def api_timeline_train() -> dict:
    """Retrain intent + evaluate extract on GreenLoop M01–M04 gold (writes ml/reports)."""
    from app.services.corpus_train import train_and_evaluate

    return train_and_evaluate(write_reports=True)


@app.get("/api/ml/stats")
def ml_stats() -> dict:
    """local demo metrics: tier savings, drift, feedback health."""
    return {
        "tier": get_tier_stats(),
        "drift": get_drift_status(),
        "feedback": get_feedback_stats(),
        "honesty": (
            "Tier/LLM-savings are session counters. Drift is PSI-lite on confidence. "
            "Not a production accuracy claim."
        ),
    }


@app.post("/api/ml/feedback")
def ml_feedback(payload: dict, db: Session = Depends(get_db)) -> dict:
    """Organiser labels: correct | false_commitment | missed_commitment | correction."""
    verdict = str(payload.get("verdict") or "correction")
    result = record_feedback(
        verdict,
        snapshot=payload.get("snapshot") if isinstance(payload.get("snapshot"), dict) else None,
        fields_changed=list(payload.get("fields_changed") or []),
    )
    log_event(db, event_type="ml_feedback", detail=result)
    db.commit()
    return result


@app.get("/api/meetings/{meeting_id}/hash-chain")
def meeting_hash_chain(meeting_id: int, db: Session = Depends(get_db)) -> dict:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    return verify_chain(db, meeting_id)


@app.get("/api/slack/status")
def slack_status(db: Session = Depends(get_db)) -> dict:
    return slack_client.status(db)


@app.get("/api/slack/config")
def slack_config_get(db: Session = Depends(get_db)) -> dict:
    cfg = slack_client.get_slack_config(db)
    # never echo full token to the client — mask
    token = cfg["bot_token"]
    return {
        "webhook_url": cfg["webhook_url"],
        "bot_token": (token[:8] + "…" + token[-4:]) if len(token) > 12 else token,
        "bot_token_set": bool(token.startswith("xoxb-")),
        "default_channel": cfg["default_channel"],
        "email_map": cfg["email_map"],
        "status": slack_client.status(db),
    }


@app.post("/api/slack/config")
def slack_config_set(payload: dict, db: Session = Depends(get_db)) -> dict:
    data = {}
    if "webhook_url" in payload:
        data["webhook_url"] = str(payload.get("webhook_url") or "")
    if "bot_token" in payload and payload["bot_token"] and "…" not in str(payload["bot_token"]):
        data["bot_token"] = str(payload["bot_token"])
    if "default_channel" in payload:
        data["default_channel"] = str(payload.get("default_channel") or "#followthrough")
    if "email_map" in payload:
        data["email_map"] = str(payload.get("email_map") or "{}")
    slack_client.save_slack_config(db, data)
    log_event(db, event_type="slack_config_saved", detail=slack_client.status(db))
    db.commit()
    return slack_config_get(db)


@app.post("/api/slack/test")
def slack_test(db: Session = Depends(get_db)) -> dict:
    result = slack_client.test_connection(db)
    log_event(db, event_type="slack_test", detail=result, success=not bool(result.get("error")))
    db.commit()
    if result.get("error"):
        raise HTTPException(400, detail=result)
    return result


@app.post("/api/slack/setup-demo-profiles")
def slack_setup_demo_profiles(db: Session = Depends(get_db)) -> dict:
    """Create separate Slack chats/threads for Priya · Amit · Sara · Noah (one login)."""
    result = slack_client.setup_demo_profiles(db)
    log_event(
        db,
        event_type="slack_demo_profiles",
        detail={"summary": result.get("summary"), "ok": result.get("ok"), "error": result.get("error")},
        success=bool(result.get("ok")),
    )
    db.commit()
    # Return body even when scopes are missing so the UI can show exact next steps.
    if result.get("error") == "bot_token_required":
        raise HTTPException(400, detail=result)
    return result


@app.post("/api/slack/remind/{task_id}")
def slack_remind_task(task_id: int, db: Session = Depends(get_db)) -> dict:
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    return nudge_svc.maybe_nudge_task(db, t, force=True)


@app.get("/api/consent")
def consent_notice() -> dict:
    return {
        "title": "Recording & transcript consent",
        "body": (
            "FollowThrough processes meeting transcripts to extract action items. "
            "By continuing you confirm all participants consented to recording/transcription. "
            "Audio (if uploaded) is transcribed then deleted. You can delete meeting data anytime."
        ),
        "languages_tested": ["English", "Hindi+English code-switch", "Arabic (MSA sample)"],
        "languages_claim": "Only claim languages listed above — samples were tested with the deterministic extractor.",
    }


@app.post("/api/meetings", response_model=MeetingOut)
def create_meeting(payload: MeetingCreate, db: Session = Depends(get_db)) -> MeetingOut:
    if not payload.consent_accepted:
        raise HTTPException(400, "Consent required before ingest.")
    if not payload.transcript.strip():
        raise HTTPException(400, "Transcript required (or upload audio via /api/meetings/upload).")
    corr = new_correlation_id()
    m = Meeting(
        title=payload.title,
        transcript=payload.transcript,
        language_note=payload.language_note,
        organiser_name=payload.organiser_name,
        organiser_email=payload.organiser_email,
        consent_accepted=True,
        status="draft",
        next_meeting_at=payload.next_meeting_at,
        audio_discarded=True,
    )
    db.add(m)
    db.flush()
    log_event(
        db,
        event_type="meeting_ingested",
        detail={"title": m.title, "chars": len(m.transcript)},
        meeting_id=m.id,
        correlation_id=corr,
    )
    db.commit()
    db.refresh(m)
    return meeting_to_out(m)


@app.post("/api/meetings/upload", response_model=MeetingOut)
async def upload_meeting(
    consent_accepted: bool = Form(...),
    title: str = Form("Uploaded meeting"),
    language_note: str = Form(""),
    organiser_name: str = Form("Organiser"),
    organiser_email: str = Form("organiser@example.com"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> MeetingOut:
    if not consent_accepted:
        raise HTTPException(400, "Consent required before ingest.")
    corr = new_correlation_id()
    suffix = Path(file.filename or "upload.txt").suffix.lower()
    dest = UPLOAD_DIR / f"{secrets.token_hex(8)}{suffix}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    from app.services.hash_chain import sha256_bytes

    raw = dest.read_bytes()
    file_hash = sha256_bytes(raw)

    audio_discarded = True
    original = (file.filename or "").lower()
    # Prefer in-repo demo companion transcripts (Desktop is optional fallback only)
    companion = None
    orig_key = original.replace("-", "_")
    desktop = Path.home() / "Desktop"
    timeline_dir = SAMPLE / "timeline"
    demo_audio = SAMPLE / "demo_audio"
    if "live_en_ar" in orig_key or "recording_live" in orig_key:
        for p in (
            demo_audio / "FollowThrough_Recording_LIVE_EN_AR.txt",
            timeline_dir / "live_mixed_en_ar.txt",
            desktop / "FollowThrough_Recording_LIVE_EN_AR.txt",
            desktop / "FollowThrough_Recording_EN.txt",
        ):
            if p.exists():
                companion = p
                break
    elif "corpus_m03" in orig_key or "followthrough_recording_ar" in orig_key:
        for p in (
            timeline_dir / "m03_partner_ar.txt",
            desktop / "FollowThrough_Corpus_M03.txt",
            desktop / "FollowThrough_Recording_AR.txt",
        ):
            if p.exists():
                companion = p
                break
    elif "followthrough_recording_en" in orig_key:
        for p in (
            demo_audio / "FollowThrough_Recording_LIVE_EN_AR.txt",
            timeline_dir / "live_mixed_en_ar.txt",
            desktop / "FollowThrough_Recording_LIVE_EN_AR.txt",
            desktop / "FollowThrough_Recording_EN.txt",
        ):
            if p.exists():
                companion = p
                break
    else:
        for i in range(1, 6):
            token = f"corpus_m0{i}"
            if token in orig_key:
                for p in (
                    desktop / f"FollowThrough_Corpus_M0{i}.txt",
                    timeline_dir / f"m0{i}_*.txt",
                ):
                    # glob for timeline stem variants
                    if "*" in str(p):
                        hits = list(timeline_dir.glob(f"m0{i}_*.txt"))
                        if hits:
                            companion = hits[0]
                            break
                    elif p.exists():
                        companion = p
                        break
                break

    if suffix in {".txt", ".md"}:
        transcript = raw.decode("utf-8", errors="replace")
        dest.unlink(missing_ok=True)
        engine = "plaintext"
    elif suffix in {".mp3", ".wav", ".m4a", ".webm", ".ogg"}:
        if companion is not None:
            transcript = companion.read_text(encoding="utf-8")
            engine = f"companion:{companion.name}"
            audio_discarded = discard_audio(dest)
        else:
            try:
                transcript, engine = transcribe_audio(dest, original_name=file.filename)
            except Exception as exc:  # noqa: BLE001
                discard_audio(dest)
                raise HTTPException(
                    400,
                    "Could not transcribe audio. Upload a .txt transcript, use the in-repo "
                    f"demo_audio companion file, or install faster-whisper. Detail: {exc}",
                ) from exc
            audio_discarded = discard_audio(dest)
    else:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "Upload a .txt transcript or audio (.wav/.mp3/.m4a).")

    if not (transcript or "").strip():
        raise HTTPException(
            400,
            "Empty transcript after ingest. Paste meeting text, or use sample_data/demo_audio "
            "with its companion .txt. Slack is optional — distribute still writes the local outbox.",
        )

    m = Meeting(
        title=title,
        transcript=transcript,
        language_note=language_note or f"source={engine}",
        organiser_name=organiser_name,
        organiser_email=organiser_email,
        consent_accepted=True,
        status="draft",
        audio_discarded=audio_discarded,
    )
    db.add(m)
    db.flush()
    log_event(
        db,
        event_type="meeting_ingested",
        detail={
            "title": title,
            "engine": engine,
            "audio_discarded": audio_discarded,
            "upload_sha256": file_hash,
        },
        meeting_id=m.id,
        correlation_id=corr,
    )
    append_chain(
        db,
        meeting_id=m.id,
        event="ingest",
        payload={"upload_sha256": file_hash, "engine": engine, "chars": len(transcript)},
        correlation_id=corr,
    )
    db.commit()
    db.refresh(m)
    return meeting_to_out(m)


@app.get("/api/meetings", response_model=list[MeetingOut])
def list_meetings(db: Session = Depends(get_db)) -> list[MeetingOut]:
    rows = db.query(Meeting).order_by(Meeting.id.desc()).all()
    return [meeting_to_out(m) for m in rows]


@app.get("/api/meetings/{meeting_id}", response_model=MeetingOut)
def get_meeting(meeting_id: int, db: Session = Depends(get_db)) -> MeetingOut:
    m = db.get(Meeting, meeting_id)
    if not m or m.status == "deleted":
        raise HTTPException(404, "Meeting not found")
    return meeting_to_out(m)


@app.post("/api/meetings/{meeting_id}/extract", response_model=MeetingOut)
def extract_meeting(meeting_id: int, db: Session = Depends(get_db)) -> MeetingOut:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    corr = new_correlation_id()
    result = extract_tasks(m.transcript)
    # replace previous pending extractions
    for old in list(m.tasks):
        if old.status == "pending_approval":
            db.delete(old)
    db.flush()
    for et in result.tasks:
        deadline = parse_deadline(et.deadline)
        unclear = ",".join(et.unclear_fields)
        blob = json.dumps({"xai": et.xai, "evidence": et.evidence}, default=str)
        t = Task(
            meeting_id=m.id,
            title=et.title,
            owner_name=et.owner_name,
            owner_email=et.owner_email,
            deadline=deadline,
            status="pending_approval",
            source_quote=et.source_quote,
            confidence=et.confidence,
            unclear_fields=unclear,
            accept_token=secrets.token_urlsafe(16),
            helper_type=et.helper_type,
            verdict=et.verdict or "commit",
            tier=int(et.tier or 1),
            xai_json=blob,
        )
        db.add(t)
    m.status = "extracted"
    log_event(
        db,
        event_type="extraction",
        detail={
            "engine": result.engine,
            "count": len(result.tasks),
            "notes": result.notes,
            "tier_summary": result.tier_summary,
            "llm_skipped": result.llm_skipped,
            "transcript_sha256": sha256_text(m.transcript),
        },
        meeting_id=m.id,
        correlation_id=corr,
    )
    append_chain(
        db,
        meeting_id=m.id,
        event="extract",
        payload={
            "engine": result.engine,
            "count": len(result.tasks),
            "llm_skipped": result.llm_skipped,
            "transcript_sha256": sha256_text(m.transcript),
        },
        correlation_id=corr,
    )
    db.commit()
    db.refresh(m)
    return meeting_to_out(m)


@app.patch("/api/tasks/{task_id}", response_model=TaskOut)
def patch_task(task_id: int, payload: TaskPatch, db: Session = Depends(get_db)) -> TaskOut:
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    changed: list[str] = []
    if payload.title is not None and payload.title != t.title:
        t.title = payload.title
        changed.append("title")
    if payload.owner_name is not None and payload.owner_name != t.owner_name:
        t.owner_name = payload.owner_name
        changed.append("owner")
    if payload.owner_email is not None:
        t.owner_email = payload.owner_email
    if payload.deadline is not None and payload.deadline != t.deadline:
        t.deadline = payload.deadline
        changed.append("deadline")
    if payload.unclear_fields is not None:
        t.unclear_fields = ",".join(payload.unclear_fields)
    if payload.helper_type is not None:
        t.helper_type = payload.helper_type
    # clearing gaps
    fields = [x for x in t.unclear_fields.split(",") if x]
    if t.owner_name and t.owner_email and "owner" in fields:
        fields.remove("owner")
    if t.deadline and "deadline" in fields:
        fields.remove("deadline")
    t.unclear_fields = ",".join(fields)
    fb = None
    if changed:
        fb = record_feedback(
            "correction",
            snapshot={"task_id": t.id, "title": t.title, "owner": t.owner_name},
            fields_changed=changed,
        )
    log_event(
        db,
        event_type="task_patched",
        detail={"task_id": t.id, "changed": changed, "feedback": fb},
        meeting_id=t.meeting_id,
    )
    db.commit()
    db.refresh(t)
    return task_to_out(t)


@app.post("/api/meetings/{meeting_id}/approve", response_model=MeetingOut)
def approve_meeting(meeting_id: int, db: Session = Depends(get_db)) -> MeetingOut:
    """Approve every task that has no UNCLEAR gaps. Unclear tasks stay pending (never guessed)."""
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    corr = new_correlation_id()
    approved_ids = []
    still_unclear = []
    for t in m.tasks:
        if t.status != "pending_approval":
            continue
        if t.unclear_fields.strip():
            still_unclear.append({"id": t.id, "unclear": t.unclear_fields})
            continue
        t.status = "approved"
        approved_ids.append(t.id)
    if not approved_ids and still_unclear:
        raise HTTPException(
            400,
            detail={
                "message": "No clear tasks to approve — fill UNCLEAR owner/deadline fields first.",
                "blocked": still_unclear,
            },
        )
    if approved_ids:
        m.status = "approved"
    log_event(
        db,
        event_type="approved",
        detail={"approved": approved_ids, "still_unclear": still_unclear},
        meeting_id=meeting_id,
        correlation_id=corr,
    )
    append_chain(
        db,
        meeting_id=meeting_id,
        event="approve",
        payload={"approved": approved_ids, "still_unclear": still_unclear},
        correlation_id=corr,
    )
    db.commit()
    db.refresh(m)
    return meeting_to_out(m)


@app.post("/api/meetings/{meeting_id}/distribute", response_model=MeetingOut)
def distribute_meeting(meeting_id: int, db: Session = Depends(get_db)) -> MeetingOut:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    if m.status not in {"approved", "distributed"}:
        raise HTTPException(400, "Approve tasks before distributing.")
    corr = new_correlation_id()
    ownership = []
    sent_to = []
    for t in m.tasks:
        if t.status != "approved":
            continue
        ownership.append(
            {
                "title": t.title,
                "owner_name": t.owner_name,
                "owner_email": t.owner_email,
                "deadline": t.deadline.isoformat() if t.deadline else "TBD",
            }
        )

    # 1) Channel summary in #team-followthrough
    channel_result = slack_client.post_channel_summary(
        db, title=m.title, ownership=ownership
    )

    # 2) DM each owner their task + Accept / Decline / Done / Need more time / Help
    for t in m.tasks:
        if t.status != "approved":
            continue
        links = task_links(t)
        help_url = f"{settings.base_url.rstrip('/')}/api/tasks/{t.id}/ideate?token={t.accept_token}&format=html"
        body = (
            f"From meeting *{m.title}*\n"
            f"*Task:* {t.title}\n"
            f"*Due:* {t.deadline or 'TBD'}\n"
            f"*Quote:* _{t.source_quote}_\n\n"
            f"Reply *help me with this* or tap Help for a step plan.\n"
            f"Open: {links['open']}"
        )
        notify_person(
            t.owner_email or t.owner_name,
            f"Task: {t.title}",
            body,
            db=db,
            accept_url=links["accept"],
            decline_url=links["decline"],
            done_url=links["done"],
            blocked_url=links["blocked"],
            help_url=help_url,
            owner_name=t.owner_name or "",
        )
        sent_to.append({"name": t.owner_name, "email": t.owner_email or t.owner_name})

    m.status = "distributed"
    log_event(
        db,
        event_type="distributed",
        detail={"recipients": sent_to, "channel": channel_result},
        meeting_id=meeting_id,
        correlation_id=corr,
    )
    db.commit()
    chat_svc.post_assignment_chat(db, meeting_id)
    # Local-ML helpers: website (AICMT) · email automation · progress PPT → Slack
    try:
        from app.services import demo_artifacts

        demo_artifacts.run_helpers_for_meeting(db, meeting_id)
    except Exception as e:  # noqa: BLE001
        log_event(
            db,
            event_type="demo_artifacts_error",
            detail={"error": str(e)},
            meeting_id=meeting_id,
            correlation_id=corr,
            success=False,
        )
        db.commit()
    db.refresh(m)
    return meeting_to_out(m)


@app.get("/api/meetings/{meeting_id}/chat")
def meeting_chat(meeting_id: int, db: Session = Depends(get_db)) -> dict:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    return {
        "meeting_id": meeting_id,
        "title": m.title,
        "messages": chat_svc.list_messages(db, meeting_id),
        "people": chat_svc.people_from_meeting(db, meeting_id),
    }


@app.post("/api/meetings/{meeting_id}/chat/seed")
def meeting_chat_seed(meeting_id: int, db: Session = Depends(get_db)) -> dict:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    messages = chat_svc.post_assignment_chat(db, meeting_id)
    return {
        "meeting_id": meeting_id,
        "messages": messages,
        "people": chat_svc.people_from_meeting(db, meeting_id),
    }


@app.post("/api/meetings/{meeting_id}/chat/dm")
def meeting_chat_dm(meeting_id: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    try:
        msg = chat_svc.send_dm(
            db,
            meeting_id,
            to_name=str(payload.get("to_name") or ""),
            to_email=str(payload.get("to_email") or ""),
            text=str(payload.get("text") or ""),
            from_name=str(payload.get("from_name") or "You"),
        )
    except ValueError as e:
        raise HTTPException(400, detail=str(e)) from e
    return {
        "message": msg,
        "messages": chat_svc.list_messages(db, meeting_id),
        "people": chat_svc.people_from_meeting(db, meeting_id),
    }


@app.get("/t/{task_id}", response_class=HTMLResponse)
def owner_task_page(task_id: int, token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    t = db.get(Task, task_id)
    if not t or t.accept_token != token:
        return HTMLResponse(owner_pages.action_result("Not found", "Invalid or expired link.", ok=False), status_code=403)
    return HTMLResponse(owner_pages.task_home(t, settings.base_url.rstrip("/")))


@app.get("/api/tasks/{task_id}/respond")
def respond_task(
    request: Request,
    task_id: int,
    token: str,
    action: str,
    db: Session = Depends(get_db),
):
    t = db.get(Task, task_id)
    if not t or t.accept_token != token:
        if wants_html(request):
            return HTMLResponse(owner_pages.action_result("Invalid link", "This task link is invalid.", ok=False), status_code=403)
        raise HTTPException(403, "Invalid token")
    action = action.lower()
    if action == "accept":
        t.status = "accepted"
        t.ignored_nudges = 0
    elif action == "decline":
        t.status = "declined"
    else:
        raise HTTPException(400, "action must be accept or decline")
    log_event(
        db,
        event_type="task_response",
        detail={"task_id": task_id, "action": action},
        meeting_id=t.meeting_id,
    )
    db.commit()
    payload = {"ok": True, "task_id": task_id, "status": t.status}
    if wants_html(request):
        return HTMLResponse(
            owner_pages.action_result(
                f"Task {action}ed",
                f"“{t.title}” is now marked {t.status}. You can close this tab.",
            )
        )
    return payload


@app.get("/api/tasks/{task_id}/reply")
def reply_task(
    request: Request,
    task_id: int,
    token: str,
    text: str,
    db: Session = Depends(get_db),
):
    t = db.get(Task, task_id)
    if not t or t.accept_token != token:
        if wants_html(request):
            return HTMLResponse(owner_pages.action_result("Invalid link", "This task link is invalid.", ok=False), status_code=403)
        raise HTTPException(403, "Invalid token")
    raw = text.strip()
    lower = raw.lower()
    from app.services.ideation import ideate_task, looks_like_help

    if looks_like_help(raw):
        plan = ideate_task(t)
        # Also push plan into Slack DM / channel for the owner
        notify_person(
            t.owner_email or t.owner_name,
            f"Plan: {t.title}",
            plan["text"],
            db=db,
        )
        log_event(
            db,
            event_type="ideation",
            detail={"task_id": task_id, "engine": plan.get("engine")},
            meeting_id=t.meeting_id,
        )
        db.commit()
        if wants_html(request):
            return HTMLResponse(
                owner_pages.action_result("Here's a plan", plan["text"].replace("\n", "<br>"))
            )
        return {"ok": True, "ideation": plan}

    if lower.startswith("done"):
        t.status = "done"
        t.blocker_reason = ""
        t.ignored_nudges = 0
    elif lower.startswith("blocked") or "need more time" in lower:
        t.status = "blocked"
        t.blocker_reason = raw.split(":", 1)[1].strip() if ":" in raw else raw
    else:
        raise HTTPException(400, "Reply with 'done', 'blocked: reason', or 'help me with this'")
    log_event(
        db,
        event_type="status_change",
        detail={"task_id": task_id, "status": t.status, "text": raw},
        meeting_id=t.meeting_id,
    )
    db.commit()
    payload = {"ok": True, "status": t.status, "blocker_reason": t.blocker_reason}
    if wants_html(request):
        return HTMLResponse(
            owner_pages.action_result(
                f"Marked {t.status}",
                f"“{t.title}” updated. Blocker: {t.blocker_reason or '—'}",
            )
        )
    return payload


@app.get("/api/tasks/{task_id}/ideate")
def ideate(
    request: Request,
    task_id: int,
    token: str = "",
    format: str = "json",
    db: Session = Depends(get_db),
):
    """Ideation assistant — local planner by default (optional LLM via IDEATION_USE_LLM=1)."""
    from app.services.ideation import ideate_task

    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    if token and t.accept_token != token:
        raise HTTPException(403, "Invalid token")
    plan = ideate_task(t)
    notify_person(
        t.owner_email or t.owner_name,
        f"Plan: {t.title}",
        plan["text"],
        db=db,
    )
    log_event(
        db,
        event_type="ideation",
        detail={"task_id": task_id, "engine": plan.get("engine")},
        meeting_id=t.meeting_id,
    )
    db.commit()
    if format == "html" or wants_html(request):
        return HTMLResponse(
            owner_pages.action_result(
                "Help — step plan",
                plan["text"].replace("\n", "<br>"),
            )
        )
    return {"ok": True, "task_id": task_id, "ideation": plan}


@app.get("/api/members")
def api_members() -> dict:
    from app.services.members import display_roster, main_channel, teams

    return {"main_channel": main_channel(), "members": display_roster(), "teams": teams()}


@app.get("/api/meetings/{meeting_id}/flowchart")
def meeting_flowchart(meeting_id: int, db: Session = Depends(get_db)) -> dict:
    """Org flowchart: meeting → Marketing/Tech/Ops → people → tasks."""
    m = db.get(Meeting, meeting_id)
    if not m or m.status == "deleted":
        raise HTTPException(404, "Meeting not found")
    from app.services.members import org_flowchart

    tasks = [
        {
            "id": t.id,
            "owner_name": t.owner_name,
            "owner_email": t.owner_email,
            "title": t.title,
            "status": t.status,
            "helper_type": t.helper_type,
        }
        for t in m.tasks
    ]
    chart = org_flowchart(tasks)
    chart["meeting_id"] = meeting_id
    chart["title"] = m.title
    chart["status"] = m.status
    return chart


@app.post("/api/meetings/{meeting_id}/nudge")
def nudge_meeting(meeting_id: int, force: bool = False, db: Session = Depends(get_db)) -> dict:
    corr = new_correlation_id()
    results = []
    tasks = db.query(Task).filter(Task.meeting_id == meeting_id).all()
    for t in tasks:
        if t.status in {"accepted", "approved", "blocked", "slipped"}:
            results.append({"task_id": t.id, **nudge_svc.maybe_nudge_task(db, t, correlation_id=corr, force=force)})
    return {"results": results}


@app.post("/api/tasks/{task_id}/escalate")
def escalate(task_id: int, reason: str = "manual", db: Session = Depends(get_db)) -> dict:
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    return escalate_svc.escalate_task(db, t, reason=reason)


@app.post("/api/meetings/{meeting_id}/recap", response_model=RecapOut)
def recap(meeting_id: int, db: Session = Depends(get_db)) -> RecapOut:
    return recap_svc.build_recap(db, meeting_id)


@app.delete("/api/meetings/{meeting_id}")
def delete_meeting_data(meeting_id: int, db: Session = Depends(get_db)) -> dict:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    corr = new_correlation_id()
    log_event(
        db,
        event_type="meeting_deleted",
        detail={"meeting_id": meeting_id},
        meeting_id=meeting_id,
        correlation_id=corr,
    )
    db.delete(m)
    db.commit()
    return {"ok": True, "deleted": meeting_id}


@app.get("/api/helpers")
def helpers() -> list[dict]:
    return list_helpers()


@app.post("/api/tasks/{task_id}/outreach/draft")
async def outreach_draft(
    task_id: int,
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> dict:
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    csv_text = (SAMPLE / "vendors.csv").read_text(encoding="utf-8")
    if file is not None and file.filename:
        csv_text = (await file.read()).decode("utf-8", errors="replace")
    drafts = outreach_svc.draft_from_csv(db, t, csv_text)
    t.helper_type = "outreach"
    db.commit()
    return {
        "drafts": [outreach_svc.draft_to_dict(d) for d in drafts],
        "progress": outreach_svc.progress(db, t.id).model_dump(),
    }


@app.post("/api/tasks/{task_id}/outreach/draft-sample")
def outreach_draft_sample(task_id: int, db: Session = Depends(get_db)) -> dict:
    """JSON-friendly draft using sample vendors.csv (no multipart)."""
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    drafts = outreach_svc.draft_from_csv_file(db, t, SAMPLE / "vendors.csv")
    t.helper_type = "outreach"
    db.commit()
    return {
        "drafts": [outreach_svc.draft_to_dict(d) for d in drafts],
        "progress": outreach_svc.progress(db, t.id).model_dump(),
    }


@app.get("/api/tasks/{task_id}/outreach/drafts")
def outreach_list_drafts(task_id: int, db: Session = Depends(get_db)) -> dict:
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    drafts = outreach_svc.list_drafts(db, task_id)
    return {
        "task_id": task_id,
        "owner_name": t.owner_name,
        "task_title": t.title,
        "drafts": [outreach_svc.draft_to_dict(d) for d in drafts],
        "progress": outreach_svc.progress(db, task_id).model_dump(),
    }


@app.post("/api/tasks/{task_id}/outreach/approve")
def outreach_approve(task_id: int, db: Session = Depends(get_db)) -> dict:
    n = outreach_svc.approve_drafts(db, task_id)
    return {"approved": n}


@app.post("/api/tasks/{task_id}/outreach/send")
def outreach_send(task_id: int, db: Session = Depends(get_db)) -> dict:
    n = outreach_svc.send_approved(db, task_id)
    return {"sent": n, "progress": outreach_svc.progress(db, task_id).model_dump()}


@app.post("/api/outreach/{draft_id}/reply")
def outreach_reply(draft_id: int, snippet: str = "Thanks, interested.", db: Session = Depends(get_db)) -> dict:
    d = outreach_svc.mark_reply(db, draft_id, snippet)
    return {"id": d.id, "status": d.status, "progress": outreach_svc.progress(db, d.task_id).model_dump()}


@app.get("/api/tasks/{task_id}/outreach/progress")
def outreach_progress(task_id: int, db: Session = Depends(get_db)) -> dict:
    return outreach_svc.progress(db, task_id).model_dump()


@app.get("/api/audit")
def audit(
    meeting_id: int | None = None,
    lane: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
) -> list[dict]:
    """Audit ledger. lane=slack|local|all (default all for backward compat)."""
    from app.audit import list_audit

    return list_audit(db, meeting_id=meeting_id, lane=lane, limit=min(max(limit, 1), 500))


@app.get("/api/audit/split")
def audit_split(meeting_id: int | None = None, limit: int = 120, db: Session = Depends(get_db)) -> dict:
    """Two ledgers: Slack (outreach / deliverables / nudges) + localhost pipeline."""
    from app.audit import list_audit

    lim = min(max(limit, 1), 300)
    slack = list_audit(db, meeting_id=meeting_id, lane="slack", limit=lim)
    local = list_audit(db, meeting_id=meeting_id, lane="local", limit=lim)
    return {
        "slack": slack,
        "local": local,
        "counts": {"slack": len(slack), "local": len(local)},
        "lanes": {
            "slack": "Slack · outreach · website / artifacts · nudges",
            "local": "Localhost · ingest · extract · approve · ML",
        },
    }


@app.get("/api/outbox")
def outbox() -> dict:
    return {"files": list_outbox()}


_DEMO_LANGS = {
    "hi_en": {
        "file": "meeting_hi_en.txt",
        "title": "Demo: Sprint sync (HI+EN)",
        "language_note": "Hindi+English code-switch (tested)",
        "named": [
            ("Priya", "priya@startup.example"),
            ("Amit", "amit@startup.example"),
            ("Sara", "sara@startup.example"),
        ],
        "outreach_owner": ("Amit", "amit@startup.example"),
    },
    "en": {
        "file": "meeting_en.txt",
        "title": "Demo: Sprint sync (EN)",
        "language_note": "English (tested)",
        "named": [
            ("Priya", "priya@startup.example"),
            ("Amit", "amit@startup.example"),
            ("Sara", "sara@startup.example"),
        ],
        "outreach_owner": ("Amit", "amit@startup.example"),
    },
    "ar": {
        "file": "meeting_ar.txt",
        "title": "Demo: مزامنة الفريق (AR)",
        "language_note": "Arabic MSA sample (tested)",
        "named": [
            ("Layla", "layla@startup.example"),
            ("Omar", "omar@startup.example"),
            ("Noah", "noah@startup.example"),
        ],
        "outreach_owner": ("Omar", "omar@startup.example"),
    },
    # Long Arabic planning sync (~10 min) — marketing→Aisha, tech→Amit website, etc.
    # Slack live demo still targets 2–3 seats (Amit / Aisha / Sara).
    "ar_long": {
        "file": "meeting_ar_long.txt",
        "title": "Demo: AICMT green campus (AR long)",
        "language_note": "Arabic MSA + English (~10 min multi-team)",
        "named": [
            ("Aisha", "aisha@startup.example"),
            ("Layla", "layla@startup.example"),
            ("Amit", "amit@startup.example"),
            ("Sara", "sara@startup.example"),
            ("Rahul", "rahul@startup.example"),
            ("Priya", "priya@startup.example"),
            ("Youssef", "youssef@startup.example"),
            ("Fatima", "fatima@startup.example"),
            ("Omar", "omar@startup.example"),
            ("Noah", "noah@startup.example"),
        ],
        "outreach_owner": ("Youssef", "youssef@startup.example"),
    },
}


def _run_demo_core(db: Session, *, require_slack: bool = False, lang: str = "hi_en") -> dict:
    """Shared demo path. If require_slack, refuse when only outbox mode."""
    status = slack_client.status(db)
    if require_slack and status["mode"] == "outbox_only":
        raise HTTPException(
            400,
            detail={
                "message": "Slack not connected. Paste an Incoming Webhook URL on the Slack tab, Save, then Send test.",
                "setup": "https://api.slack.com/apps → Incoming Webhooks → Add to #followthrough",
                "status": status,
            },
        )

    key = (lang or "hi_en").strip().lower().replace("-", "_")
    if key in {"hindi", "hi", "en_hi", "english_hindi"}:
        key = "hi_en"
    if key in {"arabic", "msa"}:
        key = "ar"
    if key in {"arabic_long", "arlong", "ar_10", "aicmt"}:
        key = "ar_long"
    if key in {"english"}:
        key = "en"
    cfg = _DEMO_LANGS.get(key) or _DEMO_LANGS["hi_en"]
    key = next(k for k, v in _DEMO_LANGS.items() if v is cfg)

    corr = new_correlation_id()
    steps: list[dict] = [{"step": "slack", "ok": True, "mode": status["mode"]}, {"step": "lang", "ok": True, "lang": key}]
    if require_slack and status.get("bot_configured"):
        profiles = slack_client.setup_demo_profiles(db)
        steps.append(
            {
                "step": "demo_profiles",
                "ok": bool(profiles.get("ok")),
                "summary": profiles.get("summary"),
                "how_to_view": profiles.get("how_to_view"),
            }
        )
    if require_slack:
        slack_client.notify_slack(
            db,
            to_email="demo@followthrough.local",
            subject="FollowThrough DEMO starting",
            body=(
                "*FollowThrough live demo*\n"
                f"Language `{key}` · Meeting → extract → approve → assign → outreach.\n"
                f"_correlation `{corr}`_"
            ),
            force_channel=True,
        )

    transcript = (SAMPLE / cfg["file"]).read_text(encoding="utf-8")
    m = Meeting(
        title=cfg["title"],
        transcript=transcript,
        language_note=cfg["language_note"],
        organiser_name="Noah",
        organiser_email="noah@startup.example",
        consent_accepted=True,
        status="draft",
        next_meeting_at=datetime.utcnow(),
    )
    db.add(m)
    db.flush()
    log_event(
        db,
        event_type="demo_start",
        detail={"require_slack": require_slack, "lang": key},
        meeting_id=m.id,
        correlation_id=corr,
    )
    db.commit()
    steps.append({"step": "ingest", "ok": True, "meeting_id": m.id})

    extract_meeting(m.id, db)
    m = db.get(Meeting, m.id)
    steps.append({"step": "extract", "ok": True, "tasks": len(m.tasks)})

    # Fill emails for *already-named* owners. Never invent a person for UNCLEAR /
    # vague "someone" lines — that contradicts "UNCLEAR > fake certainty".
    from app.services.extract import is_vague_owner

    out_name, out_email = cfg["outreach_owner"]
    emails = {
        "priya": "priya@startup.example",
        "amit": "amit@startup.example",
        "sara": "sara@startup.example",
        "layla": "layla@startup.example",
        "omar": "omar@startup.example",
        "noah": "noah@startup.example",
        "aisha": "aisha@startup.example",
    }
    for t in m.tasks:
        fields = [x for x in t.unclear_fields.split(",") if x]
        vague = ("owner" in fields) or is_vague_owner(t.owner_name or "")
        if vague:
            # Keep visible as Unassigned / someone — human must assign later
            if not t.owner_name or is_vague_owner(t.owner_name):
                t.owner_name = t.owner_name or "someone"
            t.owner_email = ""
            if "owner" not in fields:
                fields.append("owner")
        elif t.helper_type == "outreach" and not is_vague_owner(t.owner_name or ""):
            # Real outreach commitment → demo outreach owner (Amit)
            t.owner_name = out_name
            t.owner_email = out_email
        elif t.owner_name and not t.owner_email:
            key = t.owner_name.strip().lower().split()[0]
            t.owner_email = emails.get(key, f"{key}@startup.example")
        # Only auto-fill deadline when owner is already clear (approve path)
        if "deadline" in fields and not vague:
            t.deadline = datetime.utcnow().replace(hour=17, minute=0, second=0, microsecond=0)
            fields.remove("deadline")
        t.unclear_fields = ",".join(sorted(set(fields)))
    db.commit()

    ownership = [
        {
            "task_id": t.id,
            "title": t.title,
            "owner_name": t.owner_name,
            "owner_email": t.owner_email,
            "helper_type": t.helper_type,
        }
        for t in m.tasks
    ]
    steps.append({"step": "assign_people", "ok": True, "ownership": ownership})

    try:
        approve_meeting(m.id, db)
        steps.append({"step": "approve", "ok": True})
    except HTTPException as e:
        steps.append({"step": "approve", "ok": False, "detail": e.detail})
        return {
            "steps": steps,
            "correlation_id": corr,
            "meeting_id": m.id,
            "ownership": ownership,
            "lang": key,
        }

    distribute_meeting(m.id, db)
    steps.append({"step": "distribute", "ok": True, "slack_mode": status["mode"]})
    chat_msgs = chat_svc.list_messages(db, m.id)
    steps.append({"step": "chat_assign", "ok": True, "messages": len(chat_msgs)})

    m = db.get(Meeting, m.id)
    slip = None
    for i, t in enumerate(m.tasks):
        # Never theatrical-accept UNCLEAR / vague-owner rows — leave for human
        if t.unclear_fields.strip() or is_vague_owner(t.owner_name or ""):
            continue
        t.status = "accepted"
        if t.helper_type == "outreach" or (slip is None and i == 0):
            slip = t
    db.commit()

    if slip:
        slip.deadline = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        for _ in range(settings.nudge_max_ignored):
            nudge_svc.maybe_nudge_task(db, slip, force=True, correlation_id=corr)
        steps.append({"step": "nudge_escalate", "ok": True, "task_id": slip.id, "status": slip.status})

    for t in m.tasks:
        if t.unclear_fields.strip() or is_vague_owner(t.owner_name or ""):
            continue
        if t.id != (slip.id if slip else -1) and t.status == "accepted":
            t.status = "done"
            break
    db.commit()

    rec = recap_svc.build_recap(db, m.id, correlation_id=corr)
    steps.append({"step": "recap", "ok": True, "text": rec.text[:240]})

    ot = next(
        (
            t
            for t in m.tasks
            if t.helper_type == "outreach"
            and not t.unclear_fields.strip()
            and not is_vague_owner(t.owner_name or "")
        ),
        None,
    )
    drafts = []
    sent = 0
    prog = None
    if ot is not None:
        ot.owner_name = out_name
        ot.owner_email = out_email
        ot.helper_type = "outreach"
        db.commit()
        drafts = outreach_svc.draft_from_csv_file(db, ot, SAMPLE / "vendors.csv", correlation_id=corr)
        outreach_svc.approve_drafts(db, ot.id, correlation_id=corr)
        sent = outreach_svc.send_approved(db, ot.id, correlation_id=corr)
        # Simulate replies across channels
        gmail = [d for d in drafts if (d.channel or "gmail") == "gmail"]
        linkedin = [d for d in drafts if d.channel == "linkedin"]
        instagram = [d for d in drafts if d.channel == "instagram"]
        if gmail:
            outreach_svc.mark_reply(db, gmail[0].id, "Gmail: Happy to chat next week.")
        if linkedin:
            outreach_svc.mark_reply(db, linkedin[0].id, "LinkedIn: Send more info.")
        if instagram:
            outreach_svc.mark_reply(db, instagram[0].id, "Instagram: DM received — interested.")
        prog = outreach_svc.progress(db, ot.id)
        steps.append(
            {
                "step": "outreach_mass",
                "ok": True,
                "owner": out_name,
                "sent": sent,
                "channels": ["gmail", "linkedin", "instagram"],
                "progress": prog.model_dump(),
                "drafts": [outreach_svc.draft_to_dict(d) for d in outreach_svc.list_drafts(db, ot.id)],
            }
        )

        if require_slack:
            by = prog.by_channel or {}
            slack_client.notify_slack(
                db,
                to_email="demo@followthrough.local",
                subject="FollowThrough DEMO complete",
                body=(
                    f"*Demo finished* · meeting `{m.id}` · lang `{key}`\n"
                    f"*People split:* "
                    + ", ".join(f"{o['owner_name']} → {o['title'][:40]}" for o in ownership[:4])
                    + "\n"
                    f"*Mass outreach ({out_name}):* Gmail {by.get('gmail', {}).get('sent', 0) + by.get('gmail', {}).get('replied', 0)}"
                    f" · LinkedIn {by.get('linkedin', {}).get('sent', 0) + by.get('linkedin', {}).get('replied', 0)}"
                    f" · Instagram {by.get('instagram', {}).get('sent', 0) + by.get('instagram', {}).get('replied', 0)}\n"
                    f"_correlation `{corr}`_"
                ),
                force_channel=True,
            )

        # Chat note that outreach blast went out
        chat_svc.add_message(
            db,
            m.id,
            kind="outreach",
            body=(
                f"Outreach update for {out_name} — mass send done\n"
                f"Gmail {prog.by_channel.get('gmail', {}).get('total', 0)} · "
                f"LinkedIn {prog.by_channel.get('linkedin', {}).get('total', 0)} · "
                f"Instagram {prog.by_channel.get('instagram', {}).get('total', 0)}"
            ),
            from_name="FollowThrough",
            to_name=out_name,
            to_email=out_email,
            task_id=ot.id,
        )

    return {
        "correlation_id": corr,
        "meeting_id": m.id,
        "lang": key,
        "steps": steps,
        "ownership": ownership,
        "outreach_task_id": ot.id if ot is not None else None,
        "outreach": prog.model_dump() if prog is not None else {},
        "chat": chat_svc.list_messages(db, m.id),
        "people": chat_svc.people_from_meeting(db, m.id),
        "helpers": list_helpers(),
        "slack": status,
    }


@app.post("/api/demo/run")
def run_demo(payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    """Scripted demo. Optional body: {\"lang\": \"hi_en\"|\"en\"|\"ar\"}."""
    lang = "hi_en"
    if isinstance(payload, dict):
        lang = str(payload.get("lang") or "hi_en")
    return _run_demo_core(db, require_slack=False, lang=lang)


@app.post("/api/demo/slack")
def run_demo_slack(payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    """Same demo but REQUIRES Slack webhook/bot — use this for the live pitch."""
    lang = "hi_en"
    if isinstance(payload, dict):
        lang = str(payload.get("lang") or "hi_en")
    return _run_demo_core(db, require_slack=True, lang=lang)


@app.get("/api/samples")
def samples() -> dict:
    en_path = SAMPLE / "meeting_en.txt"
    ar_long = SAMPLE / "meeting_ar_long.txt"
    return {
        "hi_en": (SAMPLE / "meeting_hi_en.txt").read_text(encoding="utf-8"),
        "en": en_path.read_text(encoding="utf-8") if en_path.exists() else "",
        "ar": (SAMPLE / "meeting_ar.txt").read_text(encoding="utf-8"),
        "ar_long": ar_long.read_text(encoding="utf-8") if ar_long.exists() else "",
        "vendors_csv": (SAMPLE / "vendors.csv").read_text(encoding="utf-8"),
        "demo_site": {
            "name": "AICMT green campus",
            "preview_url": "http://127.0.0.1:3851",
            "code_path": "/Users/shreeyagupta/Downloads/aicmt-website",
            "note": "Amit's website helper deliverable — local ML routes CREATE_WEBSITE here",
        },
    }


@app.post("/api/meetings/{meeting_id}/helpers/run")
def run_meeting_helpers(meeting_id: int, db: Session = Depends(get_db)) -> dict:
    """Re-run local-ML helpers (website / email / PPT) for a meeting."""
    if not db.get(Meeting, meeting_id):
        raise HTTPException(404, "Meeting not found")
    from app.services import demo_artifacts

    return demo_artifacts.run_helpers_for_meeting(db, meeting_id)


@app.get("/api/demo/site")
def demo_site_info() -> dict:
    return {
        "preview_url": "http://127.0.0.1:3851",
        "code_path": "/Users/shreeyagupta/Downloads/aicmt-website",
        "symlink": str(SAMPLE / "demo_sites" / "aicmt"),
        "how": "cd ~/Downloads/aicmt-website && npm run dev   # port 3851",
    }


# Static UI last so API routes win
if STATIC.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
demo_sites = SAMPLE / "demo_sites"
if demo_sites.exists():
    app.mount("/demo-sites", StaticFiles(directory=str(demo_sites)), name="demo-sites")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")