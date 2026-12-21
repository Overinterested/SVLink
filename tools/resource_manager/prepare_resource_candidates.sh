#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" "$HERE/resource_inventory.py" \
  --root "$ROOT" --output "$ROOT/management/report" \
  --read-ecc-headers --java "${JAVA_BIN:-java17}" --javac "${JAVAC_BIN:-javac}"
"$PYTHON_BIN" "$HERE/plan_active_resources.py" \
  "$ROOT/management/report/snapshot.json" --output "$ROOT/management/candidates"
