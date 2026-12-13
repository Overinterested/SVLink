#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "${ASSEMBLY_COMPLETION_CONFIG:-$HERE/assembly_completion.env}"
if [[ $# -lt 2 || ( "$1" != download && "$1" != convert ) ]]; then
  printf 'Usage: bash complete_assembly_resources.sh download|convert PLAN_DIRECTORY [collection pipeline options]\n' >&2
  exit 2
fi
ACTION="$1"
PLAN_DIRECTORY="$2"
shift 2
if [[ "$ACTION" == convert ]]; then
  for argument in "$@"; do
    if [[ "$argument" == --run ]]; then
      "${PYTHON_BIN:-python3}" "$HERE/assembly_runtime.py"
      break
    fi
  done
fi
exec "${PYTHON_BIN:-python3}" "$HERE/collection_pipeline.py" "$ACTION" \
  --manifest "$PLAN_DIRECTORY/native-targets.json" --profiles all --assemblies GRCh37,GRCh38 "$@"
