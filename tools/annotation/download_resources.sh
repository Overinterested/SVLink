#!/usr/bin/env bash
set -euo pipefail

# Deliberately processes exactly one resource. This replaces the old bulk
# downloader because the local workstation/server may not have enough free
# space for multiple compressed and normalized files at once.
#
# Required environment variables are documented in process_one_resource.sh.

if [[ -z "${ROOT:-}" || -z "${NAME:-}" || -z "${URL:-}" || -z "${RAW_NAME:-}" || -z "${NORMALIZER:-}" ]]; then
  cat >&2 <<'USAGE'
Use one resource at a time:

ROOT=/data/sdfa-resources/GRCh38 \
NAME=cytoBand_GRCh38 \
RELEASE=hg38 \
URL=https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/cytoBand.txt.gz \
RAW_NAME=cytoBand.txt.gz \
NORMALIZER=cytoband \
SDFA_JAR=/opt/sdfa/SDFA.jar \
ECC_JAR=/opt/sdfa/lib/ecc-alpha-5.1.jar \
tools/annotation/download_resources.sh

The raw file is deleted only after ECC and its range sidecar pass verification.
USAGE
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$SCRIPT_DIR/process_one_resource.sh"
