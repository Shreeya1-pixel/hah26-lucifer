"""Demo team roster: name → email / Slack user ID (sample_data/members.json)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import ROOT

MEMBERS_PATH = ROOT / "sample_data" / "members.json"


@lru_cache(maxsize=1)
def load_roster() -> dict[str, Any]:
    if not MEMBERS_PATH.exists():
        return {"main_channel": "#team-followthrough", "members": [], "teams": {}}
    data = json.loads(MEMBERS_PATH.read_text(encoding="utf-8"))
    # bust cache when file changes
    return data


def clear_roster_cache() -> None:
    load_roster.cache_clear()


def main_channel() -> str:
    return str(load_roster().get("main_channel") or "#team-followthrough")


def members() -> list[dict[str, str]]:
    clear_roster_cache()
    return list(load_roster().get("members") or [])


def teams() -> dict[str, list[str]]:
    clear_roster_cache()
    raw = load_roster().get("teams") or {}
    return {str(k): list(v) for k, v in raw.items()}


def team_for(name_or_email: str) -> str:
    m = resolve_member(name_or_email)
    if m and m.get("team"):
        return str(m["team"])
    name = (m or {}).get("name") or name_or_email
    for team, names in teams().items():
        if any(str(n).lower() == str(name).lower() for n in names):
            return team
    return "Unassigned"


def resolve_member(name_or_email: str) -> dict[str, str] | None:
    key = (name_or_email or "").strip().lower()
    if not key:
        return None
    for m in members():
        if m.get("name", "").lower() == key:
            return m
        if m.get("email", "").lower() == key:
            return m
        if key.split("@")[0] and m.get("name", "").lower().startswith(key.split("@")[0]):
            return m
    # first-name match
    first = key.split()[0] if key else ""
    for m in members():
        if m.get("name", "").lower().split()[0] == first:
            return m
    return None


def email_to_slack_map() -> dict[str, str]:
    return {
        m["email"]: m["slack_user_id"]
        for m in members()
        if m.get("email") and m.get("slack_user_id") and not str(m["slack_user_id"]).endswith("_DEMO")
    }


def slack_id_for(name_or_email: str) -> str | None:
    m = resolve_member(name_or_email)
    if not m:
        return None
    uid = m.get("slack_user_id") or ""
    if not uid or uid.endswith("_DEMO"):
        return None  # placeholder — force channel/@mention or outbox until real IDs set
    return uid


def display_roster() -> list[dict[str, str]]:
    return [
        {
            "name": m.get("name", ""),
            "email": m.get("email", ""),
            "slack_user_id": m.get("slack_user_id", ""),
            "role": m.get("role", ""),
            "team": m.get("team") or team_for(m.get("name", "")),
            "ready": bool(m.get("slack_user_id") and not str(m["slack_user_id"]).endswith("_DEMO")),
        }
        for m in members()
    ]


def org_flowchart(tasks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Meeting → teams → people (+ task objects with id for admin edit)."""
    by_person: dict[str, list[dict[str, Any]]] = {}
    vague = {"someone", "somebody", "anyone", "anybody", "unassigned", "tbd", "unknown", ""}
    for t in tasks or []:
        owner = (t.get("owner_name") or "Unassigned").strip() or "Unassigned"
        if owner.lower() in vague:
            owner = "Unassigned"
        by_person.setdefault(owner, []).append(
            {
                "id": t.get("id"),
                "title": t.get("title") or "",
                "status": t.get("status") or "",
                "owner_name": owner,
                "owner_email": t.get("owner_email") or "",
                "helper_type": t.get("helper_type") or "",
            }
        )

    team_nodes = []
    for team_name, names in teams().items():
        people = []
        for name in names:
            people.append(
                {
                    "name": name,
                    "team": team_name,
                    "role": (resolve_member(name) or {}).get("role", ""),
                    "tasks": by_person.get(name, []),
                    "task_count": len(by_person.get(name, [])),
                }
            )
        team_nodes.append(
            {
                "team": team_name,
                "people": people,
                "task_count": sum(p["task_count"] for p in people),
            }
        )

    # orphans (tasks whose owner isn't on a named team)
    known = {n for names in teams().values() for n in names}
    orphans = [
        {"name": n, "team": "Unassigned", "role": "", "tasks": ts, "task_count": len(ts)}
        for n, ts in by_person.items()
        if n not in known
    ]
    return {
        "root": "Meeting",
        "flow": ["Meeting", "Teams", "People", "Tasks"],
        "teams": team_nodes,
        "orphans": orphans,
        "roster": [m.get("name") for m in members()],
        "totals": {
            "teams": len(team_nodes),
            "people": sum(len(t["people"]) for t in team_nodes),
            "tasks": sum(len(v) for v in by_person.values()),
        },
    }
