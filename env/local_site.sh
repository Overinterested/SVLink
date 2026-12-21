#!/usr/bin/env bash
# Complete loopback React/Spring site; no Conda shell activation required.
set -euo pipefail
SITE_SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec "${SVLINK_PYTHON:-python3}" -I "$SITE_SCRIPT_DIR/local_site.py" "$@"
