#!/usr/bin/env bash
# Start the workout annotator: API on :8010, UI on :5180 (override with WT_API_PORT / WT_UI_PORT).
# Ports differ from the fpov-workout annotator (8000 / 5173) so both can run at the same time.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
API_PORT="${WT_API_PORT:-8010}"
UI_PORT="${WT_UI_PORT:-5180}"

cd "$ROOT/backend"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt

cd "$ROOT/frontend"
if [[ ! -d node_modules ]]; then
  npm install --no-audit --no-fund
fi

cleanup() {
  if [[ -n "${BACK_PID:-}" ]]; then kill "${BACK_PID}" 2>/dev/null || true; fi
  if [[ -n "${FRONT_PID:-}" ]]; then kill "${FRONT_PID}" 2>/dev/null || true; fi
}
trap cleanup EXIT INT TERM

cd "$ROOT/backend"
uvicorn app.main:app --reload --host 127.0.0.1 --port "$API_PORT" &
BACK_PID=$!

cd "$ROOT/frontend"
WT_API_URL="http://127.0.0.1:$API_PORT" WT_UI_PORT="$UI_PORT" npm run dev -- --host 127.0.0.1 &
FRONT_PID=$!

echo
echo "Workout annotator:  http://127.0.0.1:$UI_PORT"
echo "API:                http://127.0.0.1:$API_PORT"
echo
wait
