#!/bin/sh
# One-time setup: makes the client self-contained inside this folder.
#   .venv        Python environment with the window toolkit (pywebview)
#   data/cli     built-in CodeQL CLI (copied from an installed one, or downloaded)
#   data/...     scan results, config and the query-pack cache
cd "$(dirname "$0")" || exit 1
set -e
if [ ! -x .venv/bin/python ]; then
  echo "Creating Python environment ..."
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
if [ ! -e data/cli/current/codeql/codeql ]; then
  if command -v codeql >/dev/null 2>&1; then
    .venv/bin/python server.py --bootstrap system
  else
    .venv/bin/python server.py --bootstrap download
  fi
fi
echo "Setup complete."
