"""Bot replies into a conversation — real Slack (chat.postMessage) or the simulated UI.

Both paths store the reply (text + Block Kit blocks) as a ConversationMessage so
the dashboard shows exactly what Slack received. Interactive buttons carry an
``action_id`` + ``value`` handled by ``workspace.handle_action`` for BOTH the
real ``/api/slack/interactions`` endpoint and the simulated UI.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models import Artifact, Conversation, ConversationMessage, Task
from app.services import slack_client
from app.services.intel import execution as ex

MODE_BADGE = {"AI_EXECUTE": "🤖 AI_EXECUTE", "AI_ASSIST": "🧩 AI_ASSIST", "HUMAN_EXECUTE": "🙋 HUMAN_EXECUTE"}


def button(text: str, action_id: str, value: str, *, style: str | None = None, url: str | None = None) -> dict[str, Any]:
    b: dict[str, Any] = {"type": "button", "text": {"type": "plain_text", "text": text[:75]}, "action_id": action_id, "value": value}
    if style:
        b["style"] = style
    if url:
        b["url"] = url
    return b


def section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}


def context_block(text: str) -> dict[str, Any]:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text[:2900]}]}


def actions(*elements: dict[str, Any]) -> dict[str, Any]:
    return {"type": "actions", "elements": [e for e in elements if e][:25]}


def mention(task: Task) -> str:
    uid = task.owner_slack_id
    if uid and not uid.endswith("_DEMO"):
        return f"<@{uid}>"
    return f"*{task.owner_name or 'Unassigned'}*"


def task_card(db: Session, task: Task) -> list[dict[str, Any]]:
    route = ex.route_task(db, task)
    due = task.deadline.strftime("%a %d %b, %H:%M") if task.deadline else "_no deadline — please set one_"
    tmpl = route.get("template") or "—"
    conf = f"{task.category_confidence:.0%}" if task.category_confidence else "—"
    lines = [
        f"*#{task.id} · {task.title}*",
        f"Owner: {mention(task)} · Due: {due}",
        f"Type: `{task.category}` (ML {conf}) · {MODE_BADGE.get(route['mode'], route['mode'])}"
        + (f" · template `{tmpl}`" if route.get("kind") else ""),
    ]
    if route.get("missing"):
        lines.append(f"⚠️ Missing: {', '.join(route['missing'])} — reply in this thread and I'll pick it up.")
    if task.status == "awaiting_clarification" and "deadline" in (task.unclear_fields or ""):
        lines.append("⚠️ When is this due?")
    blocks = [section("\n".join(lines))]
    btns = []
    if route["kind"] in {"presentation", "website", "document", "email", "spreadsheet"}:
        btns.append(button("Execute", "ft_execute", str(task.id), style="primary"))
        btns.append(button("Assign manually", "ft_assign_manual", str(task.id)))
    else:
        btns.append(button("Accept", "ft_accept", str(task.id), style="primary"))
        btns.append(button("Mark done", "ft_done", str(task.id)))
    blocks.append(actions(*btns))
    return blocks


def artifact_card(db: Session, a: Artifact, *, note: str = "") -> list[dict[str, Any]]:
    d = ex.artifact_to_dict(db, a)
    task = db.get(Task, a.task_id)
    v = d["validation"]
    label = {"presentation": "Presentation", "website": "Website", "document": "Document", "email": "Email draft", "spreadsheet": "Spreadsheet"}.get(a.kind, a.kind)
    head = f"*{label} v{a.version} ready for review* — {mention(task)}\n_{task.title}_"
    detail = []
    if a.kind == "presentation":
        detail.append(f"{v.get('slides', '?')} slides · {v.get('charts', 0)} chart(s)")
    if a.kind == "website":
        detail.append(f"sections: {', '.join(v.get('sections', []))}")
        detail.append("_Local preview served by FollowThrough — not deployed to the internet._")
    if a.kind == "email":
        c = d["content"].get("render", {})
        detail.append(f"To: {c.get('to_name')} · Subject: _{c.get('subject')}_ · *not sent* (needs approval + address)")
    if a.kind == "document":
        detail.append(f"sections: {', '.join(v.get('headings', [])[:6])}")
    render = d["content"].get("render", {})
    if isinstance(render, dict) and render.get("note"):
        detail.append(f"ℹ️ {render['note']}")
    detail.append(f"template `{a.template_id}` · generated {a.generated_by} · LLM calls: {a.llm_calls} · validation {'✅' if v.get('ok') else '❌ ' + '; '.join(v.get('errors', []))}")
    if note:
        detail.append(note)
    blocks = [section(head), context_block("\n".join(detail))]
    urls = d["urls"]
    blocks.append(actions(
        button("Preview", "ft_preview", str(a.id), url=urls.get("preview_page")),
        button("Download", "ft_download", str(a.id), url=urls["download"]),
        button("Approve & complete", "ft_approve", str(a.id), style="primary"),
        button("Request changes", "ft_request_changes", str(a.id)),
        button("Regenerate", "ft_regenerate", str(a.id)),
        button("Assign manually", "ft_assign_manual", str(a.task_id)),
    ))
    return blocks


def post(
    db: Session,
    conv: Conversation,
    text: str,
    blocks: list[dict[str, Any]] | None = None,
    *,
    reply_ts: str = "",
) -> dict[str, Any]:
    """Store + deliver a bot message. Real Slack only for non-simulated conversations."""
    delivery = "simulated"
    result: dict[str, Any] = {"ok": True, "via": "simulated"}
    if not conv.simulated:
        cfg = slack_client.get_slack_config(db)
        token = cfg["bot_token"]
        if token.startswith("xoxb-"):
            result = slack_client.post_message(token, channel=conv.channel_id, text=text, blocks=blocks, thread_ts=conv.thread_ts or reply_ts or None)
            delivery = "slack_api" if result.get("ok") else f"slack_error:{result.get('error')}"
        else:
            delivery = "outbox (no bot token)"
            slack_client._outbox("conversation", json.dumps({"channel": conv.channel_id, "text": text, "blocks": blocks}, indent=2))
    msg = ConversationMessage(
        conversation_id=conv.id,
        user_id="FOLLOWTHROUGH",
        user_name="FollowThrough",
        text=text,
        ts=result.get("ts") or "",
        is_bot=True,
        blocks_json=json.dumps(blocks or [], ensure_ascii=False),
        delivery=delivery,
    )
    db.add(msg)
    db.flush()
    return {"message_id": msg.id, "delivery": delivery, "result": result}
