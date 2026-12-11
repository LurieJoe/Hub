#!/usr/bin/env bash
# Start Hub. Creates the venv on first run.
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  echo "No virtualenv yet — running setup first."
  ./setup.sh
fi

source .venv/bin/activate
exec python main.py
