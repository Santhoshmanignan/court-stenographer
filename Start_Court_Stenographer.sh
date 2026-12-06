#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Run: sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
  exit 1
fi

if [ -d ".venv" ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
  python -m app.launcher
else
  python3 -m app.launcher || {
    echo "Installing required Python packages into .venv..."
    python3 -m venv .venv
    # shellcheck disable=SC1091
    source .venv/bin/activate
    pip install -r requirements.txt
    python -m app.launcher
  }
fi
