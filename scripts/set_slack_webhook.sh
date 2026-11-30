#!/usr/bin/env bash
# Usage: ./scripts/set_slack_webhook.sh 'https://hooks.slack.com/services/...'
set -euo pipefail
URL="${1:-}"
if [[ -z "$URL" ]]; then
  echo "Usage: $0 'https://hooks.slack.com/services/...'"
  exit 1
fi
BASE="${BASE_URL:-http://127.0.0.1:8765}"
curl -sS -X POST "$BASE/api/slack/config" \
  -H 'Content-Type: application/json' \
  -d "{\"webhook_url\":\"$URL\",\"default_channel\":\"#followthrough\"}" | python3 -m json.tool
echo
echo "Sending test…"
curl -sS -X POST "$BASE/api/slack/test" -H 'Content-Type: application/json' -d '{}' | python3 -m json.tool
echo
echo "If Slack shows the test message, run: curl -X POST $BASE/api/demo/slack"