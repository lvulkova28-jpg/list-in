#!/bin/bash
cd "$(dirname "$0")"
echo ""
echo "  Starting List-In..."
if ! command -v python3 >/dev/null 2>&1; then
  echo ""
  echo "  List-In needs Python 3.10 or newer. Install it from https://www.python.org/downloads/ and open this file again."
  read -n 1 -s -r -p "  Press any key to close."
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "  First start: setting up List-In. This takes a few minutes, only once."
  python3 -m venv .venv || exit 1
fi
.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
if [ ! -f .venv/.browser-ok ]; then
  .venv/bin/python -m playwright install chromium && touch .venv/.browser-ok
fi
.venv/bin/python app.py
