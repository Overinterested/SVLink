#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
case "${1:-}" in
  --prepare)
    "$PYTHON_BIN" "$HERE/collection_pipeline.py" prepare-dependencies \
      --only repeatmasker,simple_repeat --assemblies GRCh37,GRCh38 \
      --asset-dir "$HERE/recovery-assets" --run --refresh-inventory
    ;;
  --convert)
    "$PYTHON_BIN" "$HERE/collection_pipeline.py" convert \
      --only repeatmasker,simple_repeat,enhancerdb2 --assemblies GRCh37,GRCh38 \
      --run --refresh-inventory
    ;;
  *) printf 'Usage: bash recover_next_remaining.sh --prepare | --convert\n' >&2; exit 2;;
esac
