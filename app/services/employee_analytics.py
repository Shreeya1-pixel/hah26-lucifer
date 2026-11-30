"""Per-employee performance, specialty, and completion trajectories."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models import Meeting, Task
from app.services.members import resolve_member, team_for
from app.services.timeline import _is_corpus, _parse_seq


def _hours(a: datetime | None, b: datetime | None) -> float | None:
    if not a or not b:
        return None
    return max(0.0, (b - a).total_seconds() / 3600.0)


def _specialty_from_task(t: Task) -> str:
    ht = (t.helper_type or "").strip().lower()
    title = (t.title or "").lower()
    if any(k in title for k in ("deck", "pitch", "ppt", "recap", "pdf", "board")):
        return "Decks & reporting"
    if ht == "outreach" or any(k in title for k in ("outreach", "email", "campaign", "social", "partner", "vendor")):
        return "Outreach & campaigns"
    if any(k in title for k in ("website", "aicmt", "landing", "deploy", "github", "staging", "api")):
        return "Website & engineering"
    if ht == "schedule" or any(k in title for k in ("schedule", "agenda", "sync", "follow-up", "book", "backlog")):
        return "Scheduling & ops"
    if any(k in title for k in ("review", "security")):
        return "Review & quality"
    if ht == "report":
        return "Decks & reporting"
    return "General execution"


def build_employee_analytics(db: Session, *, max_live: int = 5) -> dict[str, Any]:
    meetings = (
        db.query(Meeting)
        .options(joinedload(Meeting.tasks).joinedload(Task.nudges))
        .filter(Meeting.status != "deleted")
        .order_by(Meeting.created_at.asc(), Meeting.id.asc())
        .all()
    )
    corpus = [m for m in meetings if _is_corpus(m.language_note)]
    live = [m for m in meetings if not _is_corpus(m.language_note)]
    live = sorted(live, key=lambda m: (m.created_at or datetime.min, m.id), reverse=True)[:max_live]
    live = list(reversed(live))
    selected = corpus + live

    # meeting labels in order
    labels: list[str] = []
    meeting_meta: list[dict[str, Any]] = []
    for m in selected:
        seq = _parse_seq(m.language_note)
        key = f"M{seq:02d}" if seq and _is_corpus(m.language_note) else f"L{m.id}"
        if _is_corpus(m.language_note) and seq:
            key = f"M{seq:02d}"
        labels.append(key)
        meeting_meta.append({"key": key, "meeting_id": m.id, "corpus": _is_corpus(m.language_note), "title": m.title})

    by_owner: dict[str, dict[str, Any]] = {}

    for mi, m in enumerate(selected):
        key = labels[mi]
        for t in m.tasks or []:
            name = (t.owner_name or "").strip() or "Unassigned"
            slot = by_owner.setdefault(
                name,
                {
                    "name": name,
                    "team": team_for(name),
                    "role": (resolve_member(name) or {}).get("role", ""),
                    "tasks_total": 0,
                    "tasks_done": 0,
                    "tasks_accepted": 0,
                    "tasks_slipped": 0,
                    "tasks_escalated": 0,
                    "nudges": 0,
                    "cycle_hours": [],
                    "specialty_counts": defaultdict(int),
                    "per_meeting": {lb: {"assigned": 0, "done": 0, "hours": []} for lb in labels},
                    "helper_counts": defaultdict(int),
                },
            )
            slot["tasks_total"] += 1
            st = t.status or ""
            if st == "done":
                slot["tasks_done"] += 1
            elif st == "accepted":
                slot["tasks_accepted"] += 1
            elif st == "slipped":
                slot["tasks_slipped"] += 1
            elif st == "escalated":
                slot["tasks_escalated"] += 1
            slot["nudges"] += len(t.nudges or [])
            if t.helper_type:
                slot["helper_counts"][t.helper_type] += 1
            spec = _specialty_from_task(t)
            slot["specialty_counts"][spec] += 1
            hrs = _hours(t.created_at, t.updated_at) if st in {"done", "accepted"} else None
            if hrs is not None:
                slot["cycle_hours"].append(hrs)
                slot["per_meeting"][key]["hours"].append(hrs)
            slot["per_meeting"][key]["assigned"] += 1
            if st == "done":
                slot["per_meeting"][key]["done"] += 1

    employees: list[dict[str, Any]] = []
    for name, raw in by_owner.items():
        if name == "Unassigned":
            continue
        total = raw["tasks_total"] or 1
        specs = sorted(raw["specialty_counts"].items(), key=lambda x: -x[1])
        best = specs[0][0] if specs else "General execution"
        cycles = raw["cycle_hours"]
        median_h = sorted(cycles)[len(cycles) // 2] if cycles else None
        mean_h = sum(cycles) / len(cycles) if cycles else None
        traj_completion = []
        traj_hours = []
        for lb in labels:
            pm = raw["per_meeting"][lb]
            assigned = pm["assigned"]
            done = pm["done"]
            traj_completion.append(round(done / assigned, 3) if assigned else None)
            hrs = pm["hours"]
            traj_hours.append(round(sum(hrs) / len(hrs), 2) if hrs else None)

        completion = round(raw["tasks_done"] / total, 3)
        reliability = round(
            (raw["tasks_done"] + 0.5 * raw["tasks_accepted"]) / total - 0.2 * (raw["tasks_slipped"] / total),
            3,
        )
        employees.append(
            {
                "name": name,
                "team": raw["team"],
                "role": raw["role"],
                "best_at": best,
                "specialty_mix": [{"label": k, "count": v} for k, v in specs[:4]],
                "tasks_total": raw["tasks_total"],
                "tasks_done": raw["tasks_done"],
                "completion_rate": completion,
                "reliability": max(0.0, min(1.0, reliability)),
                "median_cycle_hours": round(median_h, 2) if median_h is not None else None,
                "mean_cycle_hours": round(mean_h, 2) if mean_h is not None else None,
                "nudges": raw["nudges"],
                "nudge_per_task": round(raw["nudges"] / total, 2),
                "trajectory": {
                    "labels": labels,
                    "completion": traj_completion,
                    "cycle_hours": traj_hours,
                },
                "helpers": dict(raw["helper_counts"]),
            }
        )

    employees.sort(key=lambda e: (-(e["reliability"] or 0), -e["tasks_done"], e["name"]))

    # team rollups
    teams: dict[str, dict[str, Any]] = {}
    for e in employees:
        tm = teams.setdefault(e["team"] or "Unassigned", {"team": e["team"], "people": 0, "done": 0, "total": 0})
        tm["people"] += 1
        tm["done"] += e["tasks_done"]
        tm["total"] += e["tasks_total"]
    team_list = []
    for tm in teams.values():
        team_list.append(
            {
                **tm,
                "completion_rate": round(tm["done"] / tm["total"], 3) if tm["total"] else 0.0,
            }
        )

    return {
        "meeting_labels": labels,
        "meetings": meeting_meta,
        "employees": employees,
        "teams": team_list,
        "top_performers": employees[:3],
        "fastest": sorted(
            [e for e in employees if e.get("median_cycle_hours") is not None],
            key=lambda e: e["median_cycle_hours"] or 999,
        )[:3],
    }
