#!/usr/bin/env bash
# Local foreground-independent service; Linux nodes use SSH forwarding.
set -euo pipefail
TASK_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RESOURCE_PYTHON="${PYTHON:-python3}"
RUN_DIR="${SVLINK_MANAGER_RUN_DIR:-$TASK_DIR/_state/service}"
mkdir -p -- "$RUN_DIR"
chmod 700 "$RUN_DIR"
umask 077
PID_FILE="$RUN_DIR/manager.pid"
LOG_FILE="$RUN_DIR/manager.log"
is_ours() {
  [[ -f "$PID_FILE" ]] || return 1
  local resource_pid
  resource_pid="$(cat -- "$PID_FILE")"
  [[ "$resource_pid" =~ ^[0-9]+$ ]] || return 1
  local resource_command
  resource_command="$(ps -p "$resource_pid" -o args= 2>/dev/null)" || return 1
  [[ "$resource_command" == *"$TASK_DIR/resource_manager.py"* && "$resource_command" == *"serve"* ]]
}
case "${1:-status}" in
  start)
    shift
    if is_ours; then echo "Already running: PID $(cat -- "$PID_FILE")"; exit 0; fi
    nohup bash "$TASK_DIR/run.sh" serve "$@" >"$LOG_FILE" 2>&1 &
    echo "$!" >"$PID_FILE"
    "$RESOURCE_PYTHON" - "$LOG_FILE" "$(cat -- "$PID_FILE")" <<'PY'
import os,sys,time
from pathlib import Path
file=Path(sys.argv[1]);pid=int(sys.argv[2])
for _ in range(100):
    text=file.read_text() if file.exists() else ''
    if text.startswith('http://127.0.0.1:'):
        print(text.splitlines()[0]);break
    try:os.kill(pid,0)
    except ProcessLookupError:raise SystemExit('Startup failed: '+text)
    time.sleep(.1)
else:raise SystemExit('Startup timeout; inspect '+str(file))
PY
    ;;
  stop)
    if is_ours; then
      kill -TERM "$(cat -- "$PID_FILE")"
      rm -f -- "$PID_FILE"
      echo 'Stop signal sent to verified resource manager.'
    else
      echo 'Not running; no process killed.'
    fi
    ;;
  status)
    if is_ours; then
      echo "Running: PID $(cat -- "$PID_FILE")"
      echo "Log: $LOG_FILE (contains private session link)"
    else echo 'Not running'; fi
    ;;
  *) echo 'Usage: bash deploy.sh start [--port 8766 --root PATH ...] | stop | status' >&2; exit 2 ;;
esac
