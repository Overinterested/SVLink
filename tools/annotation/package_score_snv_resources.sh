#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
SCORE_RESULT="${SCORE_RESULT:-$ROOT/releases/2026-10-09/GRCh38/score-ecc-builds/20261012T203333Z-32812}"
DBNSFP_RESULT="${DBNSFP_RESULT:-$ROOT/releases/2026-10-09/GRCh38/snv/dbnsfp/ecc-builds/20261012T003212Z-7851}"
OUTPUT="${SCORE_SNV_ARCHIVES:-$ROOT/exports/score-snv-20261013}"
"${PYTHON_BIN:-python3}" "$SCRIPT_DIR/transfer_score_snv_resources.py" pack \
  --score-result "$SCORE_RESULT" --dbnsfp-result "$DBNSFP_RESULT" --output "$OUTPUT" "$@"
