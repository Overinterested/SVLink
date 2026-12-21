#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
mkdir -p "$ROOT/management"
# One bulk batch at a time; per-resource locks still protect individual jobs.
exec 9>"$ROOT/management/all-convert.lock"
flock -n 9 || { printf 'Another all-resource conversion batch is running.\n' >&2; exit 1; }
exec "${PYTHON_BIN:-python3}" "$HERE/collection_pipeline.py" convert \
  --root "$ROOT" --profiles all --assemblies GRCh37,GRCh38,CHM13,Independent \
  --downloaded-only --refresh-inventory "$@"
