#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
export RESOURCE_ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
export RESOURCE_RELEASE="${RESOURCE_RELEASE:-2026-10-09}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
METADATA="$RESOURCE_ROOT/releases/$RESOURCE_RELEASE/metadata"
AUDIT_ARGS=(--root "$RESOURCE_ROOT" --release "$RESOURCE_RELEASE" --fetch-checksums)
if [[ -n "${SKIP_RESOURCES:-}" ]]; then
  IFS=',' read -r -a skip_ids <<< "$SKIP_RESOURCES"
  for id in "${skip_ids[@]}"; do [[ -n "$id" ]] && AUDIT_ARGS+=(--skip-resource "$id"); done
fi

command -v flock >/dev/null || { echo 'Missing tool: flock' >&2; exit 1; }
mkdir -p "$METADATA"
exec 8>"$METADATA/priority-pipeline.lock"
flock -n 8 || { echo 'Another verify/build pipeline is running' >&2; exit 1; }

echo '[1/2] Verify expected downloads, provider checksums and gzip integrity'
if ! "$PYTHON_BIN" "$SCRIPT_DIR/verify_priority_resources.py" \
  "${AUDIT_ARGS[@]}"; then
  echo "Audit failed; ECC conversion was not started. Inspect $METADATA/verification.tsv" >&2
  exit 1
fi

echo '[2/2] Convert verified inputs and validate ECC before publishing'
bash "$SCRIPT_DIR/build_priority_resources.sh" --build-ecc

if [[ "${CONVERT_DBNSFP:-0}" == 1 ]]; then
  DBNSFP_INPUT="${DBNSFP_INPUT:-$RESOURCE_ROOT/releases/$RESOURCE_RELEASE/GRCh38/snv/dbnsfp/dbNSFP5.4a_grch38.gz}"
  DBNSFP_OUTPUT="${DBNSFP_OUTPUT:-$RESOURCE_ROOT/releases/$RESOURCE_RELEASE/GRCh38/snv/dbnsfp/indexed-5.4a}"
  echo '[3/3] Convert dbNSFP to shared BGZF+Tabix/CSI SNV index (not ECC)'
  bash "$SCRIPT_DIR/prepare_dbnsfp_resource.sh" "$DBNSFP_INPUT" "$DBNSFP_OUTPUT" 5.4a \
    "${DBNSFP_SOURCE_URL:-https://www.gersteinlab.org/dbNSFP/}"
fi
