"""Human-facing pages for Slack/email links (not JSON)."""

from __future__ import annotations

from html import escape


def page(title: str, body: str, ok: bool = True) -> str:
    badge = "#16a34a" if ok else "#dc2626"
    return f"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{escape(title)} · FollowThrough</title>
<style>
  body{{margin:0;font-family:"Source Serif 4",Times,serif;background:#fff;color:#000}}
  .term{{background:#000;color:#e8e8e8;font-family:"IBM Plex Mono",ui-monospace,monospace;font-size:.72rem;padding:.65rem 1rem}}
  .term span{{color:#f97316}}
  .banner{{background:#f97316;color:#000;font-family:Helvetica,Arial,sans-serif;font-size:.8rem;padding:.45rem 1rem;font-weight:500}}
  .wrap{{max-width:520px;margin:2.5rem auto;padding:1.25rem;border:1px solid #000}}
  h1{{font-size:1.4rem;margin:.5rem 0}}
  p{{color:#333;line-height:1.5}}
  .badge{{display:inline-block;padding:.2rem .55rem;border-radius:10px;background:{badge};color:#fff;font-size:.75rem;font-family:Helvetica,Arial,sans-serif}}
  a.btn{{display:inline-block;margin:.3rem .3rem 0 0;padding:.5rem .85rem;border:1px solid #000;background:linear-gradient(180deg,#444,#000);color:#fff;text-decoration:none;font-family:Helvetica,Arial,sans-serif;font-size:.875rem;border-radius:2px}}
  a.secondary{{background:#fff;color:#000}}
  .quote{{margin:1rem 0;padding:.65rem;border-left:2px solid #000;background:#fafafa;font-family:"IBM Plex Mono",monospace;font-size:.78rem;color:#333}}
</style></head>
<body>
  <div class="term"><span>&gt;</span> followthrough://owner · task link</div>
  <div class="banner">LIVE · update this commitment</div>
  <div class="wrap">{body}</div>
</body></html>"""


def task_home(task, base_url: str) -> str:
    tok = task.accept_token
    accept = f"{base_url}/api/tasks/{task.id}/respond?token={tok}&action=accept"
    decline = f"{base_url}/api/tasks/{task.id}/respond?token={tok}&action=decline"
    done = f"{base_url}/api/tasks/{task.id}/reply?token={tok}&text=done"
    blocked = f"{base_url}/api/tasks/{task.id}/reply?token={tok}&text=blocked:%20need%20help"
    due = task.deadline.isoformat() if task.deadline else "not set"
    return page(
        task.title,
        f"""
        <span class="badge">{escape(task.status)}</span>
        <h1>{escape(task.title)}</h1>
        <p>Owner: <strong>{escape(task.owner_name)}</strong> · Due: {escape(due)}</p>
        <div class="quote">“{escape(task.source_quote)}”</div>
        <p>
          <a class="btn" href="{accept}">Accept</a>
          <a class="btn secondary" href="{decline}">Decline</a>
          <a class="btn" href="{done}">Mark done</a>
          <a class="btn secondary" href="{blocked}">Blocked</a>
        </p>
        """,
    )


def action_result(title: str, message: str, ok: bool = True) -> str:
    return page(
        title,
        f"<span class='badge'>{'Updated' if ok else 'Error'}</span><h1>{escape(title)}</h1><p>{escape(message)}</p>",
        ok=ok,
    )