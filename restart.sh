#!/usr/bin/env bash
# Stop whatever Hub is running and start a fresh one, then prove the new code
# is actually live.
#
# Worth having because the failure mode is confusing: static files (HTML, CSS,
# JS) reload from disk on a browser refresh, so new buttons appear immediately —
# but new API routes only exist after Python restarts. The result is a new
# button that returns "Not Found".

set -uo pipefail
cd "$(dirname "$0")"

PORT="$(grep -E '^PORT=' .env 2>/dev/null | cut -d= -f2 | tr -d ' ')"
PORT="${PORT:-5055}"

say()  { printf '\033[1;36m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
err()  { printf '\033[1;31m%s\033[0m\n' "$*" >&2; }

# --- stop the old one ----------------------------------------------------
PIDS="$(lsof -ti "tcp:${PORT}" -sTCP:LISTEN 2>/dev/null || true)"
if [[ -n "$PIDS" ]]; then
  say "Stopping Hub on port ${PORT} (PID $(echo "$PIDS" | tr '\n' ' '))"
  # shellcheck disable=SC2086
  kill $PIDS 2>/dev/null || true
  for _ in $(seq 1 30); do
    sleep 0.2
    [[ -z "$(lsof -ti "tcp:${PORT}" -sTCP:LISTEN 2>/dev/null || true)" ]] && break
  done
  STILL="$(lsof -ti "tcp:${PORT}" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$STILL" ]]; then
    warn "Didn't stop gracefully — forcing"
    # shellcheck disable=SC2086
    kill -9 $STILL 2>/dev/null || true
    sleep 1
  fi
else
  say "Nothing was listening on port ${PORT}"
fi

# --- start the new one ---------------------------------------------------
if [[ ! -d .venv ]]; then
  say "No virtualenv yet — running setup first"
  ./setup.sh
fi

# shellcheck disable=SC1091
source .venv/bin/activate

# Reinstall only when requirements.txt actually changed — comparing a hash is
# instant, whereas pip has to think about it every time.
REQ_HASH="$(shasum requirements.txt | cut -d" " -f1)"
STAMP=".venv/.requirements-hash"
if [[ ! -f "$STAMP" ]] || [[ "$(cat "$STAMP")" != "$REQ_HASH" ]]; then
  say "Dependencies changed — installing"
  if python -m pip install --quiet -r requirements.txt; then
    echo "$REQ_HASH" > "$STAMP"
  else
    warn "Some dependencies failed to install; starting anyway."
    warn "Tiles that need them will say so."
  fi
fi

say "Starting Hub"
python main.py > hub.log 2>&1 &
NEW_PID=$!

for _ in $(seq 1 40); do
  sleep 0.25
  if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    break
  fi
done

if ! curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
  err "Hub didn't come up. Last lines of hub.log:"
  tail -20 hub.log >&2
  exit 1
fi

# --- prove the new routes are live ---------------------------------------
ROUTES="$(curl -fsS "http://127.0.0.1:${PORT}/openapi.json" 2>/dev/null \
          | python3 -c 'import json,sys; print(" ".join(json.load(sys.stdin)["paths"]))' 2>/dev/null)"

check() {
  if [[ "$ROUTES" == *"$1"* ]]; then
    printf '  \033[1;32m✓\033[0m %s\n' "$2"
  else
    printf '  \033[1;31m✗\033[0m %s — not in this build\n' "$2"
  fi
}

say "Hub is up on http://127.0.0.1:${PORT} (PID ${NEW_PID}, logging to hub.log)"
echo "Routes:"
check "/api/tiles/accounts/mail" "add and remove mailboxes"
check "/folders"                 "mail folders"
check "/move"                    "move message to folder"
check "/api/files/hide"          "hide recent files"
check "/api/calendar/events"     "calendar"
check "/api/calendar/sources"    "calendar accounts"
check "/api/deadlines"           "deadlines and renewals"
check "/api/reminders"           "reminders"
check "/api/ports"               "open ports"
check "/api/shopify/stores"      "shopify"
check "/api/github/activity"     "github"

echo
say "Reload the browser tab to be sure the front end matches."
