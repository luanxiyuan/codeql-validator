#!/bin/sh
# Stop a running CodeQL Validator and open a fresh client window (runs in the background).
#   ./restart.sh [--port 8765] [--force]
# Refuses while that client is running a scan or a CodeQL update (restarting would kill it); --force restarts anyway.
cd "$(dirname "$0")" || exit 1
PORT=8765
FORCE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
# built-in dependencies (venv + CodeQL CLI) are installed on first use
if [ ! -x .venv/bin/python ] || [ ! -e data/cli/current/codeql/codeql ]; then
  ./setup.sh || exit 1
fi
mkdir -p data
PIDFILE="data/app-$PORT.pid"
LOG="data/app-$PORT.log"

is_ours() { case "$(ps -p "$1" -o command= 2>/dev/null)" in *app.py*|*server.py*) return 0 ;; *) return 1 ;; esac; }

# a running scan/update would be killed by the restart: ask the client (the API token is embedded in its start page)
job_running() {
  page=$(curl -s --max-time 3 "http://127.0.0.1:$PORT/") || return 1
  token=$(printf '%s' "$page" | sed -n 's/.*name="token" content="\([^"]*\)".*/\1/p' | head -n 1)
  [ -n "$token" ] || return 1
  curl -s --max-time 3 -H "X-Token: $token" "http://127.0.0.1:$PORT/api/job" | grep -q '"status": "running"'
}
if [ "$FORCE" != 1 ] && job_running; then
  echo "A scan or CodeQL update is running in the client on port $PORT; restarting would stop it." >&2
  echo "Wait for it to finish, cancel it in the window, or run: ./restart.sh --port $PORT --force" >&2
  exit 3
fi

# stop the previous instance (pid file first; only if it really is our process)
if [ -f "$PIDFILE" ]; then
  OLD=$(cat "$PIDFILE")
  is_ours "$OLD" && kill "$OLD" 2>/dev/null
fi
for PID in $(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null); do
  if is_ours "$PID"; then kill "$PID" 2>/dev/null
  else echo "Port $PORT is used by another program (pid $PID); not touching it." >&2; exit 1; fi
done
i=0
while lsof -ti tcp:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; do
  i=$((i + 1)); [ $i -gt 50 ] && { echo "Old instance did not stop." >&2; exit 1; }
  sleep 0.1
done

nohup .venv/bin/python app.py --port "$PORT" >"$LOG" 2>&1 &
echo $! >"$PIDFILE"

# wait until the embedded server answers and the process is still alive (the window opens by itself)
i=0
until curl -s -o /dev/null "http://127.0.0.1:$PORT/"; do
  i=$((i + 1))
  if [ $i -gt 100 ] || ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "Client failed to start. Last log lines:" >&2; tail -n 20 "$LOG" >&2; exit 1
  fi
  sleep 0.2
done
echo "CodeQL Validator client started (pid $(cat "$PIDFILE"), log $LOG)"
exit 0
