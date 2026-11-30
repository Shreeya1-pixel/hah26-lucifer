#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Prefer 3.11/3.12 — system python3 may be 3.14 (pydantic wheels lag).
PY="${PYTHON:-}"
if [[ -z "$PY" ]]; then
  for c in python3.11 python3.12 python3.13 python3; do
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
fi
if [[ ! -d .venv ]]; then
  "$PY" -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt
mkdir -p data/outbox data/uploads
export PYTHONPATH=.
export BASE_URL="${BASE_URL:-http://127.0.0.1:8765}"
echo "FollowThrough → http://127.0.0.1:8765  (venv: $(python -V))"
exec uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload