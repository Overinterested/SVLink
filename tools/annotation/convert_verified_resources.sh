#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C

ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
export PATH="$ROOT/tools:$PATH"
RELEASE="${RESOURCE_RELEASE:-2026-10-09}"
# This entry point reads the audit snapshot; it never calls the downloader.
BASE="$ROOT/releases/$RELEASE"
RAW="$BASE/GRCh38/raw"
CHM13="$BASE/CHM13"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RUN="$(date -u +%Y%m%dT%H%M%SZ)-$$"
WORK="$BASE/build-work/$RUN"
OUTPUT="$BASE/ecc-builds/$RUN"
PYTHON_BIN="${PYTHON_BIN:-python3}"
export ECC_THREADS="${ECC_THREADS:-2}"
JAVA_BIN="${JAVA_BIN:-java}"
JAVAC_BIN="${JAVAC_BIN:-javac}"
ECC_JAR="${ECC_JAR:-$ROOT/runtime/ecc-alpha-5.1.jar}"
ANNOTATION_ECC_JAR="${ANNOTATION_ECC_JAR:-$ROOT/runtime/annotation-ecc.jar}"
LIFTOVER_BIN="${LIFTOVER_BIN:-$ROOT/tools/liftOver}"
VERIFY="$SCRIPT_DIR/verify_priority_resources.py"
ADAPTER="$SCRIPT_DIR/priority_resource_normalizer.py"

ONLY_RESOURCES="${ONLY_RESOURCES:-}"
while (($#)); do
  case "$1" in
    --build-ecc) shift;;
    --only)
      [[ $# -ge 2 && -n "$2" ]] || { echo '--only requires a resource name or comma-separated names' >&2; exit 2; }
      ONLY_RESOURCES="$2"; shift 2;;
    --help|-h) echo "Usage: bash $0 [--only EnhancerDB2|ClinGen_region,...]"; exit 0;;
    *) echo "Unknown argument: $1" >&2; exit 2;;
  esac
done
if [[ -n "$ONLY_RESOURCES" ]]; then
  IFS=',' read -r -a selected_resources <<< "$ONLY_RESOURCES"
  for selected in "${selected_resources[@]}"; do
    case "$selected" in
      ClinVar_SV_20261004|ClinGen_gene|ClinGen_region|ClinGen_recurrent_CNV|RefSeq_CHM13|HGSVC3_CHM13_INSDEL|HGSVC3_CHM13_INV|EnhancerDB2|Umap_GRCh38) :;;
      *) echo "Unknown resource: $selected" >&2; exit 2;;
    esac
  done
fi
for f in "$ECC_JAR" "$ANNOTATION_ECC_JAR" "$VERIFY" "$ADAPTER" "$SCRIPT_DIR/normalize_annotation_resource.py" "$BASE/metadata/verification.json" "$SCRIPT_DIR/VerifyResourceEcc.java" "$SCRIPT_DIR/AddEccRangeOptions.java" "$SCRIPT_DIR/SortedIntervalEccBuilder.java" "$SCRIPT_DIR/rank_annotation_intervals.py"; do
  [[ -s "$f" ]] || { echo "Required file absent: $f" >&2; exit 1; }
done
for tool in "$PYTHON_BIN" "$JAVA_BIN" "$JAVAC_BIN" sha256sum flock find wc sort; do command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2; exit 1; }; done
mkdir -p "$WORK/classes" "$OUTPUT/metadata" "$OUTPUT/logs"
exec 9>"$BASE/metadata/priority-build.lock"
flock -n 9 || { echo 'Another priority build is running' >&2; exit 1; }
exec 7>"$BASE/metadata/priority-audit.lock"
flock -n 7 || { echo 'An integrity audit is running; wait until its report is complete' >&2; exit 1; }
"$JAVAC_BIN" -source 8 -target 8 -cp "$ECC_JAR" -d "$WORK/classes" "$SCRIPT_DIR/VerifyResourceEcc.java" "$SCRIPT_DIR/AddEccRangeOptions.java" "$SCRIPT_DIR/SortedIntervalEccBuilder.java"
STATE="$OUTPUT/metadata/build-status.tsv"
printf 'resource\tassembly\tstatus\toutput\tlog\n' > "$STATE"
FAILURES=0

check_input() { "$PYTHON_BIN" "$VERIFY" --root "$ROOT" --release "$RELEASE" --check-input "$1"; }
build_one() {
  local name="$1" assembly="$2" kind="$3" input="$4" version="$5"
  local dir="$OUTPUT/$assembly/$name" stage="$WORK/$name" normalized="$WORK/$name.tsv"
  mkdir -p "$stage"
  check_input "$input" || return 1
  if [[ "$kind" == gtf ]]; then
    check_input "$CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" || return 1
    "$JAVA_BIN" "-Xmx${PRIORITY_HEAP:-4g}" -cp "$ANNOTATION_ECC_JAR:$ECC_JAR" edu.sysu.pmglab.easytools.annotation.AnnotationEccProgram \
      --type gtf --input "$input" --output "$stage/$name.ecc" --assembly "$assembly" --source RefSeq --release "$version" \
      --assembly-report "$CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" --threads "${ECC_THREADS:-4}" --strict || return 1
  else
    if [[ "$kind" == enhancer ]]; then
      [[ "${ENHANCERDB_COORDINATES:-}" == bed0 || "${ENHANCERDB_COORDINATES:-}" == inclusive1 ]] || { echo 'Enhancer source coordinate convention must be confirmed: ENHANCERDB_COORDINATES=bed0|inclusive1'; return 2; }
      [[ -x "$LIFTOVER_BIN" ]] || { echo "Missing liftOver: $LIFTOVER_BIN"; return 1; }
      local chain="$RAW/regulatory/enhancerdb2/hg19ToHg38.over.chain.gz"
      check_input "$chain" || return 1
      "$PYTHON_BIN" "$ADAPTER" enhancer-bed --input "$input" --output "$WORK/enhancer.hg19.bed" --coordinate-system "$ENHANCERDB_COORDINATES" || return 1
      "$LIFTOVER_BIN" "$WORK/enhancer.hg19.bed" "$chain" "$WORK/enhancer.hg38.bed" "$stage/unmapped.bed" || return 1
      "$PYTHON_BIN" "$ADAPTER" enhancer-lifted --input "$WORK/enhancer.hg38.bed" --source-bed "$WORK/enhancer.hg19.bed" --output "$normalized" || return 1
    else
      local source=ClinVar
      [[ "$kind" == vcf ]] && source=HGSVC3
      "$PYTHON_BIN" "$ADAPTER" "$kind" --input "$input" --output "$normalized" --source "$source" || return 1
    fi
    [[ -s "$normalized" ]] || { echo 'Refusing empty normalized output'; return 1; }
    local -a sort_args=(-S "${PRIORITY_SORT_MEMORY:-2G}" -T "$WORK" -t $'\t' -k1,1n -k2,2 -k3,3n -k4,4n -k5,5)
    if [[ "$(uname)" == Linux ]]; then sort_args+=(--parallel="${ECC_THREADS:-2}"); fi
    "$PYTHON_BIN" "$SCRIPT_DIR/rank_annotation_intervals.py" < "$normalized" \
      | sort "${sort_args[@]}" \
      | "$JAVA_BIN" "-Xmx${PRIORITY_HEAP:-4g}" -cp "$WORK/classes:$ECC_JAR" SortedIntervalEccBuilder \
        "$stage/$name.ecc" "$name" "$version" "$assembly" || return 1
  fi
  "$JAVA_BIN" "-Xmx${PRIORITY_HEAP:-4g}" -cp "$WORK/classes:$ECC_JAR" AddEccRangeOptions \
    "$stage/$name.ecc" "$stage/$name.indexed.ecc" 65536 || return 1
  mv "$stage/$name.indexed.ecc" "$stage/$name.ecc" || return 1
  mv "$stage/$name.indexed.ecc.ranges.tsv" "$stage/$name.ecc.ranges.tsv" || return 1
  if [[ "$kind" == gtf ]]; then
    "$JAVA_BIN" -Xmx2g -cp "$WORK/classes:$ECC_JAR" VerifyResourceEcc "$stage/$name.ecc" "$assembly" || return 1
  else
    "$JAVA_BIN" -Xmx2g -cp "$WORK/classes:$ECC_JAR" VerifyResourceEcc "$stage/$name.ecc" "$assembly" "$(wc -l < "$normalized")" || return 1
  fi
  check_input "$input" || return 1
  if [[ "$kind" == enhancer ]]; then check_input "$RAW/regulatory/enhancerdb2/hg19ToHg38.over.chain.gz" || return 1; fi
  if [[ "$kind" == gtf ]]; then check_input "$CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" || return 1; fi
  if [[ -f "$normalized.unmapped.tsv" ]]; then cp "$normalized.unmapped.tsv" "$stage/unmapped.tsv" || return 1; fi
  "$PYTHON_BIN" - "$input" "$stage/provenance.json" "$assembly" "$version" "$kind" "$BASE/metadata/verification.json" <<'PY'
import json,os,sys
from pathlib import Path
audit=json.loads(Path(sys.argv[6]).read_text())
entry=next(row for row in audit['files'] if row['path']==sys.argv[1])
provenance=dict(input=sys.argv[1],inputSha256=entry['sha256'],sourceUrl=entry['sourceUrl'],
                verificationStatus=entry['status'],verifiedAt=audit['generatedAt'],
                assembly=sys.argv[3],release=sys.argv[4],coordinateSystem='1-based-inclusive')
if sys.argv[5]=='enhancer':
    chain=next(row for row in audit['files'] if row['resourceId']=='enhancerdb2_chain')
    provenance.update(sourceAssembly='hg19',sourceCoordinateSystem=os.environ['ENHANCERDB_COORDINATES'],
                      projection='UCSC_liftOver',chainSha256=chain['sha256'],
                      coordinateConventionConfirmation='operator confirmed BED0 on 2026-10-10')
with open(sys.argv[2],'w') as out:
    json.dump(provenance,out,indent=2)
PY
  [[ $? == 0 ]] || return 1
  mkdir -p "$(dirname "$dir")"
  mv "$stage" "$dir" || return 1
}

run() {
  local name="$1" assembly="$2" status code=0
  if [[ -n "$ONLY_RESOURCES" && ",$ONLY_RESOURCES," != *",$name,"* ]]; then
    printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$assembly" NOT_SELECTED '' '' >> "$STATE"
    return 0
  fi
  if ! check_input "$4" > "$OUTPUT/logs/$name.log" 2>&1; then
    printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$assembly" SKIPPED_UNVERIFIED '' "$OUTPUT/logs/$name.log" >> "$STATE"
    echo "[SKIPPED_UNVERIFIED] $name (see audit/log)"
    FAILURES=$((FAILURES+1)); return 0
  fi
  if build_one "$@" >> "$OUTPUT/logs/$name.log" 2>&1; then status=SUCCEEDED; else code=$?; status=FAILED; [[ "$code" == 2 ]] && status=DEFERRED_COORDINATE_CONFIRMATION; FAILURES=$((FAILURES+1)); fi
  printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$assembly" "$status" "$OUTPUT/$assembly/$name" "$OUTPUT/logs/$name.log" >> "$STATE"
  echo "[$status] $name"
}
run ClinVar_SV_20261004 GRCh38 clinvar "$RAW/clinical/clinvar/clinvar_20261004.vcf.gz" 20261004
run ClinGen_gene GRCh38 clingen "$RAW/dosage/clingen/ClinGen_gene_curation_list_GRCh38.tsv" "snapshot-$RELEASE"
run ClinGen_region GRCh38 clingen "$RAW/dosage/clingen/ClinGen_region_curation_list_GRCh38.tsv" "snapshot-$RELEASE"
run ClinGen_recurrent_CNV GRCh38 bed "$RAW/dosage/clingen/ClinGen_recurrent_CNV_V2.1-hg38.bed" v2.1
run RefSeq_CHM13 T2T-CHM13v2.0 gtf "$CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_genomic.gtf.gz" "snapshot-$RELEASE"
run HGSVC3_CHM13_INSDEL T2T-CHM13v2.0 vcf "$CHM13/raw/known_sv/hgsvc3/variants_T2T-CHM13_sv_insdel_alt_HGSVC2024v1.0.vcf.gz" HGSVC2024v1.0
run HGSVC3_CHM13_INV T2T-CHM13v2.0 vcf "$CHM13/raw/known_sv/hgsvc3/variants_T2T-CHM13_sv_inv_sym_HGSVC2024v1.0.vcf.gz" HGSVC2024v1.0
run EnhancerDB2 GRCh38 enhancer "$RAW/regulatory/enhancerdb2/hg19_enhancer.txt" hg19-derived
if [[ -f "$RAW/interval/umap/umap_grch38.bed.gz" || ",$ONLY_RESOURCES," == *",Umap_GRCh38,"* ]]; then
  run Umap_GRCh38 GRCh38 bed "$RAW/interval/umap/umap_grch38.bed.gz" "snapshot-$RELEASE"
fi
"$PYTHON_BIN" - "$BASE/metadata/verification.json" "$OUTPUT/metadata/non-ecc-resources.tsv" <<'PY'
import csv,json,sys
with open(sys.argv[1]) as stream: report=json.load(stream)
with open(sys.argv[2],'w') as stream:
    writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
    writer.writerow(['resource','verification_status','disposition','path'])
    for row in report['files']:
        rid=row['resourceId']
        if rid in ('phylop100way','phastcons100way'):
            writer.writerow([rid,row['status'],'RETAIN_BIGWIG',row['path']])
        elif rid.lower().startswith('dbnsfp'):
            writer.writerow([rid,row['status'],'SEPARATE_SNV_LAYER_PENDING_LICENSE_AND_INDEX',row['path']])
PY
find "$OUTPUT" -type f \( -name '*.ecc' -o -name '*.ranges.tsv' \) -exec sha256sum {} + > "$OUTPUT/metadata/ecc.sha256"
printf 'Results: %s\nStatus table: %s\n' "$OUTPUT" "$STATE"
[[ "$FAILURES" == 0 ]]
