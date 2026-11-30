# 2-minute demo script

## Prep (30s)
```bash
./run.sh
```
Open http://127.0.0.1:8765

## Path A — one click (fastest for judges)
1. Click **Run 2-min scripted demo**.
2. Show: tasks extracted → UNCLEAR filled → approved → outbox messages → nudge/escalation → recap text in the log → outreach progress (sent/replied).
3. Open **Refresh audit / outbox** — correlation IDs on every step.
4. Point at plug-ins: outreach = live; schedule + report = stubs only.

## Path B — narrated click-through
| Time | Say | Do |
|---|---|---|
| 0:00 | Meetings create tasks that stall. We finish them. | Consent checkbox on |
| 0:20 | Mixed Hindi/English meeting. | Load HI+EN sample → Create → Extract |
| 0:45 | Quotes + confidence. Vague owner/deadline stay UNCLEAR — we never guess. | Show analytics UNCLEAR card; fill Amit + date; Save |
| 1:00 | One-click approve. Nothing sent before this. | Approve → Distribute |
| 1:15 | Owners get Slack/email (demo writes `data/outbox/`). | Refresh audit/outbox |
| 1:30 | Task slips → nudge (max 1/day, quiet hours) → escalate to organiser. | Nudge now (or rely on scripted demo) |
| 1:45 | Before next meeting: done / slipped / blocked recap. | Generate recap |
| 1:55 | Helper: vendor CSV → drafts → approve → send → replies tracked. | Outreach buttons |
| 2:00 | Otter takes notes. We make sure work finishes. | Done |

## Languages claimed
Only: English, Hindi+English code-switch, Arabic MSA sample — each has a fixture under `sample_data/`.