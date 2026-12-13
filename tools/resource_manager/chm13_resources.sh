#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export ASSEMBLY_COMPUTE_HOSTS="${ASSEMBLY_COMPUTE_HOSTS:-compute01}"
export COLLECTION_HEAP="${COLLECTION_HEAP:-80g}"
export COLLECTION_THREADS="${COLLECTION_THREADS:-4}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -c 'import sys; sys.exit("Python >= 3.9 required; set PYTHON_BIN to the conda Python path") if sys.version_info < (3, 9) else None'
exec "$PYTHON_BIN" "$HERE/chm13_liftover.py" "$@"
