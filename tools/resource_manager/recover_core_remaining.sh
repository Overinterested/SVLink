#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
case "${1:-}" in
  --prepare)
    "$PYTHON_BIN" "$HERE/collection_pipeline.py" prepare-dependencies \
      --only gap --assemblies GRCh37 --asset-dir "$HERE/recovery-assets" \
      --run --refresh-inventory
    "$PYTHON_BIN" "$HERE/collection_pipeline.py" import-offline \
      --only encode_blacklist --assemblies GRCh38 --asset-dir "$HERE/recovery-assets" \
      --run --refresh-inventory
    ;;
  --convert)
    "$PYTHON_BIN" "$HERE/collection_pipeline.py" convert \
      --only gap@GRCh37@main,encode_blacklist@GRCh38@main \
      --run --refresh-inventory
    ;;
  *) printf 'Usage: bash recover_core_remaining.sh --prepare | --convert\n' >&2; exit 2;;
esac
