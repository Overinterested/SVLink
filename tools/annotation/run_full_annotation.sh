#!/usr/bin/env bash
set -euo pipefail

# Reproducible terminal path used by the WebServe for a complete ECC run.
# The input VCF is never rewritten; annotate-ecc writes an atomic task directory.
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SDFA_HOME="${SDFA_HOME:-$(cd "$(dirname "$0")/../.." && pwd)/.local/SDFA5.0}"
ECC_ROOT="${SDFA_ECC_ROOT:-$SDFA_HOME/../resources/ecc-bundle/ecc-rebuild}"
CATALOG="${SDFA_ECC_CATALOG:-$ROOT/tools/annotation/resources.json}"
INPUT="${1:?Usage: run_full_annotation.sh INPUT_VCF OUTPUT_DIR}"
OUTPUT="${2:?Usage: run_full_annotation.sh INPUT_VCF OUTPUT_DIR}"
JAR="${SDFA_ANNOTATE_ECC_JAR:-$SDFA_HOME/dist/annotate-ecc.jar}"

[[ -f "$INPUT" ]] || { echo "Input VCF not found: $INPUT" >&2; exit 2; }
[[ -f "$JAR" ]] || { echo "annotate-ecc jar not found: $JAR" >&2; exit 2; }
[[ -d "$ECC_ROOT" ]] || { echo "ECC root not found: $ECC_ROOT" >&2; exit 2; }
[[ -f "$CATALOG" ]] || { echo "ECC catalog not found: $CATALOG" >&2; exit 2; }
mkdir -p "$OUTPUT"

RESOURCES="$(python3 - "$CATALOG" "${SDFA_ASSEMBLY:-GRCh38}" <<'PY'
import json, sys
items = json.load(open(sys.argv[1], encoding='utf-8'))
selected=[item['id'] for item in items if item.get('available',True) and item.get('assembly')==sys.argv[2]]
if not selected:
    raise SystemExit('No available resources match assembly ' + sys.argv[2])
print(','.join(selected))
PY
)"

exec java "${JAVA_OPTS:--Xmx4g}" -cp "$JAR:$SDFA_HOME/dist/lib/*" \
  edu.sysu.pmglab.sdfa.command.SDFAProgram annotate-ecc \
  --input "$INPUT" --output "$OUTPUT" --resource-root "$ECC_ROOT" \
  --catalog "$CATALOG" --resources "$RESOURCES" --assembly "${SDFA_ASSEMBLY:-GRCh38}" \
  --threads "${SDFA_ANNOTATION_THREADS:-2}"
