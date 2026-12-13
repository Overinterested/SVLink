#!/usr/bin/env bash
set -euo pipefail
# Keep the historical CLI; the verified-input converter is the single implementation.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$SCRIPT_DIR/convert_verified_resources.sh" "$@"
