#!/usr/bin/env bash
# Hub setup — venv, dependencies, and (optionally) your first mail account.
# Safe to re-run: it never overwrites an existing accounts.json or .env.

set -euo pipefail
cd "$(dirname "$0")"

say()  { printf '\033[1;36m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
err()  { printf '\033[1;31m%s\033[0m\n' "$*" >&2; }

# ─── Python ──────────────────────────────────────────────────────────────
# macOS still ships Python 3.9 as /usr/bin/python3, and Hub needs 3.10+ for
# `X | None` type syntax. So don't just take whatever python3 resolves to —
# look for a modern one anywhere it's likely to be installed.

version_ok() {
  "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null
}

find_python() {
  local c
  # Newest first, so a 3.13 install wins over a 3.10 one.
  for c in python3.14 python3.13 python3.12 python3.11 python3.10; do
    if command -v "$c" >/dev/null 2>&1 && version_ok "$c"; then
      command -v "$c"; return 0
    fi
  done

  # Homebrew (Apple silicon and Intel prefixes) and python.org frameworks,
  # which don't always land on PATH.
  local dir
  for dir in /opt/homebrew/bin /usr/local/bin; do
    for c in "$dir"/python3.1[0-9]; do
      [[ -x "$c" ]] && version_ok "$c" && { echo "$c"; return 0; }
    done
  done
  for c in /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3; do
    [[ -x "$c" ]] && version_ok "$c" && { echo "$c"; return 0; }
  done

  # Last resort: whatever python3 is, if it happens to be new enough.
  if command -v python3 >/dev/null 2>&1 && version_ok python3; then
    command -v python3; return 0
  fi
  return 1
}

PY="$(find_python || true)"

if [[ -z "$PY" ]]; then
  CURRENT="none"
  command -v python3 >/dev/null 2>&1 && CURRENT="$(python3 --version 2>&1)"
  warn "Hub needs Python 3.10 or newer. Found: $CURRENT"
  warn "(macOS ships 3.9 as the system Python and Apple doesn't update it.)"
  echo

  if command -v brew >/dev/null 2>&1; then
    read -r -p "Install Python 3.12 with Homebrew now? [y/N] " REPLY_PY
    if [[ "${REPLY_PY:-}" =~ ^[Yy]$ ]]; then
      say "Installing python@3.12 — this takes a few minutes"
      brew install python@3.12
      PY="$(find_python || true)"
    fi
  else
    warn "Homebrew isn't installed. Two free options:"
    warn "  1. Download the macOS installer from https://www.python.org/downloads/"
    warn "  2. Install Homebrew first:"
    warn '     /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
    warn "     then run ./setup.sh again."
  fi

  if [[ -z "$PY" ]]; then
    err "Still no Python 3.10+. Install one and re-run ./setup.sh"
    exit 1
  fi
fi

say "Using $("$PY" --version) at $PY"

# ─── Virtualenv ──────────────────────────────────────────────────────────
if [[ ! -d .venv ]]; then
  say "Creating .venv"
  "$PY" -m venv .venv
fi
source .venv/bin/activate

# Guard against a .venv left over from an older interpreter.
if ! version_ok python; then
  warn "Existing .venv uses $(python --version 2>&1) — rebuilding it with $PY"
  deactivate
  rm -rf .venv
  "$PY" -m venv .venv
  source .venv/bin/activate
fi

say "Installing dependencies"
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
say "Dependencies installed"

# ─── .env ────────────────────────────────────────────────────────────────
if [[ ! -f .env ]]; then
  cp .env.example .env
  say "Wrote .env (defaults are fine)"
else
  say ".env already exists — left alone"
fi

# ─── AI drafting ─────────────────────────────────────────────────────────
if command -v claude >/dev/null 2>&1; then
  say "Found the claude CLI — AI drafting will work once you switch a mailbox on"
else
  warn "No 'claude' CLI on PATH. AI drafting stays off until there is one,"
  warn "or point AI_CMD in .env at another command."
fi

# ─── accounts.json ───────────────────────────────────────────────────────
if [[ ! -f accounts.json ]]; then
  python - <<'PYEOF'
import json, pathlib
example = json.loads(pathlib.Path("accounts.example.json").read_text())
skeleton = {"mail": [], "shortcuts": example["shortcuts"]}
pathlib.Path("accounts.json").write_text(json.dumps(skeleton, indent=2, ensure_ascii=False))
PYEOF
  say "Created accounts.json with a Terminal shortcut"
else
  say "accounts.json already exists — left alone"
fi

# ─── Add an IMAP mailbox ─────────────────────────────────────────────────
echo
read -r -p "Add an IMAP mailbox now? [y/N] " REPLY_ADD
if [[ "${REPLY_ADD:-}" =~ ^[Yy]$ ]]; then
  read -r -p "  Short id (e.g. lurielabs): " ACC_ID
  read -r -p "  Tile label (e.g. Lurie Labs): " ACC_LABEL
  read -r -p "  Email address: " ACC_ADDR
  read -r -p "  IMAP host (e.g. imap.ionos.com): " ACC_IMAP
  read -r -p "  SMTP host (e.g. smtp.ionos.com): " ACC_SMTP
  read -r -s -p "  Password or app password: " ACC_PASS
  echo

  if [[ -z "$ACC_ID" || -z "$ACC_ADDR" || -z "$ACC_IMAP" ]]; then
    err "id, address, and IMAP host are all required — skipping."
  else
    if security add-generic-password -s "hub-mail" -a "$ACC_ID" -w "$ACC_PASS" -U 2>/dev/null; then
      say "  Password stored in your login Keychain (service: hub-mail)"
    else
      warn "  Could not write to the Keychain. Hub will look for the"
      warn "  HUB_SECRET_$(echo "$ACC_ID" | tr '[:lower:]-' '[:upper:]_') environment variable instead."
    fi
    unset ACC_PASS

    ACC_ID="$ACC_ID" ACC_LABEL="$ACC_LABEL" ACC_ADDR="$ACC_ADDR" \
    ACC_IMAP="$ACC_IMAP" ACC_SMTP="$ACC_SMTP" python - <<'PYEOF'
import json, os, pathlib
path = pathlib.Path("accounts.json")
data = json.loads(path.read_text())
acc_id = os.environ["ACC_ID"]
data.setdefault("mail", [])
data["mail"] = [a for a in data["mail"] if a.get("id") != acc_id]
data["mail"].append({
    "id": acc_id,
    "label": os.environ.get("ACC_LABEL") or acc_id,
    "address": os.environ["ACC_ADDR"],
    "provider": "imap",
    "imap_host": os.environ["ACC_IMAP"],
    "imap_port": 993,
    "smtp_host": os.environ.get("ACC_SMTP") or os.environ["ACC_IMAP"].replace("imap", "smtp"),
    "smtp_port": 587,
    "secret_ref": acc_id,
    "trash_folder": "Trash",
    "ai_mode": "off",
})
path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
print(f"  Added mail account '{acc_id}' to accounts.json")
PYEOF
  fi
fi

echo
say "Done. Start Hub with:  ./run.sh"
say "Then open http://127.0.0.1:5055"
echo
echo "To add more mailboxes later, edit accounts.json (accounts.example.json shows"
echo "every field, including the Graph setup for Microsoft accounts), and store each"
echo "password with:"
echo '  security add-generic-password -s "hub-mail" -a "<id>" -w'
