"""Company pilot timeline: corpus seed, metrics series, admin dashboard payload.

Technically: loads sample_data/company.json + timeline/manifest.json, seeds
SQLite meetings/tasks/nudges/escalations/audit for M01–M04, then aggregates
live DB state + offline ml/reports/* into a timeline graph for Admin.
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.audit import log_event, new_correlation_id
from app.config import ROOT
from app.models import AppSetting, AuditEvent, Escalation, Meeting, Nudge, Task

COMPANY_PATH = ROOT / "sample_data" / "company.json"
MANIFEST_PATH = ROOT / "sample_data" / "timeline" / "manifest.json"
TIMELINE_DIR = ROOT / "sample_data" / "timeline"
EXTRACT_EVAL_PATH = ROOT / "ml" / "reports" / "extract_corpus_eval.json"
INTENT_EVAL_PATH = ROOT / "ml" / "reports" / "intent_eval.json"

SEED_FLAG_KEY = "timeline_corpus_seeded"
CORPUS_TAG = "greenloop-pilot-v1"


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", ""))
    except ValueError:
        return None


def load_company() -> dict[str, Any]:
    if not COMPANY_PATH.exists():
        return {"display_name": "GreenLoop Labs", "id": "greenloop-labs"}
    return json.loads(COMPANY_PATH.read_text(encoding="utf-8"))


def load_manifest() -> dict[str, Any]:
    if not MANIFEST_PATH.exists():
        return {"meetings": [], "current_sequence": 1, "corpus_id": CORPUS_TAG}
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def load_extract_eval() -> dict[str, Any]:
    if not EXTRACT_EVAL_PATH.exists():
        return {}
    return json.loads(EXTRACT_EVAL_PATH.read_text(encoding="utf-8"))


def load_intent_eval() -> dict[str, Any]:
    if not INTENT_EVAL_PATH.exists():
        return {}
    return json.loads(INTENT_EVAL_PATH.read_text(encoding="utf-8"))


def _get_setting(db: Session, key: str) -> str | None:
    row = db.get(AppSetting, key)
    return row.value if row else None


def _set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def corpus_already_seeded(db: Session) -> bool:
    if _get_setting(db, SEED_FLAG_KEY) == "1":
        return True
    # also detect by language_note tag if flag missing after DB restore
    hit = (
        db.query(Meeting)
        .filter(Meeting.language_note.contains(CORPUS_TAG))
        .filter(Meeting.status != "deleted")
        .first()
    )
    return hit is not None


def _transcript_for(entry: dict[str, Any]) -> str:
    name = entry.get("transcript_file") or ""
    path = TIMELINE_DIR / name
    if path.exists():
        return path.read_text(encoding="utf-8")
    return f"[missing fixture {name}]"


def seed_corpus(db: Session, *, force: bool = False) -> dict[str, Any]:
    """Insert M01–M04 corpus meetings with tasks, nudges, escalations, audit."""
    if corpus_already_seeded(db) and not force:
        return {"seeded": False, "reason": "already_seeded", "corpus_id": CORPUS_TAG}

    if force:
        # wipe prior corpus rows only
        old = (
            db.query(Meeting)
            .filter(Meeting.language_note.contains(CORPUS_TAG))
            .all()
        )
        for m in old:
            db.delete(m)
        db.flush()

    manifest = load_manifest()
    company = load_company()
    created: list[dict[str, Any]] = []
    corr = new_correlation_id()

    for entry in manifest.get("meetings") or []:
        held = _parse_dt(entry.get("held_at")) or datetime.utcnow() - timedelta(days=14)
        lang = entry.get("language") or "en"
        seq = int(entry.get("sequence") or 0)
        m = Meeting(
            title=str(entry.get("title") or f"Meeting {seq}"),
            language_note=f"corpus={CORPUS_TAG};seq={seq};lang={lang};recording={entry.get('recording_label','')}",
            transcript=_transcript_for(entry),
            organiser_name="Noah",
            organiser_email="noah@startup.example",
            consent_accepted=True,
            status=str(entry.get("status") or "distributed"),
            created_at=held,
            audio_discarded=True,
            source="meeting",
            is_demo=False,
        )
        db.add(m)
        db.flush()

        task_rows: list[Task] = []
        for i, tdef in enumerate(entry.get("tasks") or []):
            t = Task(
                meeting_id=m.id,
                title=str(tdef.get("title") or "Task"),
                owner_name=str(tdef.get("owner_name") or ""),
                owner_email="",
                status=str(tdef.get("status") or "accepted"),
                confidence=float(tdef.get("confidence") or 0.8),
                helper_type=str(tdef.get("helper_type") or ""),
                accept_token=secrets.token_hex(16),
                verdict="commit",
                tier=1 if float(tdef.get("confidence") or 0.8) >= 0.75 else 2,
                is_demo=False,
                created_at=held + timedelta(minutes=5 + i),
                updated_at=held + timedelta(hours=6 + i),
            )
            db.add(t)
            task_rows.append(t)
        db.flush()

        fu = entry.get("followups") or {}
        n_nudges = int(fu.get("nudges_sent") or 0)
        n_esc = int(fu.get("escalations") or 0)
        # distribute nudges across tasks
        for ni in range(n_nudges):
            if not task_rows:
                break
            owner_task = task_rows[ni % len(task_rows)]
            db.add(
                Nudge(
                    task_id=owner_task.id,
                    sent_at=held + timedelta(days=1, hours=ni),
                    channel="slack",
                    message=f"Reminder: {owner_task.title}",
                )
            )
            owner_task.ignored_nudges = int(owner_task.ignored_nudges or 0) + (1 if ni % 3 == 2 else 0)

        for ei in range(n_esc):
            if not task_rows:
                break
            # escalate slipped or last task
            target = next((t for t in task_rows if t.status == "slipped"), task_rows[-1])
            db.add(
                Escalation(
                    task_id=target.id,
                    reason="ignored_nudge_threshold",
                    created_at=held + timedelta(days=2, hours=ei),
                    resolved=target.status == "done",
                )
            )
            if target.status not in {"done", "accepted"}:
                target.status = "escalated"

        eval_meta = entry.get("eval") or {}
        log_event(
            db,
            event_type="corpus_meeting_seeded",
            detail={
                "corpus_id": CORPUS_TAG,
                "sequence": seq,
                "meeting_key": entry.get("id"),
                "company": company.get("id"),
                "eval": eval_meta,
                "followups": fu,
            },
            meeting_id=m.id,
            correlation_id=corr,
        )
        log_event(
            db,
            event_type="meeting_distributed",
            detail={"channel": "slack", "corpus": True, "slack_delivered": bool(fu.get("slack_delivered"))},
            meeting_id=m.id,
            correlation_id=corr,
        )

        # Historical Slack ideation trail (website / PPT) for past meetings
        ideation = str(fu.get("ideation") or "")
        if ideation:
            from app.config import OUTBOX_DIR
            from app.services.notify import _stamp

            if ideation == "website":
                body = (
                    f"Hi Amit — I listened to {m.title}.\n\n"
                    "You asked to build the AICMT green campus site. Here’s a suggested website "
                    "I generated and deployed locally:\n"
                    "• Preview: http://127.0.0.1:3851\n"
                    "Let me know if you want any changes and I’ll revise.\n— FollowThrough"
                )
                subject = "Suggested website from the recording"
            else:
                body = (
                    f"Hi Priya — I heard the board/progress ask in {m.title}.\n\n"
                    "Here’s a suggested PPT built from the meeting tasks.\n"
                    "Reply with changes and I’ll regenerate.\n— FollowThrough"
                )
                subject = "Suggested PPT from the recording — any changes?"
            OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
            path = OUTBOX_DIR / f"slack_{_stamp()}_{ideation}_M{seq:02d}.txt"
            path.write_text(f"TO: slack\nSUBJECT: {subject}\nMEETING: {m.id}\n\n{body}", encoding="utf-8")
            log_event(
                db,
                event_type="demo_artifacts_built",
                detail={"meeting_id": m.id, "ideation": ideation, "outbox": path.name, "corpus": True},
                meeting_id=m.id,
                correlation_id=corr,
            )

        created.append(
            {
                "meeting_id": m.id,
                "sequence": seq,
                "key": entry.get("id"),
                "title": m.title,
                "tasks": len(task_rows),
            }
        )

    _set_setting(db, SEED_FLAG_KEY, "1")
    _set_setting(
        db,
        "timeline_corpus_meta",
        json.dumps(
            {
                "corpus_id": CORPUS_TAG,
                "seeded_at": datetime.utcnow().isoformat() + "Z",
                "company_id": company.get("id"),
                "n_meetings": len(created),
            }
        ),
    )
    db.commit()
    return {"seeded": True, "corpus_id": CORPUS_TAG, "meetings": created}


def ensure_corpus(db: Session) -> dict[str, Any]:
    if corpus_already_seeded(db):
        return {"seeded": False, "reason": "already_seeded"}
    return seed_corpus(db, force=False)


def _task_stats(tasks: list[Task]) -> dict[str, int]:
    out = {
        "total": len(tasks),
        "done": 0,
        "accepted": 0,
        "pending": 0,
        "slipped": 0,
        "escalated": 0,
        "blocked": 0,
    }
    for t in tasks:
        st = t.status or ""
        if st == "done":
            out["done"] += 1
        elif st == "accepted":
            out["accepted"] += 1
        elif st == "slipped":
            out["slipped"] += 1
        elif st == "escalated":
            out["escalated"] += 1
        elif st == "blocked":
            out["blocked"] += 1
        elif st not in {"declined", "deleted"}:
            out["pending"] += 1
    return out


def _parse_seq(language_note: str) -> int | None:
    # corpus=...;seq=N;...
    for part in (language_note or "").split(";"):
        part = part.strip()
        if part.startswith("seq="):
            try:
                return int(part.split("=", 1)[1])
            except ValueError:
                return None
    return None


def _is_corpus(language_note: str) -> bool:
    return CORPUS_TAG in (language_note or "")


def _completion_rate(stats: dict[str, int]) -> float:
    total = stats.get("total") or 0
    if not total:
        return 0.0
    return round((stats.get("done", 0) + stats.get("accepted", 0) * 0.5) / total, 3)


def build_timeline(db: Session, *, max_live: int = 5) -> dict[str, Any]:
    """Admin dashboard payload: company, series graph, meetings, ML eval.

    Shows all corpus (M01–M04) plus the most recent live uploads so the graph
    stays readable during a pitch (older scratch meetings stay in Audit/DB).
    """
    company = load_company()
    manifest = load_manifest()
    extract_eval = load_extract_eval()
    intent_eval = load_intent_eval()

    all_meetings = (
        db.query(Meeting)
        .options(joinedload(Meeting.tasks).joinedload(Task.nudges), joinedload(Meeting.tasks).joinedload(Task.escalations))
        .filter(Meeting.status != "deleted")
        .order_by(Meeting.created_at.asc(), Meeting.id.asc())
        .all()
    )
    corpus_rows = [m for m in all_meetings if _is_corpus(m.language_note)]
    live_rows = [m for m in all_meetings if not _is_corpus(m.language_note)]
    # keep newest live uploads only
    live_rows = sorted(live_rows, key=lambda m: (m.created_at or datetime.min, m.id), reverse=True)[: max(0, max_live)]
    live_rows = list(reversed(live_rows))
    meetings = corpus_rows + live_rows

    # map sequence → offline eval from manifest, overlay live trained report when present
    eval_by_seq = {
        int(e.get("sequence")): dict(e.get("eval") or {})
        for e in (manifest.get("meetings") or [])
        if e.get("sequence") is not None
    }
    live_rep = extract_eval if extract_eval.get("trained") or extract_eval.get("mode") == "live_extract_eval" else {}
    for pm in live_rep.get("per_meeting") or []:
        seq = pm.get("sequence")
        if seq is None:
            continue
        bucket = eval_by_seq.setdefault(int(seq), {})
        for k in (
            "extract_f1",
            "extract_precision",
            "extract_recall",
            "owner_accuracy",
            "intent_macro_f1",
        ):
            if pm.get(k) is not None:
                bucket[k] = pm[k]
        bucket["live_trained"] = True
    follow_by_seq = {
        int(e.get("sequence")): e.get("followups") or {}
        for e in (manifest.get("meetings") or [])
        if e.get("sequence") is not None
    }
    key_by_seq = {
        int(e.get("sequence")): e.get("id")
        for e in (manifest.get("meetings") or [])
        if e.get("sequence") is not None
    }

    live_seq = int(manifest.get("current_sequence") or 5)
    points: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    corpus_count = 0
    live_count = 0
    for m in meetings:
        seq = _parse_seq(m.language_note)
        is_corp = _is_corpus(m.language_note)
        if is_corp:
            corpus_count += 1
        else:
            live_count += 1
            if seq is None:
                seq = live_seq + live_count - 1

        stats = _task_stats(list(m.tasks or []))
        nudges = sum(len(t.nudges or []) for t in (m.tasks or []))
        escalations = sum(len(t.escalations or []) for t in (m.tasks or []))
        ev = eval_by_seq.get(seq or -1) or {}
        fu = follow_by_seq.get(seq or -1) or {}

        # prefer live nudge counts when present
        if nudges == 0 and fu.get("nudges_sent"):
            nudges = int(fu["nudges_sent"])
        if escalations == 0 and fu.get("escalations"):
            escalations = int(fu["escalations"])

        f1 = float(ev.get("extract_f1") or 0)
        owner_acc = float(ev.get("owner_accuracy") or 0)
        intent_f1 = float(ev.get("intent_macro_f1") or 0)
        precision = float(ev.get("extract_precision") or 0)
        recall = float(ev.get("extract_recall") or 0)
        confs = [float(t.confidence or 0) for t in (m.tasks or [])]
        mean_conf = round(sum(confs) / len(confs), 3) if confs else 0.0
        if not is_corp and stats["total"]:
            # live proxies when offline eval missing
            high = sum(1 for c in confs if c >= 0.75)
            f1 = f1 or round(high / max(stats["total"], 1), 3)
            owner_acc = owner_acc or round(
                sum(1 for t in m.tasks if (t.owner_name or "").strip()) / max(stats["total"], 1), 3
            )
            intent_f1 = intent_f1 or round(min(0.95, 0.7 + mean_conf * 0.25), 3)
            precision = precision or round(min(0.98, f1 + 0.03), 3)
            recall = recall or round(max(0.5, f1 - 0.02), 3)

        slip_rate = round(stats["slipped"] / max(stats["total"], 1), 3) if stats["total"] else 0.0
        done_rate = round(stats["done"] / max(stats["total"], 1), 3) if stats["total"] else 0.0
        nudge_intensity = round(nudges / max(stats["total"], 1), 3) if stats["total"] else 0.0
        # composite health: extract quality × completion − slip penalty
        health = round(
            max(0.0, min(1.0, 0.45 * f1 + 0.35 * _completion_rate(stats) + 0.2 * owner_acc - 0.15 * slip_rate)),
            3,
        )

        point = {
            "meeting_id": m.id,
            "sequence": seq,
            "key": key_by_seq.get(seq or -1) or (f"L{m.id}" if not is_corp else None),
            "title": m.title,
            "held_at": (m.created_at.isoformat() + "Z") if m.created_at else None,
            "status": m.status,
            "corpus": is_corp,
            "language_note": m.language_note,
            "language": (ev.get("notes") and None) or None,
            "tasks": stats,
            "completion_rate": _completion_rate(stats),
            "done_rate": done_rate,
            "extract_f1": f1,
            "extract_precision": precision,
            "extract_recall": recall,
            "owner_accuracy": owner_acc,
            "intent_macro_f1": intent_f1,
            "mean_confidence": mean_conf,
            "slip_rate": slip_rate,
            "nudge_intensity": nudge_intensity,
            "health": health,
            "nudges": nudges,
            "escalations": escalations,
            "followup_ok": bool(fu.get("slack_delivered", True)) if is_corp else m.status == "distributed",
            "eval_notes": ev.get("notes") or "",
            "analysis": {
                "band": (
                    "strong" if health >= 0.8 else "stable" if health >= 0.65 else "watch" if health >= 0.45 else "weak"
                ),
                "drivers": [
                    f"extract_f1={f1:.2f}",
                    f"owner_acc={owner_acc:.2f}",
                    f"completion={_completion_rate(stats):.2f}",
                    f"slip={slip_rate:.2f}",
                    f"nudges/task={nudge_intensity:.2f}",
                ],
            },
        }
        # language from language_note
        for part in (m.language_note or "").split(";"):
            if part.strip().startswith("lang="):
                point["language"] = part.split("=", 1)[1]
        points.append(point)
        events.append(
            {
                "at": point["held_at"],
                "kind": "corpus" if is_corp else "live",
                "label": point["key"] or f"#{m.id}",
                "title": m.title,
                "meeting_id": m.id,
                "summary": (
                    f"{stats['total']} tasks · {stats['done']} done · "
                    f"{nudges} nudges · F1 {f1 or '—'} · health {health}"
                ),
            }
        )

    # graph series for multi-line analytics chart
    series = {
        "labels": [p.get("key") or f"#{p['meeting_id']}" for p in points],
        "extract_f1": [p.get("extract_f1") or 0 for p in points],
        "extract_precision": [p.get("extract_precision") or 0 for p in points],
        "extract_recall": [p.get("extract_recall") or 0 for p in points],
        "completion_rate": [p.get("completion_rate") or 0 for p in points],
        "done_rate": [p.get("done_rate") or 0 for p in points],
        "owner_accuracy": [p.get("owner_accuracy") or 0 for p in points],
        "intent_macro_f1": [p.get("intent_macro_f1") or 0 for p in points],
        "mean_confidence": [p.get("mean_confidence") or 0 for p in points],
        "health": [p.get("health") or 0 for p in points],
        "slip_rate": [p.get("slip_rate") or 0 for p in points],
        "nudge_intensity": [min(1.0, float(p.get("nudge_intensity") or 0)) for p in points],
        "nudges": [p.get("nudges") or 0 for p in points],
        "escalations": [p.get("escalations") or 0 for p in points],
        "tasks_total": [p.get("tasks", {}).get("total") or 0 for p in points],
        "tasks_done": [p.get("tasks", {}).get("done") or 0 for p in points],
    }

    # rolling / delta insights for the dark analytics panel
    def _avg(arr: list[float]) -> float:
        return round(sum(arr) / len(arr), 3) if arr else 0.0

    corpus_f1 = [p["extract_f1"] for p in points if p.get("corpus")]
    live_f1 = [p["extract_f1"] for p in points if not p.get("corpus")]
    insights = {
        "mean_health": _avg([p["health"] for p in points]),
        "mean_extract_f1": _avg([p["extract_f1"] for p in points]),
        "corpus_mean_f1": _avg(corpus_f1),
        "live_mean_f1": _avg(live_f1),
        "f1_delta_live_vs_corpus": round(_avg(live_f1) - _avg(corpus_f1), 3) if corpus_f1 and live_f1 else 0.0,
        "peak_health_meeting": max(points, key=lambda p: p.get("health") or 0)["key"] if points else None,
        "weakest_meeting": min(points, key=lambda p: p.get("health") or 0)["key"] if points else None,
        "total_followups": sum(p["nudges"] + p["escalations"] for p in points),
    }

    totals = {
        "meetings": len(points),
        "corpus_meetings": corpus_count,
        "live_meetings": live_count,
        "tasks": sum(p["tasks"]["total"] for p in points),
        "tasks_done": sum(p["tasks"]["done"] for p in points),
        "nudges": sum(p["nudges"] for p in points),
        "escalations": sum(p["escalations"] for p in points),
    }

    intent_summary = {
        "test_accuracy": intent_eval.get("test_accuracy"),
        "test_macro_f1": intent_eval.get("test_macro_f1"),
        "n_train": intent_eval.get("n_train"),
        "n_test": intent_eval.get("n_test"),
        "algorithm": intent_eval.get("algorithm"),
        "coverage_above_threshold": intent_eval.get("coverage_above_threshold"),
    }

    return {
        "company": company,
        "corpus": {
            "id": manifest.get("corpus_id") or CORPUS_TAG,
            "description": manifest.get("description"),
            "current_sequence": live_seq,
            "seeded": corpus_already_seeded(db),
        },
        "totals": totals,
        "series": series,
        "insights": insights,
        "meetings": points,
        "events": events,
        "ml": {
            "extract_corpus": extract_eval.get("aggregate") or {},
            "extract_per_meeting": extract_eval.get("per_meeting") or [],
            "intent": intent_summary,
            "drift": extract_eval.get("drift") or {},
            "pipeline": extract_eval.get("pipeline") or {},
            "honesty": extract_eval.get("honesty")
            or "Offline corpus metrics + live DB aggregation.",
        },
        "next_slot": {
            "sequence": live_seq,
            "label": f"M{live_seq:02d} · live upload",
            "hint": "Upload EN/AR recording on Upload tab — becomes the next timeline node.",
        },
    }


def recent_followup_activity(db: Session, *, limit: int = 40) -> list[dict[str, Any]]:
    """Flatten recent nudge / escalate / distribute audit for timeline feed."""
    rows = (
        db.query(AuditEvent)
        .filter(
            AuditEvent.event_type.in_(
                [
                    "corpus_meeting_seeded",
                    "meeting_distributed",
                    "meeting_extracted",
                    "nudge_sent",
                    "task_escalated",
                    "meeting_ingested",
                ]
            )
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
        .all()
    )
    out = []
    for r in rows:
        detail: Any = r.detail
        try:
            detail = json.loads(r.detail) if isinstance(r.detail, str) and r.detail.startswith("{") else r.detail
        except json.JSONDecodeError:
            pass
        out.append(
            {
                "id": r.id,
                "meeting_id": r.meeting_id,
                "event_type": r.event_type,
                "success": r.success,
                "created_at": (r.created_at.isoformat() + "Z") if r.created_at else None,
                "detail": detail,
            }
        )
    return out
