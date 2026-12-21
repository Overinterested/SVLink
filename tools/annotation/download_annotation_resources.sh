#!/usr/bin/env bash
set -Eeuo pipefail

# Download the versioned annotation inputs used by SDFA-Web.
# This script downloads raw files only. It does not build ECC resources.
#
# Usage on web01:
#   cd /srv/svlink/resource
#   bash download_annotation_resources.sh
#
# Optional:
#   RESOURCE_ROOT=/srv/svlink/resource bash download_annotation_resources.sh
#   GNOMAD_SV_URL='https://...' DGV_URL='https://...' bash download_annotation_resources.sh
#   DOWNLOAD_ANNOTSV=1 bash download_annotation_resources.sh
#   DRY_RUN=1 bash download_annotation_resources.sh

RESOURCE_ROOT="${RESOURCE_ROOT:-/srv/svlink/resource}"
MAX_JOBS="${MAX_JOBS:-4}"
DRY_RUN="${DRY_RUN:-0}"
DOWNLOAD_ANNOTSV="${DOWNLOAD_ANNOTSV:-0}"
GNOMAD_SV_URL="${GNOMAD_SV_URL:-}"
DGV_URL="${DGV_URL:-}"

if ! [[ "$MAX_JOBS" =~ ^[1-9][0-9]*$ ]]; then
  echo "MAX_JOBS must be a positive integer" >&2
  exit 2
fi

for command in wget sha256sum md5sum awk sed mkdir basename date stat grep head; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "Required command not found: $command" >&2
    exit 2
  fi
done

GRCH38="$RESOURCE_ROOT/GRCh38"
CHM13="$RESOURCE_ROOT/CHM13"
REFERENCE="$RESOURCE_ROOT/reference"
MANIFEST="$RESOURCE_ROOT/download-manifest.tsv"
LICENSE_NOTES="$RESOURCE_ROOT/GRCh38/metadata/license-notes.md"

mkdir -p \
  "$GRCH38/raw/gene" \
  "$GRCH38/raw/cytoband" \
  "$GRCH38/raw/clinical" \
  "$GRCH38/raw/population" \
  "$GRCH38/raw/provenance" \
  "$GRCH38/metadata" \
  "$GRCH38/logs" \
  "$CHM13/raw/gene" \
  "$CHM13/metadata" \
  "$CHM13/logs" \
  "$REFERENCE/annotsv"

declare -a IDS ASSEMBLIES CATEGORIES RELEASES URLS RELPATHS CHECKSUM_URLS LICENSES CITATIONS NOTES STATUSES PIDS

register() {
  IDS+=("$1")
  ASSEMBLIES+=("$2")
  CATEGORIES+=("$3")
  RELEASES+=("$4")
  URLS+=("$5")
  RELPATHS+=("$6")
  CHECKSUM_URLS+=("$7")
  LICENSES+=("$8")
  CITATIONS+=("$9")
  NOTES+=("${10}")
  STATUSES+=("PENDING")
  PIDS+=("")
}

register \
  "gencode_GRCh38_v50" "GRCh38" "gene" "v50" \
  "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_50/gencode.v50.primary_assembly.annotation.gtf.gz" \
  "GRCh38/raw/gene/gencode.v50.primary_assembly.annotation.gtf.gz" \
  "" "review_required" "https://doi.org/10.1093/nar/gkad635" \
  "GENCODE release 50 primary-assembly GTF; retain GENCODE attribution and release metadata."

register \
  "refseq_GRCh38_latest" "GRCh38" "gene" "GRCh38.p14" \
  "https://ftp.ncbi.nlm.nih.gov/refseq/H_sapiens/annotation/GRCh38_latest/refseq_identifiers/GRCh38_latest_genomic.gtf.gz" \
  "GRCh38/raw/gene/GRCh38_latest_genomic.gtf.gz" \
  "" "public_domain_with_attribution" "https://doi.org/10.1093/nar/gkv1189" \
  "NCBI RefSeq latest GRCh38 annotation; verify the assembly report before normalization."

register \
  "refseq_GRCh38_assembly_report" "GRCh38" "gene" "GRCh38.p14" \
  "https://ftp.ncbi.nlm.nih.gov/refseq/H_sapiens/annotation/GRCh38_latest/refseq_identifiers/GRCh38_latest_assembly_report.txt" \
  "GRCh38/raw/gene/GRCh38_latest_assembly_report.txt" \
  "" "public_domain_with_attribution" "https://www.ncbi.nlm.nih.gov/refseq/" \
  "NCBI contig naming and assembly mapping; not an ECC input."

register \
  "cytoBand_GRCh38" "GRCh38" "cytoband" "hg38" \
  "https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/cytoBand.txt.gz" \
  "GRCh38/raw/cytoband/cytoBand.txt.gz" \
  "" "ucsc_attribution_required" "https://doi.org/10.1101/gr.229102" \
  "UCSC hg38 cytogenetic bands; normalize BED-like coordinates before ECC build."

register \
  "ClinVar_GRCh38_20260928" "GRCh38" "clinical" "20260928" \
  "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz" \
  "GRCh38/raw/clinical/clinvar_20260928.vcf.gz" \
  "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz.md5" \
  "clinvar_attribution_required" "https://doi.org/10.1093/nar/gkt1113" \
  "Fixed ClinVar release; use the matching TBI and MD5 resources."

register \
  "ClinVar_GRCh38_20260928_tbi" "GRCh38" "clinical" "20260928" \
  "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz.tbi" \
  "GRCh38/raw/clinical/clinvar_20260928.vcf.gz.tbi" \
  "" "clinvar_attribution_required" "https://doi.org/10.1093/nar/gkt1113" \
  "Tabix index paired with the fixed ClinVar release; not normalized independently."

register \
  "ClinVar_GRCh38_20260928_md5" "GRCh38" "clinical" "20260928" \
  "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz.md5" \
  "GRCh38/raw/clinical/clinvar_20260928.vcf.gz.md5" \
  "" "clinvar_attribution_required" "https://www.ncbi.nlm.nih.gov/clinvar/docs/maintenance_use/" \
  "Official MD5 sidecar for the fixed ClinVar release."

register \
  "dbVar_FTP_Manifest" "GRCh38" "provenance" "2026-04-09" \
  "https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/dbVar_FTP_Manifest.xml" \
  "GRCh38/raw/provenance/dbVar_FTP_Manifest.xml" \
  "" "ncbi_attribution_required" "https://www.ncbi.nlm.nih.gov/dbvar/" \
  "Official dbVar manifest; select a specific GRCh38 study or nonredundant file only after inspecting this manifest."

register \
  "refseq_CHM13_v2" "CHM13" "gene" "T2T-CHM13v2.0" \
  "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/GCF_009914755.1_T2T-CHM13v2.0_genomic.gtf.gz" \
  "CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_genomic.gtf.gz" \
  "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/md5checksums.txt" \
  "public_domain_with_attribution" "https://doi.org/10.1126/science.abj6987" \
  "Native RefSeq annotation on T2T-CHM13v2.0; never mix with GRCh38 coordinates."

register \
  "refseq_CHM13_assembly_report" "CHM13" "gene" "T2T-CHM13v2.0" \
  "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" \
  "CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" \
  "" "public_domain_with_attribution" "https://www.ncbi.nlm.nih.gov/assembly/GCF_009914755.1/" \
  "CHM13 contig naming and assembly mapping; not an ECC input."

register \
  "refseq_CHM13_md5checksums" "CHM13" "provenance" "T2T-CHM13v2.0" \
  "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/md5checksums.txt" \
  "CHM13/raw/gene/md5checksums.txt" \
  "" "public_domain_with_attribution" "https://www.ncbi.nlm.nih.gov/assembly/GCF_009914755.1/" \
  "Official NCBI checksum manifest for CHM13 assembly files."

if [[ -n "$GNOMAD_SV_URL" ]]; then
  gnomad_name="$(basename "${GNOMAD_SV_URL%%\?*}")"
  [[ -n "$gnomad_name" && "$gnomad_name" != "/" ]] || gnomad_name="gnomad_sv_resource"
  register \
    "gnomAD_SV" "GRCh38" "population" "dynamic" "$GNOMAD_SV_URL" \
    "GRCh38/raw/population/gnomAD-SV/$gnomad_name" \
    "" "license_review_required" "https://gnomad.broadinstitute.org/downloads" \
    "URL supplied by operator; verify release, assembly, terms and checksum before public deployment."
else
  register \
    "gnomAD_SV" "GRCh38" "population" "dynamic" "manual URL" \
    "GRCh38/raw/population/gnomAD-SV/" "" "license_review_required" \
    "https://gnomad.broadinstitute.org/downloads" \
    "PENDING_MANUAL_URL: export GNOMAD_SV_URL with the current official GRCh38 SV URL."
  STATUSES[$(( ${#STATUSES[@]} - 1 ))]="PENDING_MANUAL_URL"
fi

if [[ -n "$DGV_URL" ]]; then
  dgv_name="$(basename "${DGV_URL%%\?*}")"
  [[ -n "$dgv_name" && "$dgv_name" != "/" ]] || dgv_name="dgv_resource"
  register \
    "DGV" "GRCh38" "population" "dynamic" "$DGV_URL" \
    "GRCh38/raw/population/DGV/$dgv_name" \
    "" "license_review_required" "https://dgv.tcag.ca/dgv/app/downloads" \
    "URL supplied by operator; verify DGV release, assembly, terms and checksum before public deployment."
else
  register \
    "DGV" "GRCh38" "population" "dynamic" "manual URL" \
    "GRCh38/raw/population/DGV/" "" "license_review_required" \
    "https://dgv.tcag.ca/dgv/app/downloads" \
    "PENDING_MANUAL_URL: export DGV_URL with the current official GRCh38 file URL."
  STATUSES[$(( ${#STATUSES[@]} - 1 ))]="PENDING_MANUAL_URL"
fi

if [[ "$DOWNLOAD_ANNOTSV" == "1" ]]; then
  register \
    "AnnotSV_Human_3.5_reference" "GRCh38" "reference_only" "3.5" \
    "https://www.lbgi.fr/~geoffroy/Annotations/Annotations_Human_3.5.tar.gz" \
    "reference/annotsv/Annotations_Human_3.5.tar.gz" \
    "" "license_review_required" "https://doi.org/10.1093/nar/gkad426" \
    "Optional approximately 5.3 GB AnnotSV bundle; reference only, not an SDFA ECC input."
else
  register \
    "AnnotSV_Human_3.5_reference" "GRCh38" "reference_only" "3.5" \
    "https://www.lbgi.fr/~geoffroy/Annotations/Annotations_Human_3.5.tar.gz" \
    "reference/annotsv/Annotations_Human_3.5.tar.gz" \
    "" "license_review_required" "https://doi.org/10.1093/nar/gkad426" \
    "SKIPPED: export DOWNLOAD_ANNOTSV=1 to download; reference only, not an SDFA ECC input."
  STATUSES[$(( ${#STATUSES[@]} - 1 ))]="SKIPPED"
fi

now() { date -u '+%Y-%m-%dT%H:%M:%SZ'; }

file_size() {
  if stat -c '%s' "$1" >/dev/null 2>&1; then
    stat -c '%s' "$1"
  else
    stat -f '%z' "$1"
  fi
}

write_manifest() {
  local i file size hash
  {
    printf 'resource_id\tassembly\tcategory\trelease\tsource_url\tlocal_path\tstatus\tdownload_started\tdownload_finished\tfile_size\tsha256\tofficial_checksum_url\tlicense_status\tcitation_url\tnotes\n'
    for i in "${!IDS[@]}"; do
      file="$RESOURCE_ROOT/${RELPATHS[$i]}"
      size=''
      hash=''
      if [[ -f "$file" ]]; then
        size="$(file_size "$file")"
        hash="$(sha256sum "$file" | awk '{print $1}')"
      fi
      printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
        "${IDS[$i]}" "${ASSEMBLIES[$i]}" "${CATEGORIES[$i]}" "${RELEASES[$i]}" \
        "${URLS[$i]}" "${RELPATHS[$i]}" "${STATUSES[$i]}" \
        "${STARTED[$i]:-}" "${FINISHED[$i]:-}" "$size" "$hash" \
        "${CHECKSUM_URLS[$i]}" "${LICENSES[$i]}" "${CITATIONS[$i]}" "${NOTES[$i]}"
    done
  } > "$MANIFEST"
}

write_license_notes() {
  cat > "$LICENSE_NOTES" <<'EOF'
# Resource license and attribution notes

This directory stores raw files downloaded from their official providers. The
download manifest records the source URL, release, checksum and citation.

- GENCODE: retain the GENCODE attribution and release metadata. Review the
  GENCODE data-usage terms before public redistribution.
- NCBI RefSeq, ClinVar and dbVar: retain NCBI attribution and cite the official
  database publications. ClinVar data require attribution and are not a
  substitute for professional clinical review.
- UCSC cytoband: retain UCSC Genome Browser attribution.
- gnomAD-SV and DGV: terms and redistribution conditions must be checked for
  the selected release before public deployment.
- AnnotSV: the optional tarball is reference-only, remains under its original
  source terms, and must not be redistributed as SDFA-owned data without a
  resource-by-resource license review.
- CHM13: T2T-CHM13v2.0 and its RefSeq annotation are kept in a separate
  assembly namespace and must not be mixed with GRCh38 resources.
EOF
}

declare -a STARTED FINISHED
for i in "${!IDS[@]}"; do STARTED+=(""); FINISHED+=(""); done
write_license_notes
write_manifest

running=()

launch_download() {
  local i="$1" output log directory
  [[ "${STATUSES[$i]}" == "PENDING" ]] || return 0
  output="$RESOURCE_ROOT/${RELPATHS[$i]}"
  directory="$(dirname "$output")"
  log="$directory/${IDS[$i]}.download.log"
  mkdir -p "$directory"
  STARTED[$i]="$(now)"
  STATUSES[$i]="DOWNLOADING"
  if [[ "$DRY_RUN" == "1" ]]; then
    FINISHED[$i]="$(now)"
    STATUSES[$i]="DRY_RUN"
    return 0
  fi
  echo "[$(now)] starting ${IDS[$i]} -> $output"
  nohup wget -c --tries=10 --timeout=60 --waitretry=10 \
    "${URLS[$i]}" -O "$output" > "$log" 2>&1 &
  PIDS[$i]=$!
  running+=("$i")
}

finish_batch() {
  local i output
  if (( ${#running[@]} == 0 )); then
    return 0
  fi
  for i in "${running[@]}"; do
    output="$RESOURCE_ROOT/${RELPATHS[$i]}"
    if wait "${PIDS[$i]}" && [[ -s "$output" ]]; then
      STATUSES[$i]="DOWNLOADED"
      FINISHED[$i]="$(now)"
      echo "[$(now)] completed ${IDS[$i]} ($(file_size "$output") bytes)"
    else
      STATUSES[$i]="FAILED"
      FINISHED[$i]="$(now)"
      echo "[$(now)] FAILED ${IDS[$i]}; see $(dirname "$output")/${IDS[$i]}.download.log" >&2
    fi
  done
  running=()
  write_manifest
}

for i in "${!IDS[@]}"; do
  launch_download "$i"
  if (( ${#running[@]} >= MAX_JOBS )); then
    finish_batch
  fi
done
finish_batch

verify_md5_sidecar() {
  local target="$1" sidecar="$2" expected actual base
  [[ -s "$target" && -s "$sidecar" ]] || return 0
  base="$(basename "$target")"
  expected="$(awk -v name="$base" '$0 ~ name || NF == 1 {for (i = 1; i <= NF; i++) if (length($i) == 32 && $i !~ /[^0-9a-fA-F]/) {print $i; exit}}' "$sidecar")"
  [[ -n "$expected" ]] || return 0
  actual="$(md5sum "$target" | awk '{print $1}')"
  if [[ "${expected,,}" != "${actual,,}" ]]; then
    echo "MD5 mismatch: $target" >&2
    return 1
  fi
}

verify_chm13_md5() {
  local target="$CHM13/raw/gene/GCF_009914755.1_T2T-CHM13v2.0_genomic.gtf.gz"
  local checksums="$CHM13/raw/gene/md5checksums.txt"
  local base expected actual
  [[ -s "$target" && -s "$checksums" ]] || return 0
  base="$(basename "$target")"
  expected="$(awk -v name="$base" '$0 ~ name {print $1; exit}' "$checksums")"
  [[ -n "$expected" ]] || return 0
  actual="$(md5sum "$target" | awk '{print $1}')"
  if [[ "${expected,,}" != "${actual,,}" ]]; then
    echo "CHM13 MD5 mismatch: $target" >&2
    return 1
  fi
}

clinvar="$GRCH38/raw/clinical/clinvar_20260928.vcf.gz"
clinvar_md5="$GRCH38/raw/clinical/clinvar_20260928.vcf.gz.md5"
clinvar_index=-1
for i in "${!IDS[@]}"; do
  if [[ "${IDS[$i]}" == "ClinVar_GRCh38_20260928" ]]; then
    clinvar_index="$i"
    break
  fi
done
if [[ "$clinvar_index" != "-1" && ( "${STATUSES[$clinvar_index]}" == "DOWNLOADED" || "${STATUSES[$clinvar_index]}" == "DRY_RUN" ) ]]; then
  if [[ "$DRY_RUN" != "1" ]] && ! verify_md5_sidecar "$clinvar" "$clinvar_md5"; then
    STATUSES[$clinvar_index]="FAILED_CHECKSUM"
  fi
fi

if [[ "$DRY_RUN" != "1" ]] && ! verify_chm13_md5; then
  for i in "${!IDS[@]}"; do
    if [[ "${IDS[$i]}" == "refseq_CHM13_v2" ]]; then STATUSES[$i]="FAILED_CHECKSUM"; fi
  done
fi

if [[ "$DRY_RUN" != "1" ]]; then
  sha256sum "$GRCH38/raw"/*/* "$CHM13/raw"/*/* > "$GRCH38/metadata/raw.sha256" 2>/dev/null || true
fi
write_manifest

echo
echo "Resource root: $RESOURCE_ROOT"
echo "Manifest: $MANIFEST"
echo
column -t -s $'\t' "$MANIFEST" 2>/dev/null || cat "$MANIFEST"
echo
echo "Manual URL resources:"
echo "  GNOMAD_SV_URL=https://gnomad.broadinstitute.org/downloads"
echo "  DGV_URL=https://dgv.tcag.ca/dgv/app/downloads"
echo
echo "Raw download phase completed. No ECC files were built."

if grep -q $'\tFAILED\|\tFAILED_CHECKSUM' "$MANIFEST"; then
  echo "One or more resources failed; rerun with wget -c after checking logs." >&2
  exit 1
fi
