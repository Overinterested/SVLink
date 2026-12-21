#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
ROOT="${1:-/srv/svlink/resources}"
EXPECTED_HOST="${EXPECTED_HOST:-compute01}"
if [[ "$(hostname -s)" != "$EXPECTED_HOST" ]]; then
  printf 'Expected compute node %s; current node is %s\n' "$EXPECTED_HOST" "$(hostname -s)" >&2
  exit 1
fi
RUN="$ROOT/management/coordinate-index-run-$(date -u +%Y%m%dT%H%M%SZ)-$$"
LOG="$RUN.log"
nohup python3 "$HERE/upgrade_ecc_coordinate_indexes.py" \
  --files-json "$HERE/server-selection.json" \
  --classpath "$HERE/runtime/*" --java "$HOME/bin/java17" \
  --heap 2g --output "$RUN" --run > "$LOG" 2>&1 < /dev/null &
PID=$!
printf '%s\n' "$RUN" > "$ROOT/management/latest-coordinate-migration-path.txt"
printf '%s\n' "$PID" > "$ROOT/management/latest-coordinate-migration.pid"
printf 'Node: %s\nPID: %s\nResults: %s\nLog: %s\n' "$(hostname -s)" "$PID" "$RUN" "$LOG"
