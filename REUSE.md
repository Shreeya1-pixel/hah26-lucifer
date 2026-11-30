# REUSE.md — what we took from winner repos

Most of these repos are Copilot Studio / Power Platform exports (zips + docs), not runnable Python. We extracted **flow patterns, schemas, and guardrails**, then re-implemented them in FastAPI.

| Repo | License / notes | What we reused | What we built fresh |
|---|---|---|---|
| [Shrusti13/sprint-forge](https://github.com/Shrusti13/sprint-forge) | No LICENSE file in repo; docs only | Flow: transcript/notes → structured tasks (owner, goal) → create tickets. Schema idea: task + owner + blocker. | Full SQLite models, FastAPI APIs, local ticket-like task states (no Jira/MCP). |
| [hutten358/MeetingTasksAgent](https://github.com/hutten358/MeetingTasksAgent) | No LICENSE; docs + solution zip | HITL before creating tasks; extract owner/due date; present for validation first. | Approve UI with source quotes; UNCLEAR flags instead of silent create. |
| [appieschot/client-kickoff-skill](https://github.com/appieschot/client-kickoff-skill) | No LICENSE; SKILL.md | **Two-phase flow** (analyze → execute); **per-item approval**; never fabricate; unknowns flagged; **no silent sends**. | Meeting extract phase + distribute phase gated by one-click organiser approve. |
| [ninihen1/copilot-studio-itsm-agent](https://github.com/ninihen1/copilot-studio-itsm-agent) | MIT | One-tap human approval before irreversible actions; audit trail; escalate-on-stall (timeout → escalate, never auto-approve). | Slack/email accept links; Escalation model; nudge → escalate path. |
| [leila-marspooner/engagement-hub-agent](https://github.com/leila-marspooner/engagement-hub-agent) | No LICENSE; prompts documented | Human-review flag, **confidence score** + reason, **correlation IDs** on automation logs; structured JSON extract. | `AuditEvent.correlation_id`; per-task `confidence` + `requires_review`; extract prompt rules. |
| [thomasturek/aquinas](https://github.com/thomasturek/aquinas) | **Repo not found** (404 as of build) | Intended: draft-then-approve replies for outreach. | Implemented outreach draft→approve→send from client-kickoff “no silent send” + aquinas intent described in the brief. |
| [anupamac985/Copilot-Insurance-Agent](https://github.com/anupamac985/Copilot-Insurance-Agent) | No LICENSE; install-only README | Confirm before irreversible actions; escalate to a human. | Organiser escalation when tasks stall/overdue; confirm before outreach send. |

## Built fresh (FollowThrough)
- Multilingual / code-switched meeting samples (Hindi+English, Arabic) with expected-task fixtures
- Final-decision extraction logic + tests (last commitment wins)
- UNCLEAR owner/deadline never guessed
- Nudge rate limits (1/day, quiet hours, max ignored → escalate)
- Privacy: consent gate, delete-meeting-data, discard audio after STT
- Outreach helper (CSV → drafts → approve → send/track) + two stub plugins
- Organiser-only web UI; owners act via email/Slack links
