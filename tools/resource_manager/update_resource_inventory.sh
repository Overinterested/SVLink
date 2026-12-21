#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
OUTPUT="${INVENTORY_OUTPUT:-$ROOT/management/report}"
exec "${PYTHON_BIN:-python3}" "$SCRIPT_DIR/resource_inventory.py" \
  --root "$ROOT" --output "$OUTPUT" --catalog "$SCRIPT_DIR/resource-plan.tsv" "$@"
