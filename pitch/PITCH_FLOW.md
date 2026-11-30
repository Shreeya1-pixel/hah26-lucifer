# FollowThrough — pitch flow (say this out loud)

Keep slides light. Speak the story. ~3 minutes.

## One line
**Meeting ends → we name owners → Slack reminds → work gets done.**

## Tiny flows (mermaid)

```mermaid
flowchart LR
  A[Meeting] --> B[Upload]
  B --> C[Find tasks]
  C --> D[You approve]
  D --> E[Slack]
  E --> F[Done]
```

```mermaid
flowchart LR
  A[Local AI] --> B[Find commitments]
  B --> C{Sure?}
  C -->|Yes| D[Show owner]
  C -->|No| E[UNCLEAR]
  D --> F[You approve]
  E --> F
  F --> G[Hash log]
```

```mermaid
flowchart LR
  A[Club / startup] --> B[15-min demo]
  B --> C[2-week pilot]
  C --> D[% tasks done in 7 days]
```

## Slide order (speak, don’t read)

1. **Title** — FollowThrough. Meetings end. Work should not.
2. **Problem** — Notes stop at the transcript. Owners get lost.
3. **Who** — Student clubs + small startups.
4. **Proof numbers** — 54% leave meetings unclear (Atlassian).
5. **Product** — Upload → approve → Slack.
6. **Languages** — EN · AR · HI+EN · RU+EN.
7. **AI (simple)** — Runs on your machine. Won’t invent owners.
8. **Results** — Careful threshold. Arabic owners fixed. Extra held-out tests.
9. **Trust** — Consent. Delete audio. Hash log. Slack or local outbox.
10. **Ask** — 2-week pilot with a club or startup.

## Files
- `~/Downloads/FollowThrough_Pitch.pptx` — full deck (same layout, new words)
- `~/Downloads/FollowThrough_Pitch_Speak.pptx` — short 10-slide speak deck
- Repo copies under `pitch/`
