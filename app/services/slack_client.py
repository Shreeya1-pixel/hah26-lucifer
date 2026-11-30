"""Real Slack delivery: incoming webhook + Bot API (chat.postMessage / users.lookupByEmail)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import OUTBOX_DIR, settings
from app.models import AppSetting


def _stamp() -> str:
    return datetime.utcnow().strftime("%Y%m%dT%H%M%S%f")


def _outbox(kind: str, payload: str) -> str:
    path = OUTBOX_DIR / f"slack_{kind}_{_stamp()}.txt"
    path.write_text(payload, encoding="utf-8")
    return f"outbox:{path.name}"


def get_slack_config(db: Session | None = None) -> dict[str, str]:
    """Merge env defaults with DB settings + members.json email map."""
    from app.services.members import email_to_slack_map, main_channel

    roster_map = email_to_slack_map()
    env_map: dict[str, str] = {}
    try:
        env_map = json.loads(settings.slack_email_map or "{}")
    except json.JSONDecodeError:
        env_map = {}
    merged = {**roster_map, **env_map}

    cfg = {
        "webhook_url": settings.slack_webhook_url or "",
        "bot_token": settings.slack_bot_token or "",
        "default_channel": settings.slack_default_channel or main_channel(),
        "email_map": json.dumps(merged),
        "solo_demo": "1",
    }
    if db is not None:
        for row in db.query(AppSetting).filter(AppSetting.key.like("slack_%")).all():
            key = row.key.removeprefix("slack_")
            if key in cfg and row.value:
                cfg[key] = row.value
        # Re-merge members into whatever email_map is stored
        try:
            stored = json.loads(cfg["email_map"] or "{}")
        except json.JSONDecodeError:
            stored = {}
        cfg["email_map"] = json.dumps({**roster_map, **stored})
    return cfg


def save_slack_config(db: Session, data: dict[str, str]) -> dict[str, str]:
    allowed = {"webhook_url", "bot_token", "default_channel", "email_map", "solo_demo"}
    for k, v in data.items():
        if k not in allowed:
            continue
        row = db.query(AppSetting).filter(AppSetting.key == f"slack_{k}").one_or_none()
        if row is None:
            row = AppSetting(key=f"slack_{k}", value=v or "")
            db.add(row)
        else:
            row.value = v or ""
    db.commit()
    return get_slack_config(db)


def solo_demo_enabled(db: Session | None = None) -> bool:
    """One Slack login + separate chats per persona (default on for pitch demos)."""
    if db is None:
        return True
    raw = _get_setting(db, "slack_solo_demo")
    if raw == "":
        return True
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def status(db: Session | None = None) -> dict[str, Any]:
    cfg = get_slack_config(db)
    solo = solo_demo_enabled(db)
    return {
        "webhook_configured": bool(cfg["webhook_url"]),
        "bot_configured": bool(cfg["bot_token"].startswith("xoxb-")),
        "default_channel": cfg["default_channel"],
        "solo_demo": solo,
        "mode": (
            "bot+webhook"
            if cfg["bot_token"].startswith("xoxb-") and cfg["webhook_url"]
            else "bot"
            if cfg["bot_token"].startswith("xoxb-")
            else "webhook"
            if cfg["webhook_url"]
            else "outbox_only"
        ),
    }


def _email_to_user_id(token: str, email: str, email_map: str) -> str | None:
    try:
        mapping = json.loads(email_map or "{}")
        if email in mapping:
            return mapping[email]
    except json.JSONDecodeError:
        pass
    if not token.startswith("xoxb-") or not email:
        return None
    try:
        r = httpx.get(
            "https://slack.com/api/users.lookupByEmail",
            params={"email": email},
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        data = r.json()
        if data.get("ok"):
            return data["user"]["id"]
    except Exception:  # noqa: BLE001
        return None
    return None


def post_webhook(webhook_url: str, text: str, blocks: list | None = None) -> dict:
    payload: dict[str, Any] = {"text": text}
    if blocks:
        payload["blocks"] = blocks
    _outbox("webhook", json.dumps(payload, indent=2))
    if not webhook_url:
        return {"ok": False, "via": "outbox", "error": "no_webhook"}
    r = httpx.post(webhook_url, json=payload, timeout=15)
    body = (r.text or "").strip()
    if r.status_code >= 400 or body not in {"ok", ""}:
        # Slack often returns plain errors like messages_tab_disabled
        err = body or f"http_{r.status_code}"
        hint = ""
        if "messages_tab_disabled" in err:
            hint = (
                " Webhook is pointed at the app Messages tab, not a channel. "
                "In Slack app → Incoming Webhooks → Add New Webhook → pick #followthrough or #general."
            )
        return {"ok": False, "via": "webhook", "error": err, "hint": hint.strip()}
    return {"ok": True, "via": "webhook", "response": body or "ok"}


def post_message(
    token: str,
    *,
    channel: str,
    text: str,
    blocks: list | None = None,
    thread_ts: str | None = None,
) -> dict:
    payload: dict[str, Any] = {"channel": channel, "text": text}
    if blocks:
        payload["blocks"] = blocks
    if thread_ts:
        payload["thread_ts"] = thread_ts
    _outbox("api", json.dumps(payload, indent=2))
    if not token.startswith("xoxb-"):
        return {"ok": False, "via": "outbox", "error": "no_bot_token"}
    r = httpx.post(
        "https://slack.com/api/chat.postMessage",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        json=payload,
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        return {"ok": False, "via": "api", "error": data.get("error", "unknown")}
    return {"ok": True, "via": "api", "ts": data.get("ts"), "channel": data.get("channel")}


def open_dm(token: str, user_id: str) -> dict:
    """Open (or reuse) a 1:1 DM between the FollowThrough bot and a user."""
    _outbox("open_dm", json.dumps({"users": user_id}))
    if not token.startswith("xoxb-") or not user_id:
        return {"ok": False, "error": "no_bot_token_or_user"}
    r = httpx.post(
        "https://slack.com/api/conversations.open",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        json={"users": user_id},
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        return {"ok": False, "error": data.get("error", "unknown")}
    ch = (data.get("channel") or {}).get("id")
    return {"ok": True, "channel": ch}


def _api(token: str, method: str, **payload: Any) -> dict:
    r = httpx.post(
        f"https://slack.com/api/{method}",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        json=payload,
        timeout=20,
    )
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": f"http_{r.status_code}"}


def _slug(name: str) -> str:
    raw = "".join(ch.lower() if ch.isalnum() else "-" for ch in (name or "person"))
    while "--" in raw:
        raw = raw.replace("--", "-")
    return raw.strip("-")[:60] or "person"


def _person_channel_key(person: str) -> str:
    return f"slack_chat_channel::{_slug(person)}"


def _find_channel_id(token: str, name: str) -> str | None:
    """Look up a public channel by name (without #)."""
    cursor = None
    want = name.lstrip("#").lower()
    for _ in range(10):
        payload: dict[str, Any] = {"types": "public_channel", "limit": 200, "exclude_archived": True}
        if cursor:
            payload["cursor"] = cursor
        data = _api(token, "conversations.list", **payload)
        if not data.get("ok"):
            return None
        for ch in data.get("channels") or []:
            if (ch.get("name") or "").lower() == want:
                return ch.get("id")
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    return None


def ensure_person_chat(db: Session, *, person: str, token: str, home_channel: str) -> dict[str, Any]:
    """Create or reuse a *separate* Slack destination for one demo persona.

    Prefer a dedicated channel `#ft-{name}` (true separate chat).
    If the bot lacks channels:manage, fall back to a dedicated thread in the home channel.
    """
    person = _person_label("", person)
    channel_key = _person_channel_key(person)
    thread_key = f"slack_thread::{person.lower()}"
    existing_ch = _get_setting(db, channel_key)
    if existing_ch:
        return {"ok": True, "via": "channel", "channel": existing_ch, "person": person, "reused": True}

    chan_name = f"ft-{_slug(person)}"
    created = _api(token, "conversations.create", name=chan_name, is_private=False)
    channel_id = None
    via = "channel"
    note = ""
    if created.get("ok"):
        channel_id = (created.get("channel") or {}).get("id")
    elif created.get("error") == "name_taken":
        channel_id = _find_channel_id(token, chan_name)
        note = "name_taken_joined"
    elif created.get("error") in {"missing_scope", "not_allowed_token_type", "restricted_action"}:
        # No channel-create scope — use a dedicated thread (still a separate chat thread).
        via = "thread"
        note = created.get("error") or "missing_scope"
    else:
        via = "thread"
        note = created.get("error") or "create_failed"

    if channel_id:
        _api(token, "conversations.join", channel=channel_id)
        topic = _api(
            token,
            "conversations.setTopic",
            channel=channel_id,
            topic=f"FollowThrough demo chat for {person} (solo demo — one Slack login)",
        )
        root = post_message(
            token,
            channel=channel_id,
            text=(
                f"💬 *FollowThrough → {person}*\n"
                f"_Dedicated demo chat for this owner. Tasks & buttons land here._"
            ),
        )
        _set_setting(db, channel_key, channel_id)
        return {
            "ok": True,
            "via": "channel",
            "channel": channel_id,
            "channel_name": f"#{chan_name}",
            "person": person,
            "root": root,
            "topic_ok": topic.get("ok"),
            "note": note,
        }

    # Thread fallback in home channel
    existing_ts = _get_setting(db, thread_key)
    if existing_ts:
        return {
            "ok": True,
            "via": "thread",
            "channel": home_channel,
            "thread_ts": existing_ts,
            "person": person,
            "reused": True,
            "note": note,
        }
    root = post_message(
        token,
        channel=home_channel,
        text=(
            f"💬 *FollowThrough → {person}*\n"
            f"_Personal demo thread — open this thread for {person}'s tasks "
            f"(solo demo: no second Slack login needed)._"
        ),
    )
    if root.get("ok") and root.get("ts"):
        _set_setting(db, thread_key, root["ts"])
        return {
            "ok": True,
            "via": "thread",
            "channel": home_channel,
            "thread_ts": root["ts"],
            "person": person,
            "root": root,
            "note": note,
            "hint": (
                "Separate *threads* created. For fully separate channels, add Bot scope "
                "`channels:manage`, reinstall the app, then click Create demo profiles again."
            ),
        }
    return {"ok": False, "person": person, "error": root.get("error") or note or "setup_failed"}


_DEMO_BOT_SCOPES = (
    "chat:write",
    "chat:write.public",
    "channels:manage",
    "channels:join",
    "channels:read",
    "im:write",
    "users:read",
    "users:read.email",
)


def _resolve_home_channel(token: str, preferred: str) -> dict[str, Any]:
    """Resolve #name → channel id when scopes allow; else return preferred as-is."""
    name = (preferred or "").lstrip("#") or "general"
    listed = _api(
        token,
        "conversations.list",
        types="public_channel,private_channel",
        limit=200,
        exclude_archived=True,
    )
    if listed.get("ok"):
        for ch in listed.get("channels") or []:
            if (ch.get("name") or "").lower() == name.lower():
                cid = ch.get("id")
                _api(token, "conversations.join", channel=cid)
                return {"ok": True, "channel": cid, "name": f"#{ch.get('name')}", "via": "list"}
        # Prefer any channel the bot is already in
        for ch in listed.get("channels") or []:
            if ch.get("is_member"):
                return {
                    "ok": True,
                    "channel": ch.get("id"),
                    "name": f"#{ch.get('name')}",
                    "via": "member",
                }
        # Create preferred home channel
        created = _api(token, "conversations.create", name=name.replace(" ", "-").lower()[:80])
        if created.get("ok"):
            cid = (created.get("channel") or {}).get("id")
            return {"ok": True, "channel": cid, "name": f"#{name}", "via": "created"}
        return {
            "ok": False,
            "error": created.get("error") or "no_home_channel",
            "needed": (created.get("response_metadata") or {}).get("scopes")
            or listed.get("needed"),
        }

    return {
        "ok": False,
        "error": listed.get("error") or "cannot_list_channels",
        "needed": listed.get("needed"),
        "provided": listed.get("provided"),
    }


def setup_demo_profiles(db: Session) -> dict[str, Any]:
    """One-click solo demo: separate Slack chat/thread per roster member. No multi-login."""
    from app.services.members import members, main_channel

    cfg = get_slack_config(db)
    token = cfg["bot_token"]
    if not token.startswith("xoxb-"):
        return {
            "ok": False,
            "error": "bot_token_required",
            "hint": "Paste an xoxb- bot token first, then create demo profiles.",
        }

    save_slack_config(db, {"solo_demo": "1"})
    preferred = cfg["default_channel"] or main_channel()
    auth = _api(token, "auth.test")
    home_info = _resolve_home_channel(token, preferred)
    home = home_info.get("channel") or preferred

    scope_fix = None
    if not home_info.get("ok"):
        scope_fix = {
            "error": home_info.get("error"),
            "needed": home_info.get("needed") or ", ".join(_DEMO_BOT_SCOPES),
            "provided": home_info.get("provided"),
            "oauth_url": "https://api.slack.com/apps",
            "add_scopes": list(_DEMO_BOT_SCOPES),
            "then": [
                "Slack app → OAuth & Permissions → Bot Token Scopes → add the scopes listed",
                "Click Reinstall to Workspace (new xoxb- token if rotated) → paste token in FollowThrough",
                "In Slack: /invite @follow to your channel (or rely on channels:manage to create #ft-*)",
                "Click Create demo profiles again",
            ],
        }
        # Still useful: labeled webhook “profile cards” so the pitch isn’t blocked
        if cfg["webhook_url"]:
            lines = [
                "*FollowThrough solo demo profiles*",
                "_One Slack login — separate chats per person once bot scopes are added._",
                "",
            ]
            for m in members():
                lines.append(f"• *{m.get('name')}* — dedicated chat `{m.get('role') or ''}`")
            lines.append("")
            lines.append(
                "Finish setup: add bot scopes `channels:manage`, `channels:read`, "
                "`channels:join`, `chat:write`, `im:write` → Reinstall → Create demo profiles."
            )
            wh = post_webhook(cfg["webhook_url"], "\n".join(lines))
            scope_fix["webhook_notice"] = wh
        return {
            "ok": False,
            "solo_demo": True,
            "error": "missing_bot_scopes",
            "auth": {"ok": auth.get("ok"), "user": auth.get("user"), "team": auth.get("team")},
            "home_channel": preferred,
            "scope_fix": scope_fix,
            "profiles": [],
            "summary": {"channels": 0, "threads": 0, "failed": 0},
            "how_to_view": "Add the listed bot scopes, reinstall, then Create demo profiles — no multi-login.",
            "hint": (
                "Your bot can webhook-post but cannot create channels/threads yet "
                "(missing channels:manage / channels:read). One Slack account is enough after scopes."
            ),
        }

    profiles = []
    for m in members():
        name = m.get("name") or ""
        if not name:
            continue
        profiles.append(ensure_person_chat(db, person=name, token=token, home_channel=home))

    channels = [p for p in profiles if p.get("via") == "channel" and p.get("ok")]
    threads = [p for p in profiles if p.get("via") == "thread" and p.get("ok")]
    failed = [p for p in profiles if not p.get("ok")]
    return {
        "ok": not failed,
        "solo_demo": True,
        "auth": {"ok": auth.get("ok"), "user": auth.get("user"), "team": auth.get("team")},
        "home_channel": home_info.get("name") or home,
        "profiles": profiles,
        "summary": {
            "channels": len(channels),
            "threads": len(threads),
            "failed": len(failed),
        },
        "how_to_view": (
            "Open Slack → #ft-priya / #ft-amit / #ft-sara / #ft-noah "
            "(four separate chats — one Slack login)."
            if channels
            else "Open Slack → home channel → four separate threads "
            "“FollowThrough → Priya/Amit/Sara/Noah”."
        ),
        "hint": next((p.get("hint") for p in profiles if p.get("hint")), None),
        "scope_fix": scope_fix,
    }


def person_delivery_target(db: Session | None, person: str) -> dict[str, str]:
    """Return stored channel / thread for a demo persona, if any."""
    label = _person_label("", person)
    ch = _get_setting(db, _person_channel_key(label)) if db is not None else ""
    if ch:
        return {"via": "channel", "channel": ch, "thread_ts": ""}
    ts = _get_setting(db, f"slack_thread::{label.lower()}") if db is not None else ""
    if ts:
        return {"via": "thread", "channel": "", "thread_ts": ts}
    return {"via": "", "channel": "", "thread_ts": ""}


def _person_label(to_email: str, owner_name: str = "") -> str:
    from app.services.members import resolve_member

    m = resolve_member(owner_name or to_email)
    if m:
        return m.get("name") or owner_name or to_email
    if owner_name:
        return owner_name
    return (to_email or "teammate").split("@")[0].title()


def _thread_key(owner: str) -> str:
    return f"slack_thread::{_person_label('', owner).lower()}"


def _get_setting(db: Session | None, key: str) -> str:
    if db is None:
        return ""
    row = db.query(AppSetting).filter(AppSetting.key == key).one_or_none()
    return row.value if row else ""


def _set_setting(db: Session | None, key: str, value: str) -> None:
    if db is None:
        return
    row = db.query(AppSetting).filter(AppSetting.key == key).one_or_none()
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    db.commit()


def task_blocks(
    *,
    subject: str,
    body: str,
    accept_url: str | None = None,
    decline_url: str | None = None,
    done_url: str | None = None,
    blocked_url: str | None = None,
    help_url: str | None = None,
) -> list[dict]:
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": subject[:140]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": body[:2900]}},
    ]
    elements = []
    if accept_url:
        elements.append(
            {"type": "button", "text": {"type": "plain_text", "text": "Accept"}, "url": accept_url, "style": "primary"}
        )
    if decline_url:
        elements.append(
            {"type": "button", "text": {"type": "plain_text", "text": "Decline"}, "url": decline_url}
        )
    if done_url:
        elements.append(
            {"type": "button", "text": {"type": "plain_text", "text": "Done"}, "url": done_url, "style": "primary"}
        )
    if blocked_url:
        elements.append(
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Need more time"},
                "url": blocked_url,
            }
        )
    if help_url:
        elements.append(
            {"type": "button", "text": {"type": "plain_text", "text": "Help me with this"}, "url": help_url}
        )
    # Slack allows max 5 buttons per actions block
    if elements:
        blocks.append({"type": "actions", "elements": elements[:5]})
    return blocks


def resolve_user_id(db: Session | None, name_or_email: str) -> str | None:
    from app.services.members import slack_id_for

    uid = slack_id_for(name_or_email)
    if uid:
        return uid
    cfg = get_slack_config(db)
    return _email_to_user_id(cfg["bot_token"], name_or_email, cfg["email_map"])


def post_channel_summary(
    db: Session | None,
    *,
    title: str,
    ownership: list[dict[str, Any]],
) -> dict:
    """Post all tasks to #team-followthrough (or configured main channel)."""
    from app.services.members import main_channel

    cfg = get_slack_config(db)
    channel = cfg["default_channel"] or main_channel()
    lines = [f"*FollowThrough — {title}*", "", "*Tasks approved:*"]
    for o in ownership:
        owner = o.get("owner_name") or "?"
        uid = resolve_user_id(db, o.get("owner_email") or owner)
        mention = f"<@{uid}>" if uid else f"*{owner}*"
        due = o.get("deadline") or "TBD"
        lines.append(f"• {mention} — {o.get('title', '')[:80]} _(due {due})_")
    text = "\n".join(lines)
    if cfg["bot_token"].startswith("xoxb-"):
        return post_message(cfg["bot_token"], channel=channel, text=text)
    if cfg["webhook_url"]:
        return post_webhook(cfg["webhook_url"], text)
    _outbox("channel_summary", text)
    return {"ok": False, "via": "outbox", "error": "slack_not_connected", "preview": text}


def notify_slack(
    db: Session | None,
    *,
    to_email: str,
    subject: str,
    body: str,
    accept_url: str | None = None,
    decline_url: str | None = None,
    done_url: str | None = None,
    blocked_url: str | None = None,
    help_url: str | None = None,
    force_channel: bool = False,
    owner_name: str = "",
) -> dict:
    """Deliver to a *separate* chat per person when possible.

    Priority:
      1. Solo demo profile channel/thread (#ft-name or dedicated thread) — one Slack login
      2. Bot DM (real multi-user workspace) — skipped in solo_demo so messages don't collapse
      3. Bot channel thread rooted per person
      4. Webhook with a clear “FollowThrough → Name” separator
    """
    cfg = get_slack_config(db)
    person = _person_label(to_email, owner_name)
    chat_subject = f"FollowThrough → {person}"
    blocks = task_blocks(
        subject=chat_subject if not subject.startswith("FollowThrough") else subject[:140],
        body=f"*{subject}*\n{body}" if subject else body,
        accept_url=accept_url,
        decline_url=decline_url,
        done_url=done_url,
        blocked_url=blocked_url,
        help_url=help_url,
    )
    results: dict[str, Any] = {"email": to_email, "person": person}
    solo = solo_demo_enabled(db)

    user_id = resolve_user_id(db, to_email) or resolve_user_id(db, owner_name or "")
    token = cfg["bot_token"]

    # --- Solo demo profiles: dedicated channel or thread per persona ---
    if token.startswith("xoxb-") and db is not None and (solo or force_channel):
        target = person_delivery_target(db, person)
        home = cfg["default_channel"] or "#team-followthrough"
        if not target.get("channel") and not target.get("thread_ts"):
            ensured = ensure_person_chat(db, person=person, token=token, home_channel=home)
            results["setup"] = ensured
            target = person_delivery_target(db, person)
        if target.get("via") == "channel" and target.get("channel"):
            results["channel_msg"] = post_message(
                token,
                channel=target["channel"],
                text=f"*{chat_subject}*\n*{subject}*\n{body}",
                blocks=blocks,
            )
            results["via"] = "demo_channel"
            results["channel"] = target["channel"]
            return results
        if target.get("thread_ts"):
            channel = target.get("channel") or home
            results["thread"] = post_message(
                token,
                channel=channel,
                text=f"*{subject}*\n{body}",
                blocks=blocks,
                thread_ts=target["thread_ts"],
            )
            results["via"] = "demo_thread"
            results["thread_ts"] = target["thread_ts"]
            return results

    # --- Real separate DMs (multi-seat workspace; skipped in solo demo) ---
    if token.startswith("xoxb-") and user_id and not force_channel and not solo:
        opened = open_dm(token, user_id)
        if opened.get("ok") and opened.get("channel"):
            results["dm"] = post_message(
                token,
                channel=opened["channel"],
                text=f"*{chat_subject}*\n*{subject}*\n{body}",
                blocks=blocks,
            )
            results["via"] = "dm"
            return results
        results["open_dm_error"] = opened.get("error")

    # --- Bot: per-person thread in the main channel ---
    if token.startswith("xoxb-"):
        channel = cfg["default_channel"] or "#team-followthrough"
        key = _thread_key(person)
        thread_ts = _get_setting(db, key)
        mention = f"<@{user_id}> " if user_id else ""
        if not thread_ts:
            root = post_message(
                token,
                channel=channel,
                text=f"💬 *{chat_subject}*\n_{mention}Personal task thread — replies stay here._",
            )
            if root.get("ok") and root.get("ts"):
                thread_ts = root["ts"]
                _set_setting(db, key, thread_ts)
                results["thread_root"] = root
        results["thread"] = post_message(
            token,
            channel=channel,
            text=f"{mention}*{subject}*\n{body}",
            blocks=blocks,
            thread_ts=thread_ts,
        )
        results["via"] = "thread"
        return results

    # --- Webhook-only: labeled “chats” in one channel (no real DMs without bot token) ---
    if cfg["webhook_url"]:
        link_lines = []
        if accept_url:
            link_lines.append(f"Accept: {accept_url}")
        if decline_url:
            link_lines.append(f"Decline: {decline_url}")
        if done_url:
            link_lines.append(f"Done: {done_url}")
        if blocked_url:
            link_lines.append(f"Need more time: {blocked_url}")
        if help_url:
            link_lines.append(f"Help: {help_url}")
        msg = (
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"💬 *FollowThrough → {person}*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"*{subject}*\n{body}"
        )
        if link_lines:
            msg += "\n\n" + "\n".join(link_lines)
        results["webhook"] = post_webhook(cfg["webhook_url"], msg, blocks=None)
        results["via"] = "webhook_labeled"
        results["hint"] = (
            "Use ▶ Create demo profiles with a bot token for separate channels/threads "
            "(one Slack login — no need to sign in as Priya/Amit/Sara/Noah)."
        )
        return results

    results["fallback"] = {"ok": False, "via": "outbox", "error": "slack_not_connected"}
    _outbox("unsent", f"TO: {person} <{to_email}>\nSUBJECT: {subject}\n\n{body}")
    return results


def test_connection(db: Session) -> dict:
    cfg = get_slack_config(db)
    text = (
        "FollowThrough is connected. You’ll get task assignments and deadline reminders here.\n"
        f"_Test at {datetime.utcnow().isoformat()}Z_"
    )
    out: dict[str, Any] = {"config": status(db)}
    if cfg["bot_token"].startswith("xoxb-"):
        out["bot"] = post_message(
            cfg["bot_token"],
            channel=cfg["default_channel"] or "#general",
            text=text,
            blocks=task_blocks(subject="FollowThrough connected", body=text),
        )
    if cfg["webhook_url"]:
        # Incoming webhooks: plain text is most reliable
        out["webhook"] = post_webhook(cfg["webhook_url"], text, blocks=None)
        if not out["webhook"].get("ok"):
            out["error"] = out["webhook"].get("error")
            out["hint"] = out["webhook"].get("hint")
    if not cfg["bot_token"].startswith("xoxb-") and not cfg["webhook_url"]:
        out["error"] = "Add a Bot Token (xoxb-…) and/or Incoming Webhook URL first."
        _outbox("test", text)
    return out