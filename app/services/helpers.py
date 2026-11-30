"""Helper plug-ins — local ML routes basic startup chores (not Cursor/Claude)."""

from __future__ import annotations

from typing import Any, Protocol


class HelperPlugin(Protocol):
    name: str
    implemented: bool

    def describe(self) -> dict[str, Any]: ...


class OutreachHelper:
    name = "outreach"
    implemented = True

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "implemented": True,
            "engine": "local-ml",
            "summary": "CSV contacts → drafts → approve → send → track (Slack/email)",
        }


class WebsiteHelper:
    name = "website"
    implemented = True

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "implemented": True,
            "engine": "local-ml",
            "summary": "CREATE_WEBSITE → AICMT green campus site pack + local preview :3851 + code path",
        }


class EmailAutomationHelper:
    name = "email_automation"
    implemented = True

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "implemented": True,
            "engine": "local-ml",
            "summary": "Draft partner/vendor emails — never silent-send; approve in Slack/Admin",
        }


class ProgressPptHelper:
    name = "progress_ppt"
    implemented = True

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "implemented": True,
            "engine": "local-ml",
            "summary": "Status PPT from tasks; optional Cursor/Claude hook for deep code only",
        }


class ScheduleFollowUpHelper:
    name = "schedule_followup"
    implemented = False

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "implemented": False,
            "summary": "Stub: propose times / calendar invite",
            "status": "plugin interface only",
        }


HELPERS: list[HelperPlugin] = [
    OutreachHelper(),
    WebsiteHelper(),
    EmailAutomationHelper(),
    ProgressPptHelper(),
    ScheduleFollowUpHelper(),
]


def list_helpers() -> list[dict[str, Any]]:
    return [h.describe() for h in HELPERS]
