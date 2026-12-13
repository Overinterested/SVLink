#!/usr/bin/env bash
set -euo pipefail

# One-resource transaction:
# download -> normalize -> ECCSort -> range sidecar -> verify -> delete raw/intermediate.
# A failed step keeps all inputs for manual repair.

ROOT="${ROOT:?set ROOT, for example /opt/SDFA3.0/annotation/resource/rebuild/GRCh38}"
NAME="${NAME:?set NAME}"
RELEASE="${RELEASE:-unknown}"
ASSEMBLY="${ASSEMBLY:-GRCh38}"
URL="${URL:?set URL}"
RAW_NAME="${RAW_NAME:?set RAW_NAME}"
NORMALIZER="${NORMALIZER:?set NORMALIZER, for example gencode/cytoband/clinvar/generic}"
SDFA_JAR="${SDFA_JAR:?set SDFA_JAR to the SDFA5.0 jar containing SDFAProgram}"
ECC_JAR="${ECC_JAR:?set ECC_JAR to ecc-alpha-5.1.jar}"
SDFA_LIB_DIR="${SDFA_LIB_DIR:-$(dirname "$ECC_JAR")}"
THREADS="${THREADS:-4}"
JAVA_OPTS_STRING="${JAVA_OPTS_STRING:--Xms13g -Xmx13g}"
LOG_MD="${LOG_MD:-$ROOT/metadata/resource-build-log.md}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

RAW_DIR="$ROOT/raw"
NORMALIZED_DIR="$ROOT/normalized"
ECC_DIR="$ROOT/ecc"
LOG_DIR="$ROOT/logs"
mkdir -p "$RAW_DIR" "$NORMALIZED_DIR" "$ECC_DIR" "$LOG_DIR" "$(dirname "$LOG_MD")"

RAW="$RAW_DIR/$RAW_NAME"
NORMALIZED="$NORMALIZED_DIR/$NAME.tsv"
ECC="$ECC_DIR/$NAME.ecc"
RANGES="$ECC.ranges.tsv"
BUILD_LOG="$LOG_DIR/$NAME.log"
START_TIME="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

record() {
  local status="$1"
  local message="$2"
  {
    printf '\n## %s\n\n' "$NAME"
    printf -- '- status: `%s`\n' "$status"
    printf -- '- started_at: `%s`\n' "$START_TIME"
    printf -- '- finished_at: `%s`\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf -- '- source_url: `%s`\n' "$URL"
    printf -- '- release: `%s`\n' "$RELEASE"
    printf -- '- assembly: `%s`\n' "$ASSEMBLY"
    printf -- '- raw_file: `%s`\n' "$RAW"
    printf -- '- normalized_file: `%s`\n' "$NORMALIZED"
    printf -- '- ecc_file: `%s`\n' "$ECC"
    printf -- '- range_index: `%s`\n' "$RANGES"
    printf -- '- message: %s\n' "$message"
    printf -- '- build_log: `%s`\n' "$BUILD_LOG"
  } >> "$LOG_MD"
}

fail() {
  local message="$1"
  record "FAILED" "$message; raw and intermediate files were retained"
  echo "[FAILED] $NAME: $message" >&2
  exit 1
}

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] download $URL" | tee "$BUILD_LOG"
if ! curl --fail --location --retry 5 --retry-delay 5 --continue-at - --output "$RAW" "$URL" >> "$BUILD_LOG" 2>&1; then
  fail "download failed"
fi

sha256sum "$RAW" >> "$BUILD_LOG"

NORMALIZE_ARGS=(--input "$RAW" --output "$NORMALIZED")
case "$NORMALIZER" in
  gencode) if ! python3 "$SCRIPT_DIR/normalize_sv_resources.py" gencode "${NORMALIZE_ARGS[@]}" >> "$BUILD_LOG" 2>&1; then fail "normalization failed"; fi ;;
  cytoband) if ! python3 "$SCRIPT_DIR/normalize_sv_resources.py" cytoband "${NORMALIZE_ARGS[@]}" >> "$BUILD_LOG" 2>&1; then fail "normalization failed"; fi ;;
  clinvar) if ! python3 "$SCRIPT_DIR/normalize_sv_resources.py" clinvar "${NORMALIZE_ARGS[@]}" >> "$BUILD_LOG" 2>&1; then fail "normalization failed"; fi ;;
  generic)
    : "${CONTIG_COL:?set CONTIG_COL for generic resource}"
    : "${START_COL:?set START_COL for generic resource}"
    : "${END_COL:?set END_COL for generic resource}"
    if ! python3 "$SCRIPT_DIR/normalize_sv_resources.py" generic "${NORMALIZE_ARGS[@]}" \
      --contig "$CONTIG_COL" --start "$START_COL" --end "$END_COL" \
      --identifier "${ID_COL:--1}" ${ZERO_BASED:+--zero-based} >> "$BUILD_LOG" 2>&1; then fail "normalization failed"; fi ;;
  *) fail "unknown normalizer: $NORMALIZER" ;;
esac

if [[ ! -s "$NORMALIZED" ]]; then fail "normalizer produced no data"; fi

mkdir -p "$PROJECT_ROOT/.resource-build-classes"
javac -cp "$ECC_JAR:$SDFA_JAR:$SDFA_LIB_DIR/*" \
  -d "$PROJECT_ROOT/.resource-build-classes" \
  "${SDFA_HOME:-$PROJECT_ROOT/.local/SDFA5.0}/src/edu/sysu/pmglab/sdfa/resource/AnnotationResourceBuildProgram.java" \
  >> "$BUILD_LOG" 2>&1 || fail "resource-build helper compilation failed"

if ! java $JAVA_OPTS_STRING -cp "$PROJECT_ROOT/.resource-build-classes:$ECC_JAR:$SDFA_JAR:$SDFA_LIB_DIR/*" \
  edu.sysu.pmglab.sdfa.resource.AnnotationResourceBuildProgram \
  --input "$NORMALIZED" --output "$ECC" --name "$NAME" --release "$RELEASE" --assembly "$ASSEMBLY" \
  --contig-col 0 --start-col 1 --end-col 2 --id-col 3 --header \
  --threads "$THREADS" --block-size 65536 >> "$BUILD_LOG" 2>&1; then
  fail "ECC conversion or ECCSort failed"
fi

if [[ ! -s "$ECC" || ! -s "$RANGES" ]]; then fail "ECC or range index is missing/empty"; fi
sha256sum "$ECC" "$RANGES" >> "$BUILD_LOG"

rm -f "$RAW" "$NORMALIZED"
record "COMPLETED" "ECC and range index verified; raw and normalized files deleted"
echo "[COMPLETED] $NAME"
