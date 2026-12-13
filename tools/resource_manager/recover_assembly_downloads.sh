#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec "${PYTHON_BIN:-python3}" "$HERE/bridge_assembly_downloads.py" "$@"
