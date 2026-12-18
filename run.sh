#!/bin/sh
# Open the CodeQL Validator window (foreground).  ./run.sh [--port 8765]
# CLI maintenance without the window:  ./run.sh --update   |   ./run.sh --bootstrap system|download
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] && [ -e data/cli/current/codeql/codeql ] || ./setup.sh || exit 1
case "$1" in
  --update|--bootstrap) exec .venv/bin/python server.py "$@" ;;
esac
exec .venv/bin/python app.py "$@"
