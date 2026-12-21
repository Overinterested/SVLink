#!/usr/bin/env bash
# Build SDFA annotation ECC files from either the migrated resources tree or
# releases/2026-10-05. Raw input files are never modified or deleted.
set -Eeuo pipefail
export LC_ALL=C

RESOURCE_ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
OUTPUT_DIR="${OUTPUT_DIR:-$RESOURCE_ROOT/ecc}"
WORK_DIR="${WORK_DIR:-$RESOURCE_ROOT/build-work}"
RAW_ROOT="${RAW_ROOT:-}"
SDFA_ROOT="${SDFA_ROOT:-}"
SDFA_JAR="${SDFA_JAR:-}"
ANNOTATION_ECC_JAR="${ANNOTATION_ECC_JAR:-}"
ECC_JAR="${ECC_JAR:-}"
JAVA_BIN="${JAVA_BIN:-java}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
THREADS="${THREADS:-4}"
STRICT=0

usage() {
  cat <<'EOF'
Usage: bash build_annotation_ecc_resources.sh [options]

The default root is /srv/svlink/resources.
The script searches these raw layouts, in order:
  resources/releases/2026-10-05/GRCh38/raw
  resources/GRCh38/raw

Options:
  --resource-root DIR  resources root
  --raw-root DIR       explicitly select one GRCh38/raw directory
  --output-dir DIR     ECC output directory (default: resources/ecc)
  --sdfa-root DIR      SDFA project root
  --sdfa-jar FILE      jar containing SDFAProgram
  --annotation-jar FILE annotation-ecc.jar
  --ecc-jar FILE       ecc-alpha-5.1.jar
  --threads N
  --strict             fail on malformed records
EOF
}

while (($#)); do
  case "$1" in
    --resource-root) RESOURCE_ROOT="$2"; shift 2 ;;
    --raw-root) RAW_ROOT="$2"; shift 2 ;;
    --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
    --sdfa-root) SDFA_ROOT="$2"; shift 2 ;;
    --sdfa-jar) SDFA_JAR="$2"; shift 2 ;;
    --annotation-jar) ANNOTATION_ECC_JAR="$2"; shift 2 ;;
    --ecc-jar) ECC_JAR="$2"; shift 2 ;;
    --threads) THREADS="$2"; shift 2 ;;
    --strict) STRICT=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ "$THREADS" =~ ^[1-9][0-9]*$ ]] || { echo "THREADS must be positive" >&2; exit 2; }
if [[ -n "$SDFA_ROOT" ]]; then
  [[ -n "$SDFA_JAR" && -f "$SDFA_JAR" ]] || {
    for candidate in "$SDFA_ROOT/dist/SDFA.jar" "$SDFA_ROOT/out/artifacts/SDFA5_0_jar/SDFA5.0.jar" "$SDFA_ROOT/backend/libs/SDFA.jar"; do
      if [[ -f "$candidate" ]]; then SDFA_JAR="$candidate"; break; fi
    done
  }
  [[ -n "$ANNOTATION_ECC_JAR" ]] || ANNOTATION_ECC_JAR="$SDFA_ROOT/dist/annotation-ecc.jar"
  [[ -n "$ECC_JAR" ]] || ECC_JAR="$SDFA_ROOT/dist/lib/ecc-alpha-5.1.jar"
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
NORMALIZER="$SCRIPT_DIR/normalize_annotation_resource.py"
RAW_ROOTS=()
if [[ -n "$RAW_ROOT" ]]; then
  [[ -d "$RAW_ROOT" ]] && RAW_ROOTS+=("$RAW_ROOT")
else
  for candidate in \
    "$RESOURCE_ROOT/releases/2026-10-05/GRCh38/raw" \
    "$RESOURCE_ROOT/GRCh38/raw"; do
    [[ -d "$candidate" ]] && RAW_ROOTS+=("$candidate")
  done
fi
((${#RAW_ROOTS[@]} > 0)) || {
  echo "No GRCh38 raw directory found under $RESOURCE_ROOT" >&2
  echo "Use --raw-root /path/to/GRCh38/raw" >&2
  exit 1
}

mkdir -p "$OUTPUT_DIR/gene" "$OUTPUT_DIR/clinical" "$OUTPUT_DIR/dosage" \
  "$OUTPUT_DIR/interval" "$OUTPUT_DIR/known_sv" "$OUTPUT_DIR/regulatory" \
  "$WORK_DIR" "$RESOURCE_ROOT/metadata"

for required in "$SDFA_JAR" "$ANNOTATION_ECC_JAR" "$ECC_JAR" "$NORMALIZER"; do
  [[ -f "$required" ]] || { echo "Required file not found: $required" >&2; exit 1; }
done
command -v "$JAVA_BIN" >/dev/null || { echo "Java not found: $JAVA_BIN" >&2; exit 1; }
command -v "$PYTHON_BIN" >/dev/null || { echo "Python not found: $PYTHON_BIN" >&2; exit 1; }
command -v jar >/dev/null || { echo "JDK jar tool not found" >&2; exit 1; }
jar tf "$SDFA_JAR" | grep -q 'edu/sysu/pmglab/sdfa/command/SDFAProgram.class' ||
  { echo "SDFA jar does not contain SDFAProgram: $SDFA_JAR" >&2; exit 1; }

warn_missing() { echo "[skip] missing resource: $1" >&2; }
pick_rel() {
  local root relative
  for root in "${RAW_ROOTS[@]}"; do
    for relative in "$@"; do
      if [[ -f "$root/$relative" ]]; then printf '%s\n' "$root/$relative"; return 0; fi
    done
  done
  return 1
}
run_annotation_ecc() {
  local type="$1" input="$2" output="$3" source="$4" release="$5" report="$6"
  [[ -f "$input" ]] || { warn_missing "$input"; return 0; }
  echo "[annotation-ecc] $source $release -> $output"
  local -a command=(
    "$JAVA_BIN" -Xmx8g -cp "$ANNOTATION_ECC_JAR:$ECC_JAR"
    edu.sysu.pmglab.easytools.annotation.AnnotationEccProgram
    --type "$type" --input "$input" --output "$output" --assembly GRCh38
    --source "$source" --release "$release" --threads "$THREADS"
  )
  [[ -n "$report" && -f "$report" ]] && command+=(--assembly-report "$report")
  [[ "$STRICT" == 1 ]] && command+=(--strict)
  "${command[@]}"
}
run_sv_annotation_ecc() {
  local input="$1" output="$2" source="$3" release="$4" report="$5"
  [[ -f "$input" ]] || { warn_missing "$input"; return 0; }
  local filtered="$WORK_DIR/$(basename "$input").sv-only.vcf"
  "$PYTHON_BIN" "$NORMALIZER" filter-vcf --input "$input" --output "$filtered"
  if [[ ! -s "$filtered" ]] || ! grep -qv '^#' "$filtered"; then
    echo "[skip] no structural records recognized in $input; no ClinVar SV ECC was created" >&2
    return 0
  fi
  run_annotation_ecc clinvar "$filtered" "$output" "$source" "$release" "$report"
}
run_resource_ecc() {
  local kind="$1" input="$2" output="$3" name="$4" release="$5" mode="${6:-}"
  [[ -f "$input" ]] || { warn_missing "$input"; return 0; }
  local normalized="$WORK_DIR/$(basename "$output").normalized.tsv"
  case "$kind" in
    vcf) "$PYTHON_BIN" "$NORMALIZER" vcf --sv-only --input "$input" --output "$normalized" ;;
    bed) "$PYTHON_BIN" "$NORMALIZER" bed --input "$input" --output "$normalized" $mode ;;
    table) "$PYTHON_BIN" "$NORMALIZER" table --input "$input" --output "$normalized" ;;
    *) echo "Unknown resource kind: $kind" >&2; exit 2 ;;
  esac
  [[ -s "$normalized" ]] || { echo "[skip] no coordinate records: $input" >&2; return 0; }
  echo "[resource-ecc] $name $release -> $output"
  "$JAVA_BIN" -Xmx8g -cp "$SDFA_JAR:$ECC_JAR" \
    edu.sysu.pmglab.sdfa.command.SDFAProgram resource-build \
    --input "$normalized" --output "$output" --name "$name" --release "$release" \
    --assembly GRCh38 --contig-col 0 --start-col 1 --end-col 2 --id-col 3 \
    --threads "$THREADS" --block-size 65536
}

GENCODE="$(pick_rel gene/gencode/gencode.v50.primary_assembly.annotation.gtf.gz gene/gencode.v50.primary_assembly.annotation.gtf.gz || true)"
REFSEQ="$(pick_rel gene/refseq/GCF_000001405.40_GRCh38.p14_genomic.gtf.gz gene/GCF_000001405.40_GRCh38.p14_genomic.gtf.gz || true)"
ASSEMBLY_REPORT="$(pick_rel gene/refseq/GCF_000001405.40_GRCh38.p14_assembly_report.txt gene/GCF_000001405.40_GRCh38.p14_assembly_report.txt || true)"
CLINVAR="$(pick_rel clinical/clinvar/clinvar_20260928.vcf.gz clinical/clinvar_20260928.vcf.gz || true)"
CYTOBAND="$(pick_rel interval/ucsc/cytoBand.txt.gz cytoband/cytoBand.txt.gz cytoBand.txt.gz || true)"
GAP="$(pick_rel interval/ucsc/gap.txt.gz gap.txt.gz || true)"
DUPS="$(pick_rel interval/ucsc/genomicSuperDups.txt.gz genomicSuperDups.txt.gz || true)"
RMSK="$(pick_rel interval/ucsc/rmsk.txt.gz rmsk.txt.gz || true)"
CLINGEN_CNV="$(pick_rel dosage/clingen/ClinGen_recurrent_CNV_V2.1-hg38.bed ClinGen_recurrent_CNV_V2.1-hg38.bed || true)"
CLINGEN_GENE="$(pick_rel dosage/clingen/ClinGen_gene_curation_list_GRCh38.tsv ClinGen_gene_curation_list_GRCh38.tsv || true)"
CLINGEN_REGION="$(pick_rel dosage/clingen/ClinGen_region_curation_list_GRCh38.tsv ClinGen_region_curation_list_GRCh38.tsv || true)"
ENCODE="$(pick_rel regulatory/encode/ENCFF420VPZ.bed.gz regulatory/ENCFF420VPZ.bed.gz || true)"
GNOMAD="$(pick_rel known_sv/gnomad/gnomad.v4.1.sv.sites.vcf.gz population/gnomAD-SV/gnomad.v4.1.sv.sites.vcf.gz population/gnomad/gnomad.v4.1.sv.sites.vcf.gz || true)"
KG="$(pick_rel known_sv/1000g/1KGP_3202.gatksv_svtools_novelins.freeze_V3.wAF.vcf.gz population/1000g/1KGP_3202.gatksv_svtools_novelins.freeze_V3.wAF.vcf.gz || true)"
HGSVC_INS="$(pick_rel known_sv/hgsvc3/variants_GRCh38_sv_insdel_alt_HGSVC2024v1.0.vcf.gz population/hgsvc3/variants_GRCh38_sv_insdel_alt_HGSVC2024v1.0.vcf.gz || true)"
HGSVC_INV="$(pick_rel known_sv/hgsvc3/variants_GRCh38_sv_inv_sym_HGSVC2024v1.0.vcf.gz population/hgsvc3/variants_GRCh38_sv_inv_sym_HGSVC2024v1.0.vcf.gz || true)"
DBVAR102="$(pick_rel known_sv/dbvar/nstd102/vcf/nstd102.GRCh38.variant_region.vcf.gz population/dbvar/nstd102/vcf/nstd102.GRCh38.variant_region.vcf.gz || true)"
DBVAR186="$(pick_rel known_sv/dbvar/nstd186/vcf/nstd186.GRCh38.variant_region.vcf.gz population/dbvar/nstd186/vcf/nstd186.GRCh38.variant_region.vcf.gz || true)"

echo "[resource-root] $RESOURCE_ROOT"
echo "[raw-roots] ${RAW_ROOTS[*]}"
echo "[output-dir] $OUTPUT_DIR"

run_annotation_ecc gtf "$GENCODE" "$OUTPUT_DIR/gene/GENCODE_v50_GRCh38.ecc" GENCODE v50 "$ASSEMBLY_REPORT"
run_annotation_ecc gtf "$REFSEQ" "$OUTPUT_DIR/gene/RefSeq_RS2025_08_GRCh38.ecc" RefSeq RS2025_08 "$ASSEMBLY_REPORT"
run_sv_annotation_ecc "$CLINVAR" "$OUTPUT_DIR/clinical/ClinVar_SV_GRCh38_20260928.ecc" ClinVar 20260928 "$ASSEMBLY_REPORT"
run_annotation_ecc cytoband "$CYTOBAND" "$OUTPUT_DIR/interval/UCSC_cytoBand_GRCh38.ecc" UCSC hg38-current-table ""
run_resource_ecc bed "$GAP" "$OUTPUT_DIR/interval/UCSC_gap_GRCh38.ecc" UCSC_gap hg38-current-table "--contig-col 1 --start-col 2 --end-col 3 --id-col 4"
run_resource_ecc bed "$DUPS" "$OUTPUT_DIR/interval/UCSC_genomicSuperDups_GRCh38.ecc" UCSC_genomicSuperDups hg38-current-table "--contig-col 1 --start-col 2 --end-col 3 --id-col 4"
run_resource_ecc bed "$RMSK" "$OUTPUT_DIR/interval/UCSC_rmsk_GRCh38.ecc" UCSC_rmsk hg38-current-table "--contig-col 5 --start-col 6 --end-col 7 --id-col 10"
run_resource_ecc bed "$CLINGEN_CNV" "$OUTPUT_DIR/dosage/ClinGen_recurrent_CNV_v2.1_GRCh38.ecc" ClinGen_recurrent_CNV v2.1 ""
run_resource_ecc table "$CLINGEN_GENE" "$OUTPUT_DIR/dosage/ClinGen_gene_curation_GRCh38.ecc" ClinGen_gene_curation snapshot-2026-10-05 ""
run_resource_ecc table "$CLINGEN_REGION" "$OUTPUT_DIR/dosage/ClinGen_region_curation_GRCh38.ecc" ClinGen_region_curation snapshot-2026-10-05 ""
run_resource_ecc bed "$ENCODE" "$OUTPUT_DIR/regulatory/ENCODE_cCRE_GRCh38.ecc" ENCODE_cCRE ENCSR800VNX "--id-col 3"
run_resource_ecc vcf "$GNOMAD" "$OUTPUT_DIR/known_sv/gnomAD-SV_v4.1_GRCh38.ecc" gnomAD-SV v4.1 ""
run_resource_ecc vcf "$KG" "$OUTPUT_DIR/known_sv/1000G_SV_freezeV3_GRCh38.ecc" 1000G_SV freeze_V3 ""
run_resource_ecc vcf "$HGSVC_INS" "$OUTPUT_DIR/known_sv/HGSVC3_INSDEL_GRCh38.ecc" HGSVC3_INSDEL HGSVC2024v1.0 ""
run_resource_ecc vcf "$HGSVC_INV" "$OUTPUT_DIR/known_sv/HGSVC3_INV_GRCh38.ecc" HGSVC3_INV HGSVC2024v1.0 ""
run_resource_ecc vcf "$DBVAR102" "$OUTPUT_DIR/known_sv/dbVar_nstd102_GRCh38.ecc" dbVar_nstd102 archive_snapshot-2026-10-05 ""
run_resource_ecc vcf "$DBVAR186" "$OUTPUT_DIR/known_sv/dbVar_nstd186_GRCh38.ecc" dbVar_nstd186 archive_snapshot-2026-10-05 ""

find "$OUTPUT_DIR" -type f \( -name '*.ecc' -o -name '*.ranges.tsv' \) -print0 | sort -z | xargs -0 sha256sum > "$RESOURCE_ROOT/metadata/ecc.sha256"
find "$OUTPUT_DIR" -type f -name '*.ecc' -print | sort | while read -r file; do
  printf '%s\t%s\t%s\n' "$(basename "$file" .ecc)" GRCh38 "$file"
done > "$RESOURCE_ROOT/metadata/ecc-build-manifest.tsv"
printf 'resource_root\t%s\nraw_roots\t%s\noutput_dir\t%s\nbuilt_at_utc\t%s\n' "$RESOURCE_ROOT" "${RAW_ROOTS[*]}" "$OUTPUT_DIR" "$(date -u +%FT%TZ)" > "$RESOURCE_ROOT/metadata/ecc-build-summary.tsv"
echo "ECC build completed: $OUTPUT_DIR"
