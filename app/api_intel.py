"""HTTP API for the intelligent workspace (mounted by app.main).

Real Slack:      POST /api/slack/events, POST /api/slack/interactions  (signed)
Simulated Slack: POST /api/workspace/messages, POST /api/workspace/actions
Dashboard:       tasks / artifacts / builders / projects / ML / LLM usage / demo
"""

from __future__ import annotations

import json
import mimetypes
import shutil
import threading
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import ARTIFACT_DIR, settings
from app.db import SessionLocal, get_db
from app.models import (
    AppSetting,
    Artifact,
    Conversation,
    ConversationMessage,
    LLMCache,
    LLMUsage,
    Meeting,
    ProjectContext,
    Task,
)
from app.services import nudge as nudge_svc
from app.services import slack_client
from app.services.intel import context as ctx_mod
from app.services.intel import execution as ex
from app.services.intel import intent as intent_mod
from app.services.intel import llm_gateway, nlp, registry
from app.services.intel import workspace as ws
from app.services.intel.generators import email_gen

router = APIRouter()


def _actor(payload: dict) -> str:
    return str(payload.get("actor") or payload.get("approver") or payload.get("actor_name") or "").strip()


# ---------------------------------------------------------------------------
# health / overview
# ---------------------------------------------------------------------------

@router.get("/api/intel/health")
def intel_health(db: Session = Depends(get_db)) -> dict:
    info = intent_mod.model_info()
    return {
        "classifier": {"algorithm": info["meta"].get("algorithm"), "threshold": info["meta"].get("threshold"), "n_train": info["meta"].get("n_train")},
        "spacy": nlp.spacy_status(),
        "llm_mode": llm_gateway.get_mode(db),
        "llm_credentials": llm_gateway.credentials_available(),
        "slack": slack_client.status(db),
        "templates": len(registry.all_templates()),
    }


@router.get("/api/intel/overview")
def overview(db: Session = Depends(get_db)) -> dict:
    """Dashboard metrics — every number is a live DB count."""
    tasks = db.query(Task).all()
    arts = db.query(Artifact).all()
    by_status: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    for t in tasks:
        by_status[t.status] = by_status.get(t.status, 0) + 1
        by_mode[t.execution_mode or "legacy (meeting)"] = by_mode.get(t.execution_mode or "legacy (meeting)", 0) + 1
        if t.category:
            by_cat[t.category] = by_cat.get(t.category, 0) + 1
    tmpl: dict[str, int] = {}
    for a in arts:
        tmpl[a.template_id] = tmpl.get(a.template_id, 0) + 1
    executed_local = len({a.task_id for a in arts if a.generated_by == "local"})
    enriched = len({a.task_id for a in arts if a.generated_by != "local"})
    confs = [t.category_confidence for t in tasks if t.category]
    usage = llm_gateway.usage_summary(db)
    return {
        "tasks_detected": len(tasks),
        "tasks_from_slack": sum(1 for t in tasks if t.conversation_id),
        "tasks_executed_locally": executed_local,
        "tasks_with_ai_enrichment": enriched,
        "awaiting_review": by_status.get("awaiting_review", 0),
        "awaiting_clarification": by_status.get("awaiting_clarification", 0),
        "completed": by_status.get("done", 0),
        "overdue": sum(1 for t in tasks if ex.is_overdue(t)),
        "by_status": by_status,
        "by_mode": by_mode,
        "by_category": by_cat,
        "artifacts": len(arts),
        "templates_used": tmpl,
        "avg_classifier_confidence": round(sum(confs) / len(confs), 4) if confs else None,
        "llm": {k: usage[k] for k in ("mode", "credentials_available", "api_calls", "cache_hits", "not_called", "total_tokens", "estimated_cost_usd")},
        "conversations": db.query(Conversation).count(),
        "projects": db.query(ProjectContext).count(),
    }


# ---------------------------------------------------------------------------
# ML + NLP
# ---------------------------------------------------------------------------

@router.get("/api/ml/intent")
def intent_info() -> dict:
    return intent_mod.model_info()


@router.post("/api/ml/intent/predict")
def intent_predict(payload: dict) -> dict:
    return intent_mod.predict(str(payload.get("text") or "")).to_dict()


@router.post("/api/nlp/analyze")
def nlp_analyze(payload: dict) -> dict:
    a = nlp.analyze_message(str(payload.get("text") or ""), speaker=str(payload.get("speaker") or ""))
    return a.to_dict()


# ---------------------------------------------------------------------------
# templates + projects
# ---------------------------------------------------------------------------

@router.get("/api/templates")
def templates(category: str = "", kind: str = "") -> list[dict]:
    out = registry.all_templates()
    if category:
        out = [t for t in out if t["category"] == category]
    if kind:
        out = [t for t in out if t["kind"] == kind]
    return out


@router.post("/api/templates/select")
def templates_select(payload: dict, db: Session = Depends(get_db)) -> dict:
    fields: dict[str, Any] = {}
    if payload.get("project_id"):
        p = db.get(ProjectContext, int(payload["project_id"]))
        fields = ctx_mod.fields_of(p) if p else {}
    fields.update(payload.get("fields") or {})
    sel = registry.select_template(
        str(payload.get("category") or "CREATE_PRESENTATION"),
        request_text=str(payload.get("text") or ""),
        fields=fields,
        website_type=payload.get("website_type"),
        override=payload.get("template_id"),
    )
    return {"template": sel["template"], "ranking": sel["ranking"], "reason": sel["reason"]}


@router.get("/api/projects")
def projects(db: Session = Depends(get_db)) -> list[dict]:
    return [ctx_mod.summary(p) for p in db.query(ProjectContext).order_by(ProjectContext.id.desc()).all()]


@router.get("/api/projects/{pid}")
def project_get(pid: int, db: Session = Depends(get_db)) -> dict:
    p = db.get(ProjectContext, pid)
    if not p:
        raise HTTPException(404, "project not found")
    arts = db.query(Artifact).filter(Artifact.project_id == pid).order_by(Artifact.id.desc()).all()
    return {**ctx_mod.summary(p), "artifacts": [ex.artifact_to_dict(db, a) for a in arts]}


@router.patch("/api/projects/{pid}")
def project_patch(pid: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    p = db.get(ProjectContext, pid)
    if not p:
        raise HTTPException(404, "project not found")
    updates = {k: v for k, v in (payload.get("fields") or {}).items() if k in ctx_mod.EDITABLE_FIELDS}
    changed = ctx_mod.set_fields(db, p, updates, source={"user": _actor(payload) or "dashboard", "via": "dashboard edit"})
    db.commit()
    return {**ctx_mod.summary(p), "changed": changed}


# ---------------------------------------------------------------------------
# simulated Slack (same services as the real integration)
# ---------------------------------------------------------------------------

@router.get("/api/conversations")
def conversations(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.query(Conversation).order_by(Conversation.id.desc()).all()
    out = []
    for c in rows:
        p = db.get(ProjectContext, c.project_id) if c.project_id else None
        out.append({
            "id": c.id, "channel_name": c.channel_name, "channel_id": c.channel_id, "thread_ts": c.thread_ts,
            "simulated": c.simulated, "is_demo": c.is_demo, "project_name": p.name if p else "",
            "messages": db.query(ConversationMessage).filter(ConversationMessage.conversation_id == c.id).count(),
            "tasks": db.query(Task).filter(Task.conversation_id == c.id).count(),
        })
    return out


@router.get("/api/conversations/{cid}")
def conversation_get(cid: int, db: Session = Depends(get_db)) -> dict:
    c = db.get(Conversation, cid)
    if not c:
        raise HTTPException(404, "conversation not found")
    return ws.conversation_view(db, c)


@router.post("/api/workspace/messages")
def sim_message(payload: dict, db: Session = Depends(get_db)) -> dict:
    """Simulated Slack message → the SAME handle_message used by /api/slack/events."""
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "text required")
    channel = str(payload.get("channel") or "#sim-team").strip()
    user_name = str(payload.get("user_name") or "Noah")
    mem = nlp.member_by_name(user_name) or {}
    res = ws.handle_message(
        db,
        workspace_id=str(payload.get("workspace_id") or settings.default_workspace),
        channel_id=f"SIM-{channel.lstrip('#')}",
        channel_name=channel,
        text=text,
        user_id=mem.get("slack_user_id", ""),
        user_name=mem.get("name") or user_name,
        thread_ts=str(payload.get("thread_ts") or ""),
        ts=f"{datetime.utcnow().timestamp():.6f}",
        simulated=True,
        is_demo=bool(payload.get("is_demo", False)),
        auto_execute=bool(payload.get("auto_execute", False)),
    )
    conv = db.get(Conversation, res["conversation_id"])
    return {"result": res, "conversation": ws.conversation_view(db, conv)}


@router.post("/api/workspace/actions")
def sim_action(payload: dict, db: Session = Depends(get_db)) -> dict:
    res = ws.handle_action(
        db,
        action_id=str(payload.get("action_id") or ""),
        value=str(payload.get("value") or ""),
        actor_name=_actor(payload) or "Noah",
        text=str(payload.get("text") or ""),
        conversation_id=int(payload["conversation_id"]) if payload.get("conversation_id") else None,
    )
    conv = None
    if payload.get("conversation_id"):
        conv = db.get(Conversation, int(payload["conversation_id"]))
    return {"result": res, "conversation": ws.conversation_view(db, conv) if conv else None}


# ---------------------------------------------------------------------------
# real Slack Events API + interactivity (signature-verified)
# ---------------------------------------------------------------------------

_seen_events: list[str] = []
_seen_lock = threading.Lock()


def _signing_secret(db: Session) -> str:
    row = db.get(AppSetting, "slack_signing_secret")
    return (row.value if row and row.value else "") or settings.slack_signing_secret


def _verify(request: Request, body: bytes, db: Session) -> None:
    secret = _signing_secret(db)
    if not secret:
        raise HTTPException(503, "Slack signing secret not configured (SLACK_SIGNING_SECRET)")
    from slack_sdk.signature import SignatureVerifier

    if not SignatureVerifier(secret).is_valid_request(body, dict(request.headers)):
        raise HTTPException(401, "invalid Slack signature")


def _bg_message(kwargs: dict) -> None:
    db = SessionLocal()
    try:
        ws.handle_message(db, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log_event(db, event_type="slack_event_error", detail={"error": str(exc)}, success=False)
        db.commit()
    finally:
        db.close()


def _bg_action(kwargs: dict) -> None:
    db = SessionLocal()
    try:
        ws.handle_action(db, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log_event(db, event_type="slack_action_error", detail={"error": str(exc)}, success=False)
        db.commit()
    finally:
        db.close()


@router.post("/api/slack/events")
async def slack_events(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    body = await request.body()
    _verify(request, body, db)
    data = json.loads(body or b"{}")
    if data.get("type") == "url_verification":
        return {"challenge": data.get("challenge")}
    if request.headers.get("x-slack-retry-num"):
        return {"ok": True, "ignored": "retry"}
    event_id = data.get("event_id", "")
    with _seen_lock:
        if event_id and event_id in _seen_events:
            return {"ok": True, "ignored": "duplicate"}
        _seen_events.append(event_id)
        del _seen_events[:-500]
    ev = data.get("event") or {}
    if ev.get("type") not in {"app_mention", "message"} or ev.get("bot_id") or ev.get("subtype"):
        return {"ok": True, "ignored": ev.get("type")}
    bot_uid = ((data.get("authorizations") or [{}])[0] or {}).get("user_id", "")
    background.add_task(
        _bg_message,
        {
            "workspace_id": data.get("team_id") or settings.default_workspace,
            "channel_id": ev.get("channel", ""),
            "channel_name": ev.get("channel", ""),
            "text": ev.get("text", ""),
            "user_id": ev.get("user", ""),
            "thread_ts": ev.get("thread_ts", ""),
            "ts": ev.get("ts", ""),
            "simulated": False,
            "bot_user_id": bot_uid,
        },
    )
    return {"ok": True}


@router.post("/api/slack/interactions")
async def slack_interactions(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    body = await request.body()
    _verify(request, body, db)
    from urllib.parse import parse_qs

    payload = json.loads((parse_qs(body.decode()).get("payload") or ["{}"])[0])
    if payload.get("type") != "block_actions":
        return {"ok": True, "ignored": payload.get("type")}
    user = payload.get("user") or {}
    for act in payload.get("actions") or []:
        if act.get("action_id") in {"ft_preview", "ft_download"}:
            continue
        background.add_task(_bg_action, {"action_id": act.get("action_id", ""), "value": act.get("value", ""), "actor_id": user.get("id", "")})
    return Response(status_code=200)


@router.post("/api/slack/signing-secret")
def slack_signing_secret(payload: dict, db: Session = Depends(get_db)) -> dict:
    val = str(payload.get("signing_secret") or "")
    row = db.get(AppSetting, "slack_signing_secret")
    if row is None:
        db.add(AppSetting(key="slack_signing_secret", value=val))
    else:
        row.value = val
    db.commit()
    return {"ok": True, "configured": bool(val)}


# ---------------------------------------------------------------------------
# tasks (unified: meeting + Slack + dashboard)
# ---------------------------------------------------------------------------

@router.get("/api/intel/tasks")
def intel_tasks(mode: str = "", status: str = "", db: Session = Depends(get_db)) -> list[dict]:
    q = db.query(Task).order_by(Task.id.desc())
    rows = q.limit(300).all()
    out = [ex.task_summary(db, t) for t in rows]
    if mode:
        out = [t for t in out if (t["execution_mode"] or "legacy") == mode]
    if status:
        out = [t for t in out if t["status"] == status]
    return out


def _task(db: Session, tid: int) -> Task:
    t = db.get(Task, tid)
    if not t:
        raise HTTPException(404, "task not found")
    return t


@router.post("/api/tasks/{tid}/route")
def task_route(tid: int, payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    t = _task(db, tid)
    if not t.category:
        t.category = intent_mod.predict(t.title).label
        t.category_confidence = intent_mod.predict(t.title).confidence
        db.commit()
    return ex.route_task(db, t, template_override=(payload or {}).get("template_id"))


@router.post("/api/tasks/{tid}/execute")
def task_execute(tid: int, payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    payload = payload or {}
    t = _task(db, tid)
    if not t.category:
        # meeting-extracted task: classify on demand with the same ML model
        p = intent_mod.predict(t.title)
        t.category, t.category_confidence = p.label, p.confidence
        ex.set_spec(t, request_text=t.title)
    if payload.get("template_id"):
        t.template_id = str(payload["template_id"])
    conv = db.get(Conversation, t.conversation_id) if t.conversation_id else None
    if conv:
        res = ws.handle_action(db, action_id="ft_execute", value=str(t.id), actor_name=_actor(payload) or t.owner_name)
        return res
    return ex.execute_task(db, t, actor=_actor(payload), template_override=payload.get("template_id"))


@router.post("/api/tasks/{tid}/assign-manual")
def task_assign_manual(tid: int, payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    payload = payload or {}
    t = _task(db, tid)
    return ex.assign_manually(db, t, actor=_actor(payload), new_owner=str(payload.get("owner") or ""))


@router.post("/api/tasks/{tid}/remind")
def task_remind(tid: int, db: Session = Depends(get_db)) -> dict:
    return nudge_svc.maybe_nudge_task(db, _task(db, tid), force=True)


@router.post("/api/reminders/run")
def reminders_run(db: Session = Depends(get_db)) -> dict:
    """Execution-aware reminder pass (respects quiet hours + daily limits)."""
    return {"results": nudge_svc.run_nudge_pass(db)}


# ---------------------------------------------------------------------------
# artifacts
# ---------------------------------------------------------------------------

def _artifact(db: Session, aid: int) -> Artifact:
    a = db.get(Artifact, aid)
    if not a:
        raise HTTPException(404, "artifact not found")
    return a


def _safe_path(rel: str) -> Path:
    p = (ARTIFACT_DIR / rel).resolve()
    if not str(p).startswith(str(ARTIFACT_DIR.resolve())):
        raise HTTPException(400, "bad path")
    return p


@router.get("/api/artifacts")
def artifacts(kind: str = "", task_id: int | None = None, all_versions: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    q = db.query(Artifact).order_by(Artifact.id.desc())
    if kind:
        q = q.filter(Artifact.kind == kind)
    if task_id:
        q = q.filter(Artifact.task_id == task_id)
    rows = q.limit(300).all()
    if not all_versions:
        seen, keep = set(), []
        for a in rows:
            if a.lineage_id not in seen:
                seen.add(a.lineage_id)
                keep.append(a)
        rows = keep
    return [ex.artifact_to_dict(db, a) for a in rows]


@router.get("/api/artifacts/{aid}")
def artifact_get(aid: int, db: Session = Depends(get_db)) -> dict:
    a = _artifact(db, aid)
    versions = db.query(Artifact).filter(Artifact.lineage_id == a.lineage_id).order_by(Artifact.version.asc()).all()
    return {**ex.artifact_to_dict(db, a), "versions": [{"id": v.id, "version": v.version, "approval_status": v.approval_status, "revision_note": v.revision_note, "created_at": v.created_at.isoformat()} for v in versions]}


@router.get("/api/artifacts/{aid}/download")
def artifact_download(aid: int, db: Session = Depends(get_db)):
    a = _artifact(db, aid)
    path = _safe_path(a.zip_path or a.file_path)
    if a.kind == "email":
        path = path.with_name("email.txt")
    if not path.exists():
        raise HTTPException(410, "file missing")
    return FileResponse(path, filename=path.name, media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")


PREVIEW_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-scripts allow-popups"
)


@router.get("/preview/{aid}/{path:path}")
def site_preview(aid: int, path: str, db: Session = Depends(get_db)):
    """Serve a generated website's files in an isolated, sandboxed origin."""
    a = _artifact(db, aid)
    if a.kind != "website":
        raise HTTPException(404, "not a website")
    site = _safe_path(a.file_path).parent
    target = (site / (path or "index.html")).resolve()
    if not str(target).startswith(str(site.resolve())) or not target.is_file():
        raise HTTPException(404, "not found")
    headers = {
        "Content-Security-Policy": PREVIEW_CSP,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "X-FollowThrough-Preview": "local-only; not deployed",
    }
    return FileResponse(target, headers=headers, media_type=mimetypes.guess_type(target.name)[0] or "text/plain")


def _preview_shell(title: str, a: Artifact, inner: str, db: Session) -> str:
    d = ex.artifact_to_dict(db, a)
    v = d["validation"]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · FollowThrough preview</title>
<style>
:root{{--bg:#f6f7f9;--fg:#0f172a;--muted:#64748b;--line:#e2e8f0;--accent:#f97316}}
*{{box-sizing:border-box}}body{{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}}
.bar{{background:#111;color:#fff;padding:.6rem 1rem;font-size:.85rem;display:flex;gap:1rem;flex-wrap:wrap;align-items:center;justify-content:space-between}}
.bar b{{color:var(--accent)}} .wrap{{max-width:1100px;margin:1rem auto;padding:0 1rem}}
a.btn,button.btn{{display:inline-block;padding:.45rem .8rem;border:1px solid #111;background:#fff;color:#111;border-radius:6px;text-decoration:none;font-size:.85rem;cursor:pointer}}
.meta{{color:var(--muted);font-size:.85rem}} .card{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:1rem;margin-bottom:1rem}}
iframe{{width:100%;height:78vh;border:1px solid var(--line);border-radius:10px;background:#fff;transition:width .2s}}
.dev button{{margin-right:.3rem}} pre{{white-space:pre-wrap;font-family:ui-monospace,monospace;font-size:.85rem}}
.slide{{border-left:4px solid var(--accent)}} .slide h3{{margin:.2rem 0}}
</style></head><body>
<div class="bar"><span><b>LOCAL PREVIEW</b> — generated by FollowThrough from your conversation. Not deployed; no hosting, payments, login or backend services exist.</span>
<span><a class="btn" href="/api/artifacts/{a.id}/download">Download</a> <a class="btn" href="/#artifacts">Open dashboard</a></span></div>
<div class="wrap"><p class="meta">{escape(a.kind.title())} v{a.version} · template <code>{escape(a.template_id)}</code> · task #{a.task_id} · owner {escape(a.owner_name or '—')} · status {escape(a.approval_status)} · LLM calls {a.llm_calls} · validation {'passed' if v.get('ok') else 'FAILED: ' + escape('; '.join(v.get('errors', [])))}</p>
{inner}</div></body></html>"""


@router.get("/api/artifacts/{aid}/preview", response_class=HTMLResponse)
def artifact_preview(aid: int, db: Session = Depends(get_db)) -> HTMLResponse:
    a = _artifact(db, aid)
    path = _safe_path(a.file_path)
    if a.kind == "website":
        inner = (
            '<div class="dev card"><button class="btn" onclick="f.style.width=\'100%\'">Desktop</button>'
            '<button class="btn" onclick="f.style.width=\'820px\'">Tablet</button>'
            '<button class="btn" onclick="f.style.width=\'390px\'">Phone</button></div>'
            f'<iframe id="f" title="Website preview" sandbox="allow-scripts allow-popups" src="/preview/{a.id}/index.html"></iframe>'
        )
    elif a.kind == "presentation":
        from pptx import Presentation

        parts = []
        for i, s in enumerate(Presentation(str(path)).slides, 1):
            texts = [sh.text_frame.text for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
            for sh in s.shapes:
                if sh.has_table:
                    texts.append(" | ".join(c.text for r in sh.table.rows for c in r.cells))
                if sh.has_chart:
                    ch = sh.chart
                    texts.append("[chart] " + ", ".join(f"{c}: {v:g}" for c, v in zip(ch.plots[0].categories, ch.plots[0].series[0].values)))
            notes = s.notes_slide.notes_text_frame.text if s.has_notes_slide else ""
            parts.append(f'<div class="card slide"><span class="meta">Slide {i}</span><pre>{escape(chr(10).join(texts))}</pre>'
                         + (f'<p class="meta">Notes: {escape(notes)}</p>' if notes else "") + "</div>")
        inner = '<p class="meta">Text outline extracted from the generated .pptx (download for the full visual deck).</p>' + "".join(parts)
    elif a.kind == "document":
        from docx import Document

        doc = Document(str(path))
        rows = []
        for p in doc.paragraphs:
            if not p.text.strip():
                continue
            tag = "h2" if p.style.name.startswith("Heading") or p.style.name == "Title" else "p"
            rows.append(f"<{tag}>{escape(p.text)}</{tag}>")
        for t in doc.tables:
            rows.append("<pre>" + escape("\n".join(" | ".join(c.text for c in r.cells) for r in t.rows)) + "</pre>")
        inner = '<div class="card">' + "".join(rows) + "</div>"
    elif a.kind == "email":
        d = json.loads(path.read_text(encoding="utf-8"))
        inner = (f'<div class="card"><p><b>To:</b> {escape(d.get("to_name", ""))} &lt;{escape(d.get("to_email") or "address not provided")}&gt;</p>'
                 f'<p><b>Subject:</b> {escape(d.get("subject", ""))}</p><pre>{escape(d.get("body", ""))}</pre>'
                 f'<p class="meta">Draft only — {"sent" if d.get("sent") else "not sent"}. Edit, approve and send from the dashboard.</p></div>')
    else:
        inner = f'<div class="card"><pre>{escape(path.read_text(encoding="utf-8")[:20000])}</pre></div>'
    return HTMLResponse(_preview_shell(a.template_id, a, inner, db))


@router.post("/api/artifacts/{aid}/approve")
def artifact_approve(aid: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    a = _artifact(db, aid)
    t = db.get(Task, a.task_id)
    if t.conversation_id:
        res = ws.handle_action(db, action_id="ft_approve", value=str(aid), actor_name=_actor(payload))
    else:
        res = ex.approve(db, a, _actor(payload))
    if not res.get("ok"):
        raise HTTPException(403 if res.get("error") == "not_authorized" else 400, detail=res)
    return res


@router.post("/api/artifacts/{aid}/revise")
def artifact_revise(aid: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    a = _artifact(db, aid)
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "text required")
    t = db.get(Task, a.task_id)
    if t.conversation_id:
        return ws.handle_action(db, action_id="ft_request_changes", value=str(aid), actor_name=_actor(payload) or t.owner_name, text=text)
    return ex.revise(db, a, text, actor=_actor(payload))


@router.post("/api/artifacts/{aid}/regenerate")
def artifact_regenerate(aid: int, payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    a = _artifact(db, aid)
    payload = payload or {}
    t = db.get(Task, a.task_id)
    if t.conversation_id:
        return ws.handle_action(db, action_id="ft_regenerate", value=str(aid), actor_name=_actor(payload) or t.owner_name)
    t.status = "revision_requested"
    return ex.execute_task(db, t, actor=_actor(payload), revision_note="regenerated", template_override=payload.get("template_id"))


@router.patch("/api/artifacts/{aid}/email")
def email_edit(aid: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    """User edits to a draft → new version (history kept). Does NOT send."""
    a = _artifact(db, aid)
    if a.kind != "email":
        raise HTTPException(400, "not an email")
    edited = {k: str(payload[k]) for k in ("subject", "body", "to_email", "to_name") if k in payload}
    if "to_email" in edited and edited["to_email"] and not email_gen.EMAIL_ADDR.fullmatch(edited["to_email"]):
        raise HTTPException(400, "invalid email address")
    t = db.get(Task, a.task_id)
    over = json.loads(a.overrides_json or "{}")
    over["edited"] = {**over.get("edited", {}), **edited}
    t.status = "revision_requested"
    return ex.execute_task(db, t, actor=_actor(payload), overrides=over, revision_note="edited by " + (_actor(payload) or "user"), allow_llm=False)


TONE_SYSTEM = (
    "Polish the tone of this email without adding facts, numbers, promises or names that are not already present. "
    'Return {"subject": str, "body": str}.'
)


@router.post("/api/artifacts/{aid}/email/enhance")
def email_enhance(aid: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    """Optional, explicit LLM tone enhancement (one call, budgeted). Falls back with a reason."""
    a = _artifact(db, aid)
    if a.kind != "email":
        raise HTTPException(400, "not an email")
    d = json.loads(_safe_path(a.file_path).read_text(encoding="utf-8"))
    t = db.get(Task, a.task_id)
    gw = llm_gateway.LLMGateway(db, workspace_id=(db.get(ProjectContext, a.project_id).workspace_id if a.project_id else ""), task_id=t.id, is_demo=t.is_demo)
    res = gw.complete_json("tone_enhance", system=TONE_SYSTEM, user=json.dumps({"subject": d["subject"], "body": d["body"], "tone": payload.get("tone", "professional")}), explicit=True)
    db.commit()
    if not res.ok or not res.data.get("body"):
        return {"ok": False, "outcome": res.outcome, "reason": res.reason or "empty response"}
    over = json.loads(a.overrides_json or "{}")
    over["edited"] = {**over.get("edited", {}), "subject": res.data.get("subject") or d["subject"], "body": res.data["body"]}
    t.status = "revision_requested"
    out = ex.execute_task(db, t, actor=_actor(payload), overrides=over, revision_note="LLM tone enhancement", allow_llm=False)
    if out.get("artifact"):
        na = db.get(Artifact, out["artifact"]["id"])
        na.generated_by, na.llm_calls = "local+llm", 1
        db.commit()
        out["artifact"] = ex.artifact_to_dict(db, na)
    return {"ok": True, "outcome": res.outcome, **out}


@router.post("/api/artifacts/{aid}/email/send")
def email_send(aid: int, payload: dict, db: Session = Depends(get_db)) -> dict:
    """Send ONLY with explicit confirmation by an authorised approver and a real address."""
    from app.services.notify import send_email

    a = _artifact(db, aid)
    if a.kind != "email":
        raise HTTPException(400, "not an email")
    if payload.get("confirm") is not True:
        raise HTTPException(400, "explicit confirmation required: {\"confirm\": true}")
    t = db.get(Task, a.task_id)
    approver = _actor(payload)
    if not ex.is_authorized(db, t, approver):
        raise HTTPException(403, f"{approver or 'unknown'} is not allowed to send this email")
    latest = ex.latest_artifact(db, t)
    if latest.id != a.id:
        raise HTTPException(400, f"send the latest version (v{latest.version})")
    path = _safe_path(a.file_path)
    d = json.loads(path.read_text(encoding="utf-8"))
    if d.get("sent"):
        raise HTTPException(400, "already sent")
    to = str(payload.get("to_email") or d.get("to_email") or "")
    if not email_gen.EMAIL_ADDR.fullmatch(to):
        raise HTTPException(400, "a valid recipient email address is required (never guessed)")
    if a.approval_status != "approved":
        r = ex.approve(db, a, approver)
        if not r.get("ok"):
            raise HTTPException(403, r.get("message"))
    ref = send_email(to, d["subject"], d["body"])
    d.update({"sent": True, "sent_to": to, "sent_ref": ref, "sent_at": datetime.utcnow().isoformat(), "sent_by": approver})
    path.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    log_event(db, event_type="email_sent", detail={"artifact_id": a.id, "to": to, "ref": ref, "by": approver}, meeting_id=t.meeting_id)
    db.commit()
    return {"ok": True, "ref": ref, "delivery": "smtp" if ref.startswith("smtp:") else "local outbox (SMTP not configured)"}


# ---------------------------------------------------------------------------
# builders — alternative UI onto the SAME execution tools
# ---------------------------------------------------------------------------

BUILDER_CATEGORY = {
    "presentation": "CREATE_PRESENTATION",
    "website": "CREATE_WEBSITE",
    "document": "CREATE_DOCUMENT",
    "email": "DRAFT_EMAIL",
    "spreadsheet": "CREATE_SPREADSHEET",
}


@router.post("/api/builders/{kind}")
def builder(kind: str, payload: dict, db: Session = Depends(get_db)) -> dict:
    if kind not in BUILDER_CATEGORY:
        raise HTTPException(404, "unknown builder")
    owner = str(payload.get("owner_name") or "").strip()
    if not owner:
        raise HTTPException(400, "owner_name required (who reviews this deliverable?)")
    conv = None
    if payload.get("project_id"):
        p = db.get(ProjectContext, int(payload["project_id"]))
        if not p:
            raise HTTPException(404, "project not found")
        conv = db.query(Conversation).filter(Conversation.project_id == p.id).first()
    if conv is None:
        conv = ws.get_conversation(db, workspace_id=settings.default_workspace, channel_id=f"DASH-{datetime.utcnow().timestamp():.0f}",
                                   channel_name="dashboard builder", simulated=True, is_demo=bool(payload.get("is_demo")), organiser=owner)
        p = ctx_mod.get_or_create_for_conversation(db, conv)
    fields = {k: v for k, v in (payload.get("fields") or {}).items() if k in ctx_mod.EDITABLE_FIELDS and v not in ("", [], None)}
    if fields:
        ctx_mod.set_fields(db, p, fields, source={"user": owner, "via": f"{kind} builder"})
    request_text = str(payload.get("request_text") or f"{kind} for {p.name or 'project'}")
    a = nlp.analyze_message(request_text, speaker=owner)
    if payload.get("deadline"):
        try:
            a.deadline = datetime.fromisoformat(str(payload["deadline"]))
        except ValueError:
            a.deadline = nlp.parse_deadline_text(str(payload["deadline"]))
    if a.deadline is None:
        a.deadline = datetime.utcnow().replace(hour=17, minute=0, second=0, microsecond=0)
    mem = nlp.member_by_name(owner) or {}
    tasks = ws.create_tasks(db, conv, a, [{"text": request_text, "label": BUILDER_CATEGORY[kind], "confidence": 1.0, "top": [{"label": BUILDER_CATEGORY[kind], "p": 1.0}]}],
                            {"name": mem.get("name", owner), "email": mem.get("email", ""), "slack_id": mem.get("slack_user_id", ""), "method": "dashboard"}, owner)
    t = tasks[0]
    spec_updates = {k: payload.get(k) for k in ("slide_count", "website_type", "recipient", "recipient_email", "ask") if payload.get(k)}
    if spec_updates:
        ex.set_spec(t, **spec_updates)
    overrides = {k: payload[k] for k in ("theme", "slide_count", "tone") if payload.get(k)}
    if payload.get("removed_sections"):
        overrides["removed_sections"] = list(payload["removed_sections"])
    t.unclear_fields = ",".join(x for x in t.unclear_fields.split(",") if x not in {"deadline", "owner"})
    t.status = "approved"
    db.flush()
    res = ex.execute_task(db, t, actor=owner, template_override=payload.get("template_id"), overrides=overrides)
    res["task"] = ex.task_summary(db, t)
    res["project_id"] = p.id
    return res


# ---------------------------------------------------------------------------
# LLM usage
# ---------------------------------------------------------------------------

@router.get("/api/llm/usage")
def llm_usage(demo_only: bool | None = None, db: Session = Depends(get_db)) -> dict:
    return llm_gateway.usage_summary(db, demo_only=demo_only)


@router.post("/api/llm/mode")
def llm_mode(payload: dict, db: Session = Depends(get_db)) -> dict:
    try:
        return {"mode": llm_gateway.set_mode(db, str(payload.get("mode") or ""))}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# ---------------------------------------------------------------------------
# Demo: EcoLoop signature scenario + reset (demo rows only)
# ---------------------------------------------------------------------------

@router.post("/api/demo/ecoloop")
def demo_ecoloop(payload: dict | None = None, db: Session = Depends(get_db)) -> dict:
    from app.services.intel.demo import run_ecoloop

    payload = payload or {}
    return run_ecoloop(db, full=bool(payload.get("full", True)), reset=bool(payload.get("reset", True)))


@router.post("/api/demo/reset")
def demo_reset(db: Session = Depends(get_db)) -> dict:
    return reset_demo(db)


def reset_demo(db: Session) -> dict:
    """Delete ONLY rows flagged is_demo (and their artifact files). Real data is untouched."""
    counts: dict[str, int] = {}
    arts = db.query(Artifact).filter(Artifact.is_demo.is_(True)).all()
    for a in arts:
        d = ARTIFACT_DIR / a.lineage_id
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        db.delete(a)
    counts["artifacts"] = len(arts)
    convs = db.query(Conversation).filter(Conversation.is_demo.is_(True)).all()
    for c in convs:
        db.query(ConversationMessage).filter(ConversationMessage.conversation_id == c.id).delete()
        row = db.get(AppSetting, f"pending::{c.id}")
        if row:
            db.delete(row)
        db.delete(c)
    counts["conversations"] = len(convs)
    tasks = db.query(Task).filter(Task.is_demo.is_(True)).all()
    for t in tasks:
        for a in db.query(Artifact).filter(Artifact.task_id == t.id).all():
            db.delete(a)
        db.delete(t)
    counts["tasks"] = len(tasks)
    meetings = db.query(Meeting).filter(Meeting.is_demo.is_(True)).all()
    for m in meetings:
        from app.models import AuditEvent, ChatMessage

        db.query(ChatMessage).filter(ChatMessage.meeting_id == m.id).delete()
        db.query(AuditEvent).filter(AuditEvent.meeting_id == m.id).delete()
        db.delete(m)
    counts["meetings"] = len(meetings)
    counts["projects"] = db.query(ProjectContext).filter(ProjectContext.is_demo.is_(True)).delete()
    counts["llm_usage"] = db.query(LLMUsage).filter(LLMUsage.is_demo.is_(True)).delete()
    db.commit()
    return {"ok": True, "deleted": counts, "note": "Only demo-flagged rows were removed."}
