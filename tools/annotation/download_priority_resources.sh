#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C

# Download the next resource batch for /srv/svlink.
# Run the whole script with nohup on the server; each file uses wget -c and is
# written to a .part file before atomic rename. No ECC is built in this phase.

ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
RELEASE="${RESOURCE_RELEASE:-2026-10-09}"
GRCH38="$ROOT/releases/$RELEASE/GRCh38/raw"
CHM13="$ROOT/releases/$RELEASE/CHM13/raw"
SNV="$ROOT/releases/$RELEASE/GRCh38/snv"
ENH="$ROOT/releases/$RELEASE/GRCh38/raw/regulatory/enhancerdb2"
LOG="$ROOT/releases/$RELEASE/logs"
MODE="all"

usage(){ cat <<'EOF'
Usage: bash download_priority_resources.sh [--download|--plan]

Environment:
  RESOURCE_ROOT=/srv/svlink/resources
  RESOURCE_RELEASE=2026-10-09
  UMAP_URL=<verified Umap GRCh38 URL>       optional; not guessed
  DBNSFP_URL=<licensed dbNSFP URL>          optional; not downloaded when local files exist
EOF
}
while (($#)); do case "$1" in --download) MODE=download; shift;; --plan) MODE=plan; shift;; -h|--help) usage; exit 0;; *) echo "Unknown option: $1" >&2; exit 2;; esac; done

declare -a IDS URLS OUTS NOTES
add(){ IDS+=("$1"); URLS+=("$2"); OUTS+=("$3"); NOTES+=("$4"); }
add clinvar_20261004_vcf "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261004.vcf.gz" "$GRCH38/clinical/clinvar/clinvar_20261004.vcf.gz" "ClinVar GRCh38 fixed snapshot"
add clinvar_20261004_tbi "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261004.vcf.gz.tbi" "$GRCH38/clinical/clinvar/clinvar_20261004.vcf.gz.tbi" "ClinVar Tabix index"
add clinvar_20261004_md5 "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261004.vcf.gz.md5" "$GRCH38/clinical/clinvar/clinvar_20261004.vcf.gz.md5" "ClinVar official MD5"
add clinvar_variant_summary "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz" "$GRCH38/clinical/clinvar/variant_summary.txt.gz" "ClinVar long-form attributes"
add clingen_gene "https://ftp.clinicalgenome.org/ClinGen_gene_curation_list_GRCh38.tsv" "$GRCH38/dosage/clingen/ClinGen_gene_curation_list_GRCh38.tsv" "ClinGen gene dosage curation"
add clingen_region "https://ftp.clinicalgenome.org/ClinGen_region_curation_list_GRCh38.tsv" "$GRCH38/dosage/clingen/ClinGen_region_curation_list_GRCh38.tsv" "ClinGen region dosage curation"
add clingen_recurrent_cnv "https://ftp.clinicalgenome.org/ClinGen_recurrent_CNV_V2.1-hg38.bed" "$GRCH38/dosage/clingen/ClinGen_recurrent_CNV_V2.1-hg38.bed" "ClinGen recurrent CNV"
# dbSNP GRCh38 is intentionally excluded from the first WebServe release.
# It is approximately 29.5 GB compressed and is not needed for the initial SV
# annotation story. Keep this decision explicit rather than blocking later
# resources on a large wget job.
add chm13_refseq_gtf "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/GCF_009914755.1_T2T-CHM13v2.0_genomic.gtf.gz" "$CHM13/gene/GCF_009914755.1_T2T-CHM13v2.0_genomic.gtf.gz" "Native RefSeq T2T-CHM13v2.0"
add chm13_assembly_report "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" "$CHM13/gene/GCF_009914755.1_T2T-CHM13v2.0_assembly_report.txt" "CHM13 contig mapping"
add chm13_checksums "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/009/914/755/GCF_009914755.1_T2T-CHM13v2.0/md5checksums.txt" "$CHM13/gene/md5checksums.txt" "CHM13 official checksums"
add hgsvc3_chm13_insdel "https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/T2T-CHM13/variants_T2T-CHM13_sv_insdel_alt_HGSVC2024v1.0.vcf.gz" "$CHM13/known_sv/hgsvc3/variants_T2T-CHM13_sv_insdel_alt_HGSVC2024v1.0.vcf.gz" "HGSVC3 native CHM13 INS/DEL"
add hgsvc3_chm13_insdel_csi "https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/T2T-CHM13/variants_T2T-CHM13_sv_insdel_alt_HGSVC2024v1.0.vcf.gz.csi" "$CHM13/known_sv/hgsvc3/variants_T2T-CHM13_sv_insdel_alt_HGSVC2024v1.0.vcf.gz.csi" "HGSVC3 CHM13 CSI index"
add hgsvc3_chm13_inv "https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/T2T-CHM13/variants_T2T-CHM13_sv_inv_sym_HGSVC2024v1.0.vcf.gz" "$CHM13/known_sv/hgsvc3/variants_T2T-CHM13_sv_inv_sym_HGSVC2024v1.0.vcf.gz" "HGSVC3 native CHM13 inversions"
add hgsvc3_chm13_inv_csi "https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/T2T-CHM13/variants_T2T-CHM13_sv_inv_sym_HGSVC2024v1.0.vcf.gz.csi" "$CHM13/known_sv/hgsvc3/variants_T2T-CHM13_sv_inv_sym_HGSVC2024v1.0.vcf.gz.csi" "HGSVC3 CHM13 CSI index"
add phylop100way "https://hgdownload.soe.ucsc.edu/goldenpath/hg38/phyloP100way/hg38.phyloP100way.bw" "$GRCH38/interval/ucsc/hg38.phyloP100way.bw" "UCSC phyloP 100-way; keep as bigWig"
add phastcons100way "https://hgdownload.soe.ucsc.edu/goldenpath/hg38/phastCons100way/hg38.phastCons100way.bw" "$GRCH38/interval/ucsc/hg38.phastCons100way.bw" "UCSC phastCons 100-way; keep as bigWig"
add enhancerdb2_hg19 "https://lcbb.swjtu.edu.cn/enhancerDB2.0/downloadfile/hg19_enhancer.txt" "$ENH/hg19_enhancer.txt" "EnhancerDB2.0 human; hg19 source coordinates"
add enhancerdb2_chain "https://hgdownload.soe.ucsc.edu/goldenpath/hg19/liftOver/hg19ToHg38.over.chain.gz" "$ENH/hg19ToHg38.over.chain.gz" "UCSC hg19 to hg38 chain"

if [[ -n "${UMAP_URL:-}" ]]; then add umap_custom "$UMAP_URL" "$GRCH38/interval/umap/umap_grch38.bed.gz" "Umap URL supplied by operator"; fi
if [[ -n "${DBNSFP_URL:-}" ]]; then add dbnsfp_custom "$DBNSFP_URL" "$SNV/dbnsfp/dbNSFP.tsv.gz" "dbNSFP URL supplied after license review"; fi

if [[ "$MODE" == plan ]]; then
  for i in "${!IDS[@]}"; do asm=GRCh38; [[ "${IDS[$i]}" == chm13_* || "${IDS[$i]}" == hgsvc3_chm13_* ]] && asm=CHM13; printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "${IDS[$i]}" "$asm" "resource" "$RELEASE" "${URLS[$i]}" "${OUTS[$i]}" "PLANNED" "${NOTES[$i]}"; done
  if [[ -f "$SNV/dbnsfp/dbNSFP5.4a_grch38.gz" ]]; then
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' dbnsfp_5.4a_grch38 GRCh38 snv 5.4a local-file "$SNV/dbnsfp/dbNSFP5.4a_grch38.gz" LOCAL_PRESENT 'License review and BGZF/Tabix normalization pending'
  fi
  exit 0
fi

mkdir -p "$GRCH38/clinical/clinvar" "$GRCH38/dosage/clingen" "$GRCH38/gene" \
  "$GRCH38/interval/ucsc" "$GRCH38/regulatory/enhancerdb2" "$CHM13/gene" \
  "$CHM13/known_sv/hgsvc3" "$SNV/dbsnp" "$SNV/dbnsfp" "$LOG" "$ROOT/metadata"
printf 'resource_id\tassembly\tcategory\trelease\tsource_url\tlocal_path\tstatus\tnotes\n' > "$ROOT/releases/$RELEASE/download-manifest.tsv"
if [[ -f "$SNV/dbnsfp/dbNSFP5.4a_grch38.gz" ]]; then
  printf 'dbnsfp_5.4a_grch38\tGRCh38\tsnv\t5.4a\tlocal-file\t%s\tLOCAL_PRESENT\tLicense review and BGZF/Tabix normalization pending\n' "$SNV/dbnsfp/dbNSFP5.4a_grch38.gz" >> "$ROOT/releases/$RELEASE/download-manifest.tsv"
fi

download_one(){ local i="$1" out="${OUTS[$1]}" url="${URLS[$1]}"; mkdir -p "$(dirname "$out")"; echo "[$(date -u +%FT%TZ)] GET ${IDS[$i]}" | tee -a "$LOG/${IDS[$i]}.log"; wget -c "$url" -O "$out.part" >> "$LOG/${IDS[$i]}.log" 2>&1; [[ -s "$out.part" ]] || return 1; mv -f "$out.part" "$out"; }
for i in "${!IDS[@]}"; do status=DOWNLOADED; if download_one "$i"; then :; else status=FAILED; fi; asm=GRCh38; [[ "${IDS[$i]}" == chm13_* || "${IDS[$i]}" == hgsvc3_chm13_* ]] && asm=CHM13; printf '%s\t%s\tpriority\t%s\t%s\t%s\t%s\t%s\n' "${IDS[$i]}" "$asm" "$RELEASE" "${URLS[$i]}" "${OUTS[$i]}" "$status" "${NOTES[$i]}" >> "$ROOT/releases/$RELEASE/download-manifest.tsv"; done
find "$ROOT/releases/$RELEASE" -type f -not -path '*/logs/*' -exec sha256sum {} + > "$ROOT/releases/$RELEASE/sha256.tsv"
echo "Download phase complete. Run build_priority_resources.sh --build-ecc separately."
