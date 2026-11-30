# Slack live demo — FollowThrough

Goal: while presenting as the **FollowThrough** Slack account, show:
1. A summary in `#team-followthrough`
2. DMs to owners with **Accept / Decline / Done / Need more time / Help me with this**

## A. One-time Slack app setup (~5 min)

1. https://api.slack.com/apps → **Create New App** → From scratch  
   Name: `FollowThrough` · pick your demo workspace
2. **Incoming Webhooks** → On → **Add New Webhook** → channel `#team-followthrough`  
   Copy the URL.
3. **OAuth & Permissions** → Bot Token Scopes (needed for solo separate chats):
   - `chat:write` · `chat:write.public`
   - `channels:manage` · `channels:join` · `channels:read`
   - `im:write` · `users:read` · `users:read.email`
4. **Install / Reinstall to Workspace** → copy **Bot User OAuth Token** (`xoxb-…`)
5. In Slack: `/invite @follow` into your demo channel (or let the app create `#ft-*`)
6. FollowThrough → **Create demo profiles** — builds **Priya / Amit / Sara / Noah** as separate chats.  
   No need to log in with four emails.

Optional later: real member IDs in `sample_data/members.json` for true multi-seat DMs.

## B. Separate chats per person (solo demo — one Slack login)

You do **not** need four Slack accounts. With a bot token:

1. `./run.sh` → http://127.0.0.1:8765 → **Slack**
2. Paste webhook (optional) + **Bot token** `xoxb-…` → **Save**
3. Click **Create demo profiles** (or just **▶ Demo → Slack** — it auto-creates them)
4. Slack gets **separate chats** for Priya · Amit · Sara · Noah:
   - Preferred: `#ft-priya`, `#ft-amit`, `#ft-sara`, `#ft-noah` (needs Bot scope `channels:manage`)
   - Fallback: four dedicated **threads** named `FollowThrough → Name` in your main channel
5. Open each channel/thread during the pitch — tasks + buttons land in that person’s chat

Optional (multi-seat workspace only): map real member IDs for true 1:1 DMs. Leave the map empty for solo demo.

Or put the same values in `.env` and restart.

## C. Pitch script

1. Open Slack logged in as FollowThrough (or a shared demo account)
2. In the app: **▶ Demo → Slack** (or Home → Demo English + Hindi)
3. Watch `#team-followthrough` get the task summary
4. Open DMs — each owner gets buttons
5. Click **Help me with this** → local step plan (no API required)
6. Activity tab shows the audit trail

## D. Cursor note

Cursor’s Slack channel subscriptions need a workspace linked in Cursor Settings → Slack.  
For the hackathon pitch, **webhook + bot token in the FollowThrough UI** is the reliable path and does not depend on Cursor Slack auth.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Nothing in Slack | Webhook URL / channel wrong; re-Save + Send test |
| `messages_tab_disabled` | Webhook must target a **channel**, not the app Messages tab |
| No DMs | Need real `xoxb-` + real user IDs in `members.json` (not `U_*_DEMO`) |
| Buttons open blank | Run demo on this laptop; `BASE_URL=http://127.0.0.1:8765` |
