"""Delivery via Slack (bot/webhook) or SMTP; always also write to data/outbox for demos."""

from __future__ import annotations

import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import OUTBOX_DIR, settings
from app.services import slack_client


def _stamp() -> str:
    return datetime.utcnow().strftime("%Y%m%dT%H%M%S%f")


def send_email(to: str, subject: str, body: str) -> str:
    path = OUTBOX_DIR / f"email_{_stamp()}_{to.replace('@', '_at_')}.txt"
    path.write_text(f"TO: {to}\nSUBJECT: {subject}\n\n{body}", encoding="utf-8")

    if settings.smtp_host:
        msg = EmailMessage()
        msg["From"] = settings.smtp_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return f"smtp:{to}"
    return f"outbox:{path.name}"


def send_slack(text: str, db: Session | None = None) -> str:
    """Legacy channel broadcast helper."""
    cfg = slack_client.get_slack_config(db)
    if cfg["bot_token"].startswith("xoxb-"):
        r = slack_client.post_message(cfg["bot_token"], channel=cfg["default_channel"], text=text)
        return "slack:api" if r.get("ok") else f"slack:error:{r.get('error')}"
    if cfg["webhook_url"]:
        r = slack_client.post_webhook(cfg["webhook_url"], text)
        return "slack:webhook" if r.get("ok") else "slack:webhook_error"
    path = OUTBOX_DIR / f"slack_{_stamp()}.txt"
    path.write_text(text, encoding="utf-8")
    return f"outbox:{path.name}"


def notify_person(
    to_email: str,
    subject: str,
    body: str,
    *,
    db: Session | None = None,
    accept_url: str | None = None,
    decline_url: str | None = None,
    done_url: str | None = None,
    blocked_url: str | None = None,
    help_url: str | None = None,
    owner_name: str = "",
) -> dict:
    email_ref = send_email(to_email, subject, body)
    slack_ref = slack_client.notify_slack(
        db,
        to_email=to_email,
        subject=subject,
        body=body,
        accept_url=accept_url,
        decline_url=decline_url,
        done_url=done_url,
        blocked_url=blocked_url,
        help_url=help_url,
        owner_name=owner_name,
    )
    return {"email": email_ref, "slack": slack_ref}


def list_outbox() -> list[str]:
    return sorted(p.name for p in Path(OUTBOX_DIR).glob("*") if p.is_file())