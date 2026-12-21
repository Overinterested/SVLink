#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
RELEASE="${RESOURCE_RELEASE:-2026-10-09}"
BASE="$ROOT/releases/$RELEASE/GRCh38"
PYTHON_BIN="${PYTHON_BIN:-python3}"
JAVA_BIN="${JAVA_BIN:-java}"
JAVAC_BIN="${JAVAC_BIN:-javac}"
ECC_JAR="${ECC_JAR:-$ROOT/runtime/ecc-alpha-5.1.jar}"
# Prefer explicit conda paths: resources/tools contains incompatible old tools.
BIGWIGINFO_BIN="${BIGWIGINFO_BIN:-${CONDA_PREFIX:+$CONDA_PREFIX/bin/}bigWigInfo}"
BIGWIGTOBEDGRAPH_BIN="${BIGWIGTOBEDGRAPH_BIN:-${CONDA_PREFIX:+$CONDA_PREFIX/bin/}bigWigToBedGraph}"
RUN="$(date -u +%Y%m%dT%H%M%SZ)-$$"
OUTPUT="${CONSERVATION_OUTPUT:-$BASE/score-ecc-builds/$RUN}"
ONLY=""
if [[ $# -gt 0 ]]; then
  if [[ $# == 2 && "$1" == --only && ( "$2" == phyloP100way || "$2" == phastCons100way ) ]]; then ONLY="$2"
  else echo 'Usage: bash prepare_conservation_ecc.sh [--only phyloP100way|phastCons100way]' >&2;exit 2;fi
fi
for tool in "$PYTHON_BIN" "$JAVA_BIN" "$JAVAC_BIN" "$BIGWIGINFO_BIN" "$BIGWIGTOBEDGRAPH_BIN" sort flock; do
  command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2;exit 1; }
done
for file in "$ECC_JAR" "$SCRIPT_DIR/ConservationEccBuilder.java" "$SCRIPT_DIR/VerifyResourceEcc.java" "$SCRIPT_DIR/conservation_manifest.py"; do
  [[ -s "$file" ]] || { echo "Missing file: $file" >&2;exit 1; }
done
[[ ! -e "$OUTPUT" ]] || { echo 'Use a new CONSERVATION_OUTPUT directory' >&2;exit 1; }
mkdir -p "$BASE/metadata"
exec 9>"$BASE/metadata/conservation-ecc.lock"
flock -n 9 || { echo 'Another conservation ECC build is running' >&2;exit 1; }
mkdir -p "$OUTPUT/classes" "$OUTPUT/logs"
"$JAVAC_BIN" -encoding UTF-8 -source 8 -target 8 -cp "$ECC_JAR" -d "$OUTPUT/classes" \
  "$SCRIPT_DIR/ConservationEccBuilder.java" "$SCRIPT_DIR/VerifyResourceEcc.java"
printf 'resource\tstatus\toutput\tlog\n' > "$OUTPUT/build-status.tsv"
echo "[output] $OUTPUT"
echo "[tools] $BIGWIGINFO_BIN ; $BIGWIGTOBEDGRAPH_BIN"
FAILURES=0
build_one() {
  local id="$1" file="$2" input="$BASE/raw/interval/ucsc/$2" stage="$OUTPUT/$1.building"
  [[ -s "$input" && ! -e "$input.part" ]] || { echo "Missing/empty input or unfinished .part: $input";return 1; }
  mkdir "$stage" || return 1
  "$BIGWIGINFO_BIN" -chroms "$input" > "$stage/bigWigInfo.txt" || return 1
  "$PYTHON_BIN" "$SCRIPT_DIR/conservation_manifest.py" snapshot "$input" "$stage/source.json" || return 1
  local sort_work="$stage/sort-work"
  if [[ -n "${CONSERVATION_SORT_TMP:-}" ]]; then
    mkdir -p "$CONSERVATION_SORT_TMP" || return 1
    sort_work="$(mktemp -d "$CONSERVATION_SORT_TMP/conservation-sort.XXXXXX")" || return 1
  else mkdir "$sort_work" || return 1; fi
  echo "[sort-work] $sort_work"
  local -a sort_args=(-S "${CONSERVATION_SORT_MEMORY:-2G}" -T "$sort_work" -t $'\t' -k1,1n -k2,2 -k3,3n -k4,4n)
  if [[ "$(uname)" == Linux ]]; then sort_args+=(--parallel="${CONSERVATION_THREADS:-2}"); fi
  # UCSC writes stdout to /dev/stdout; pipefail prevents publishing if any
  # earlier stage failed even when a consumer closed a valid partial ECC.
  "$BIGWIGTOBEDGRAPH_BIN" "$input" /dev/stdout \
    | "$JAVA_BIN" -Xmx256m -cp "$OUTPUT/classes:$ECC_JAR" ConservationEccBuilder normalize \
    | sort "${sort_args[@]}" \
    | "$JAVA_BIN" "-Xmx${CONSERVATION_HEAP:-4g}" -cp "$OUTPUT/classes:$ECC_JAR" ConservationEccBuilder write \
      "$stage/$id.ecc" "$id" "snapshot-$RELEASE" || return 1
  "$JAVA_BIN" "-Xmx${CONSERVATION_HEAP:-4g}" -cp "$OUTPUT/classes:$ECC_JAR" VerifyResourceEcc "$stage/$id.ecc" GRCh38 || return 1
  "$PYTHON_BIN" "$SCRIPT_DIR/conservation_manifest.py" finalize "$stage" "$id" "$RELEASE" || return 1
  rmdir "$sort_work" || return 1
  mv "$stage" "$OUTPUT/$id" || return 1
}
for item in 'phyloP100way:hg38.phyloP100way.bw' 'phastCons100way:hg38.phastCons100way.bw'; do
  id="${item%%:*}";file="${item#*:}"
  if [[ -n "$ONLY" && "$ONLY" != "$id" ]]; then
    printf '%s\tNOT_SELECTED\t\t\n' "$id" >> "$OUTPUT/build-status.tsv"
    continue
  fi
  echo "[BUILDING] $id"
  if build_one "$id" "$file" > "$OUTPUT/logs/$id.log" 2>&1; then
    status=SUCCEEDED;destination="$OUTPUT/$id"
  else status=FAILED;destination='';FAILURES=$((FAILURES+1));fi
  printf '%s\t%s\t%s\t%s\n' "$id" "$status" "$destination" "$OUTPUT/logs/$id.log" >> "$OUTPUT/build-status.tsv"
  echo "[$status] $id"
done
echo "[status table] $OUTPUT/build-status.tsv"
[[ "$FAILURES" == 0 ]]
