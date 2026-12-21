#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
export RESOURCE_ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
export RESOURCE_RELEASE="${RESOURCE_RELEASE:-2026-10-09}"
export PATH="$RESOURCE_ROOT/tools:$PATH"
# Missing data or tools remain FAILED in the report; run the second script
# anyway to build the successfully verified inputs. Never inspect dbNSFP.
"${PYTHON_BIN:-python3}" "$SCRIPT_DIR/verify_priority_resources.py" \
  --root "$RESOURCE_ROOT" --release "$RESOURCE_RELEASE" --exclude-dbnsfp --fetch-checksums \
  --plan-tsv "$SCRIPT_DIR/priority-download-plan.tsv"
