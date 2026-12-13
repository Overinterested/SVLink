#!/usr/bin/env bash
# Verified 2026-10-05. Raw inputs only; no ECC build or record merging.
set -euo pipefail
export LC_ALL=C
RESOURCE_ROOT="${RESOURCE_ROOT:-${HOME:?HOME must identify the current user}/AnnotSDSV/resource/releases/2026-10-05}"
MAX_JOBS="${MAX_JOBS:-2}"
groups=" core "
plan=0; verify=0; custom_only=0; custom=""
usage() {
  echo "Usage: bash $0 [--root DIR] [--plan|--verify] [--legacy] [--benchmark]"
  echo "       [--extended] [--opentargets] [--experimental] [--custom-tsv FILE] [--custom-only]"
  echo "Default: GRCh38 core inputs; MAX_JOBS=2."
  echo "Destination: $RESOURCE_ROOT (override with RESOURCE_ROOT or --root)."
}
while (($#)); do
  case "$1" in
    --root|--custom-tsv)
      (($# >= 2)) || { usage >&2; exit 2; }
      if [[ "$1" == --root ]]; then RESOURCE_ROOT="$2"; else custom="$2"; fi
      shift 2 ;;
    --plan) plan=1; shift ;;
    --verify) verify=1; shift ;;
    --custom-only) custom_only=1; shift ;;
    --legacy|--benchmark|--extended|--opentargets|--experimental)
      groups="${groups}${1#--} "; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ "$MAX_JOBS" =~ ^[1-9][0-9]*$ && "$MAX_JOBS" -le 16 ]] ||
  { echo "MAX_JOBS must be 1..16" >&2; exit 2; }
[[ "$RESOURCE_ROOT" == /* && "$RESOURCE_ROOT" != *$'\n'* && "$RESOURCE_ROOT" != *$'\t'* ]] ||
  { echo "RESOURCE_ROOT must be absolute, without tabs/newlines" >&2; exit 2; }
[[ "$custom_only" == 0 || -n "$custom" ]] ||
  { echo "--custom-only requires --custom-tsv" >&2; exit 2; }

catalog() {
cat <<'RESOURCE_CATALOG'
core	GENCODE	GRCh38	genome	v50	GRCh38/raw/gene/gencode/gencode.v50.primary_assembly.annotation.gtf.gz	https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_50/gencode.v50.primary_assembly.annotation.gtf.gz	289b91e5e95e8b0450d223246f10a12e	124650284
core	RefSeq	GRCh38	genome	RS_2025_08	GRCh38/raw/gene/refseq/GCF_000001405.40_GRCh38.p14_genomic.gtf.gz	https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_genomic.gtf.gz	a561524a1ac438a2a95aed54d00e490e	56947363
core	RefSeq	GRCh38	metadata	GRCh38.p14	GRCh38/raw/gene/refseq/GCF_000001405.40_GRCh38.p14_assembly_report.txt	https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_assembly_report.txt	21f3ac4aa8245a99eb874082051b9dde	80454
core	RefSeq	GRCh38	metadata	RS_2025_08	GRCh38/raw/gene/refseq/README_GCF_000001405.40-RS_2025_08	https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/README_GCF_000001405.40-RS_2025_08	b8b3776ac2911e98a18532e4319839b5	2108
core	ClinVar	GRCh38	clinical	20260928	GRCh38/raw/clinical/clinvar/clinvar_20260928.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz	707723f0a08d1d711eb1c1de660a9098	198125411
core	ClinVar	GRCh38	index	20260928	GRCh38/raw/clinical/clinvar/clinvar_20260928.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz.tbi	-	611445
core	ClinVar	GRCh38	clinical	snapshot-2026-10-05	GRCh38/raw/clinical/clinvar/variant_summary.txt.gz	https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz	a391afa7d9f48676fab45c0d0ef282ad	450727547
extended	ClinVar	GRCh38	clinical	snapshot-2026-10-05	GRCh38/raw/clinical/clinvar/submission_summary.txt.gz	https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/submission_summary.txt.gz	64cc42bd87de1798f07b97e23b8e0fc3	394172714
core	ClinGen	GRCh38	dosage	snapshot-2026-10-05	GRCh38/raw/dosage/clingen/ClinGen_gene_curation_list_GRCh38.tsv	https://ftp.clinicalgenome.org/ClinGen_gene_curation_list_GRCh38.tsv	fb778a2087f0483b35f02ecab3e49dc7	248538
core	ClinGen	GRCh38	dosage	snapshot-2026-10-05	GRCh38/raw/dosage/clingen/ClinGen_region_curation_list_GRCh38.tsv	https://ftp.clinicalgenome.org/ClinGen_region_curation_list_GRCh38.tsv	e61dcd18af25f1c0d3dc7811518ac947	98881
core	ClinGen	GRCh38	dosage	2.1	GRCh38/raw/dosage/clingen/ClinGen_recurrent_CNV_V2.1-hg38.bed	https://ftp.clinicalgenome.org/ClinGen_recurrent_CNV_V2.1-hg38.bed	-	15822
core	gnomAD-SV	GRCh38	population	4.1	GRCh38/raw/known_sv/gnomad/gnomad.v4.1.sv.sites.vcf.gz	https://gnomad-public-us-east-1.s3.amazonaws.com/release/4.1/genome_sv/gnomad.v4.1.sv.sites.vcf.gz	3ee614951c2f0c36659842876f7ce0ba	1743544245
core	gnomAD-SV	GRCh38	index	4.1	GRCh38/raw/known_sv/gnomad/gnomad.v4.1.sv.sites.vcf.gz.tbi	https://gnomad-public-us-east-1.s3.amazonaws.com/release/4.1/genome_sv/gnomad.v4.1.sv.sites.vcf.gz.tbi	-	511659
core	UCSC	GRCh38	cytoband	hg38-current-table	GRCh38/raw/interval/ucsc/cytoBand.txt.gz	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/cytoBand.txt.gz	-	12118
core	UCSC	GRCh38	cytoband	hg38-current-table	GRCh38/raw/interval/ucsc/cytoBand.sql	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/cytoBand.sql	-	1566
core	UCSC	GRCh38	breakpoint	hg38-current-table	GRCh38/raw/interval/ucsc/gap.txt.gz	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/gap.txt.gz	-	12368
core	UCSC	GRCh38	breakpoint	hg38-current-table	GRCh38/raw/interval/ucsc/gap.sql	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/gap.sql	-	1661
core	UCSC	GRCh38	breakpoint	hg38-current-table	GRCh38/raw/interval/ucsc/genomicSuperDups.txt.gz	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/genomicSuperDups.txt.gz	-	4202400
core	UCSC	GRCh38	breakpoint	hg38-current-table	GRCh38/raw/interval/ucsc/genomicSuperDups.sql	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/genomicSuperDups.sql	-	2492
core	UCSC	GRCh38	breakpoint	hg38-current-table	GRCh38/raw/interval/ucsc/rmsk.txt.gz	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/rmsk.txt.gz	-	155633856
core	UCSC	GRCh38	breakpoint	hg38-current-table	GRCh38/raw/interval/ucsc/rmsk.sql	https://hgdownload.soe.ucsc.edu/goldenpath/hg38/database/rmsk.sql	-	1920
legacy	SCREEN	GRCh38	regulatory	Registry-V3	GRCh38/raw/regulatory/screen/GRCh38-cCREs.Registry-V3.bed	https://downloads.wenglab.org/Registry-V3/GRCh38-cCREs.bed	220dfa7f897a080ecb5bf7235c67cf89	63732631
core	dbVar_nstd102	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd102/vcf/nstd102.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd102.GRCh38.variant_region.vcf.gz	b1825ce609829e44e586947aecd63256	2398888
core	dbVar_nstd102	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd102/vcf/nstd102.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd102.GRCh38.variant_region.vcf.gz.tbi	90d670db9c96de8fbfa0ddfe0296ab95	25922
core	dbVar_nstd102	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd102/gvf/nstd102.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd102.GRCh38.variant_region.gvf.gz	9ec385c35b54a1b521cbc78d629f565a	3472355
core	dbVar_nstd102	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd102/tsv/nstd102.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd102.GRCh38.variant_region.tsv.gz	a7bf76ec8b509a5afa85fc426ff6b845	4680071
core	dbVar_nstd102	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd102/tsv/nstd102.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd102.GRCh38.variant_call.tsv.gz	7ead57a4c166ca42c0c76d1e94987f56	6937574
core	dbVar_nstd102	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd102/tsv/nstd102.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd102.meta.tsv.gz	b504d431c6fdd09ed7c3204429695f0a	798
core	dbVar_nstd186	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd186/vcf/nstd186.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd186.GRCh38.variant_region.vcf.gz	4bc62f18ff0ae8ca9f62b5313eccf326	3143256
core	dbVar_nstd186	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd186/vcf/nstd186.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd186.GRCh38.variant_region.vcf.gz.tbi	60cf5f862f9f5bd24ad7f468b1936017	398155
core	dbVar_nstd186	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd186/gvf/nstd186.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd186.GRCh38.variant_region.gvf.gz	41c916dca88debcd4e78baff6540694f	3277870
core	dbVar_nstd186	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd186/tsv/nstd186.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd186.GRCh38.variant_region.tsv.gz	1b8d57d17d3da034531bcace35daffb5	4829653
core	dbVar_nstd186	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd186/tsv/nstd186.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd186.GRCh38.variant_call.tsv.gz	07da9c47ead3fa01b6c2953dbae4525b	8214236
core	dbVar_nstd186	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd186/tsv/nstd186.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd186.meta.tsv.gz	6eccd62070d2ed1ea9a0761719a0cb05	963
legacy	dbVar_nstd166	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd166/vcf/nstd166.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd166.GRCh38.variant_region.vcf.gz	a5f1cc980fc4939a3bbafc35ecf0dc60	4785175
legacy	dbVar_nstd166	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd166/vcf/nstd166.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd166.GRCh38.variant_region.vcf.gz.tbi	3ae1a9c1b690b78197a85f9c0f401b34	356850
legacy	dbVar_nstd166	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd166/gvf/nstd166.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd166.GRCh38.variant_region.gvf.gz	0a84babc3a98a5a28e7a4a0320147f38	9646027
legacy	dbVar_nstd166	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd166/tsv/nstd166.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd166.GRCh38.variant_region.tsv.gz	3c40d4f3f72b938c016ba40d69be91cf	10768821
legacy	dbVar_nstd166	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd166/tsv/nstd166.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd166.GRCh38.variant_call.tsv.gz	6bfa81a5f5c7bdfe1373a02e7251a84e	16768900
legacy	dbVar_nstd166	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd166/tsv/nstd166.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd166.meta.tsv.gz	63b4955dae214690a6507a69ef2ecd89	1561
legacy	dbVar_estd219	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/estd219/vcf/estd219.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/estd219.GRCh38.variant_region.vcf.gz	1407e4c6baf0ebea668eb5f78fb04842	1289973
legacy	dbVar_estd219	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/estd219/vcf/estd219.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/estd219.GRCh38.variant_region.vcf.gz.tbi	64c4ac6c34974f3102f31859d16278f8	307123
legacy	dbVar_estd219	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/estd219/gvf/estd219.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/estd219.GRCh38.variant_region.gvf.gz	b5e7eab5497be9ff45780b523527fa33	2000369
legacy	dbVar_estd219	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/estd219/tsv/estd219.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/estd219.GRCh38.variant_region.tsv.gz	18674834d250b48419f1d2a84a392592	56936413
legacy	dbVar_estd219	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/estd219/tsv/estd219.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/estd219.GRCh38.variant_call.tsv.gz	2b675761510ce1b7f858cadad8218558	107938846
legacy	dbVar_estd219	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/estd219/tsv/estd219.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/estd219.meta.tsv.gz	ca7cb6d9f29577457960e3722cdbba02	26546
legacy	dbVar_nstd206	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd206/vcf/nstd206.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd206.GRCh38.variant_region.vcf.gz	4b9778e3621c64b874f6274bcf90c75d	3157503
legacy	dbVar_nstd206	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd206/vcf/nstd206.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd206.GRCh38.variant_region.vcf.gz.tbi	7a368cd151fc35de99524c01eb81530d	477914
legacy	dbVar_nstd206	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd206/gvf/nstd206.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd206.GRCh38.variant_region.gvf.gz	7adfd760de4601f44a7ebbcc6121e385	5117778
legacy	dbVar_nstd206	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd206/tsv/nstd206.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd206.GRCh38.variant_region.tsv.gz	5e54952cf133b99b2e0013e2a272e994	5630137
legacy	dbVar_nstd206	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd206/tsv/nstd206.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd206.GRCh38.variant_call.tsv.gz	4587bec26ce1f9271d2968308c9365bd	6850435
legacy	dbVar_nstd206	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd206/tsv/nstd206.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd206.meta.tsv.gz	1ec33c42c8782c6eebfce99cab91e26a	1479
legacy	dbVar_nstd152	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd152/vcf/nstd152.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd152.GRCh38.variant_region.vcf.gz	a1e3a0c17a0775280380ca1a8e5e4ed8	1693532
legacy	dbVar_nstd152	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd152/vcf/nstd152.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd152.GRCh38.variant_region.vcf.gz.tbi	3391c430e54f12213d006263c7412f86	280037
legacy	dbVar_nstd152	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd152/gvf/nstd152.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd152.GRCh38.variant_region.gvf.gz	6a3df0e9fb07229848b468855fbd8282	3146145
legacy	dbVar_nstd152	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd152/tsv/nstd152.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd152.GRCh38.variant_region.tsv.gz	ca612b029fef4167df9e2eca393a939c	4257636
legacy	dbVar_nstd152	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd152/tsv/nstd152.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd152.GRCh38.variant_call.tsv.gz	cc484e44d42f0efb560e940826d61b89	17418153
legacy	dbVar_nstd152	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd152/tsv/nstd152.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd152.meta.tsv.gz	5d4585b400b60b61fb1cb55a288349fc	1415
legacy	dbVar_nstd162	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd162/vcf/nstd162.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd162.GRCh38.variant_region.vcf.gz	668dffe66582300f1723f006edc74109	1459050
legacy	dbVar_nstd162	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd162/vcf/nstd162.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd162.GRCh38.variant_region.vcf.gz.tbi	38fabcb648083926a3e0a003ac10b1ec	313020
legacy	dbVar_nstd162	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd162/gvf/nstd162.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd162.GRCh38.variant_region.gvf.gz	1397fca57eb7f22938b18fca99fee115	2592183
legacy	dbVar_nstd162	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd162/tsv/nstd162.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd162.GRCh38.variant_region.tsv.gz	400f8d0a106359ecb354ebdc44cfe334	4984164
legacy	dbVar_nstd162	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd162/tsv/nstd162.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd162.GRCh38.variant_call.tsv.gz	b2dfdc84b8e7e60cf7a6c9a4d5c88ff9	12964293
legacy	dbVar_nstd162	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd162/tsv/nstd162.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd162.meta.tsv.gz	bbecbb474bca804a9f76c3813a708a4a	2107
legacy	dbVar_nstd200	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd200/vcf/nstd200.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd200.GRCh38.variant_region.vcf.gz	7b4b41b6cd5e31f256ca57fd50987e4e	4170745
legacy	dbVar_nstd200	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd200/vcf/nstd200.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd200.GRCh38.variant_region.vcf.gz.tbi	967d963032afe6f3431fdcf63a99dddb	230675
legacy	dbVar_nstd200	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd200/gvf/nstd200.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd200.GRCh38.variant_region.gvf.gz	b552f421e25122ef7d8553a24ab30b36	7667946
legacy	dbVar_nstd200	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd200/tsv/nstd200.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd200.GRCh38.variant_region.tsv.gz	afb08d97f4ea862353ee0ce3f102fad5	6714880
legacy	dbVar_nstd200	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd200/tsv/nstd200.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd200.GRCh38.variant_call.tsv.gz	fdd59aca5c551405ad0cdc5860e89328	10475210
legacy	dbVar_nstd200	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd200/tsv/nstd200.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd200.meta.tsv.gz	310fcb366013c7198242b4b27e1463db	1423
legacy	dbVar_nstd112	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd112/vcf/nstd112.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd112.GRCh38.variant_region.vcf.gz	90211dc2121d7fd73ddc20c6d4dcb059	243225
legacy	dbVar_nstd112	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd112/vcf/nstd112.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd112.GRCh38.variant_region.vcf.gz.tbi	b74551d50258c9120b29886f572fd689	89461
legacy	dbVar_nstd112	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd112/gvf/nstd112.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd112.GRCh38.variant_region.gvf.gz	d0b50d760e9ce9db32d11f66fe1fc190	377527
legacy	dbVar_nstd112	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd112/tsv/nstd112.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd112.GRCh38.variant_region.tsv.gz	e409d2fddaea383fba2fbd6aeb38013f	15693423
legacy	dbVar_nstd112	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd112/tsv/nstd112.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd112.GRCh38.variant_call.tsv.gz	e630d5a028814aa66c965b4662870e10	38665001
legacy	dbVar_nstd112	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd112/tsv/nstd112.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd112.meta.tsv.gz	7eabea4d42480440dece87caaec4c2ff	5794
legacy	dbVar_nstd171	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd171/vcf/nstd171.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd171.GRCh38.variant_region.vcf.gz	4a7aeb4f706bc40c10ee1fecfb9585e4	72760
legacy	dbVar_nstd171	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd171/vcf/nstd171.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd171.GRCh38.variant_region.vcf.gz.tbi	258c4e34b9b615b5461d06ca911080d4	50286
legacy	dbVar_nstd171	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd171/gvf/nstd171.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd171.GRCh38.variant_region.gvf.gz	1bce871a1e16dca35418c936b829d855	100273
legacy	dbVar_nstd171	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd171/tsv/nstd171.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd171.GRCh38.variant_region.tsv.gz	f38afee9fee4abe62a7b85e122c8b146	98455
legacy	dbVar_nstd171	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd171/tsv/nstd171.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd171.GRCh38.variant_call.tsv.gz	9b87df11ea6c197abf6e1de13ec1a3e4	122277
legacy	dbVar_nstd171	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd171/tsv/nstd171.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd171.meta.tsv.gz	3d6f245edab5453258212712fd54179c	3329
legacy	dbVar_nstd167	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd167/vcf/nstd167.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd167.GRCh38.variant_region.vcf.gz	c27b578403bbab156dcd605b04368e44	455767
legacy	dbVar_nstd167	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd167/vcf/nstd167.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd167.GRCh38.variant_region.vcf.gz.tbi	0c6907d553eb52f4eb44a845b2685012	217149
legacy	dbVar_nstd167	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd167/gvf/nstd167.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd167.GRCh38.variant_region.gvf.gz	a21bf785e7ba4f5e36e226bb340fc7ce	1008887
legacy	dbVar_nstd167	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd167/tsv/nstd167.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd167.GRCh38.variant_region.tsv.gz	1f63433bbc2412f01d7ca340cd151473	1048676
legacy	dbVar_nstd167	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd167/tsv/nstd167.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd167.GRCh38.variant_call.tsv.gz	437b4f33eb3b59700220464f1f316703	2707742
legacy	dbVar_nstd167	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd167/tsv/nstd167.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd167.meta.tsv.gz	5563495f41771f895fb9e9bc4846dcf8	946
legacy	dbVar_nstd137	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd137/vcf/nstd137.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd137.GRCh38.variant_region.vcf.gz	aeacd08c39267fcda7a73a67084a52bd	438464
legacy	dbVar_nstd137	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd137/vcf/nstd137.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd137.GRCh38.variant_region.vcf.gz.tbi	cb060961667b02ba95bb061229359d43	169563
legacy	dbVar_nstd137	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd137/gvf/nstd137.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd137.GRCh38.variant_region.gvf.gz	0b88d2570a29a6a5c76b7499481e1200	796019
legacy	dbVar_nstd137	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd137/tsv/nstd137.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd137.GRCh38.variant_region.tsv.gz	d4f0b94a2b1c18076413ee8d72225c09	991570
legacy	dbVar_nstd137	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd137/tsv/nstd137.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd137.GRCh38.variant_call.tsv.gz	0eea24752e94736cccb87a57b6d1c552	5406272
legacy	dbVar_nstd137	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd137/tsv/nstd137.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd137.meta.tsv.gz	57b91318f95625754d476e3b87a64fef	1285
benchmark	dbVar_nstd175	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd175/vcf/nstd175.GRCh38.variant_region.vcf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd175.GRCh38.variant_region.vcf.gz	535dba9b18b7d0aff106199a0ede503f	193856
benchmark	dbVar_nstd175	GRCh38	index	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd175/vcf/nstd175.GRCh38.variant_region.vcf.gz.tbi	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/nstd175.GRCh38.variant_region.vcf.gz.tbi	00a2174593d4fc236e005d77d279a3a1	117481
benchmark	dbVar_nstd175	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd175/gvf/nstd175.GRCh38.variant_region.gvf.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/nstd175.GRCh38.variant_region.gvf.gz	efc32e49a94142fe58e5d0c208c88c79	335272
benchmark	dbVar_nstd175	GRCh38	site	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd175/tsv/nstd175.GRCh38.variant_region.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd175.GRCh38.variant_region.tsv.gz	c7ab4bfb0a4a97d096855179486bbeba	354414
benchmark	dbVar_nstd175	GRCh38	attributes	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd175/tsv/nstd175.GRCh38.variant_call.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd175.GRCh38.variant_call.tsv.gz	80a23012f83339a696b980fb3cdbd0c6	1724526
benchmark	dbVar_nstd175	GRCh38	study_metadata	archive_snapshot_2026-10-05	GRCh38/raw/known_sv/dbvar/nstd175/tsv/nstd175.meta.tsv.gz	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/nstd175.meta.tsv.gz	0096f0fb004ea3c34b5456554d2cec84	1171
core	HGSVC3	GRCh38	assembly	HGSVC2024v1.0	GRCh38/raw/known_sv/hgsvc3/variants_GRCh38_sv_insdel_alt_HGSVC2024v1.0.vcf.gz	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/GRCh38/variants_GRCh38_sv_insdel_alt_HGSVC2024v1.0.vcf.gz	5dbd0b1ccdf277eae4a93b1e79d2510a	53014672
core	HGSVC3	GRCh38	index	HGSVC2024v1.0	GRCh38/raw/known_sv/hgsvc3/variants_GRCh38_sv_insdel_alt_HGSVC2024v1.0.vcf.gz.tbi	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/GRCh38/variants_GRCh38_sv_insdel_alt_HGSVC2024v1.0.vcf.gz.tbi	ce2489efd6e9bbfeb5fadda088391fdb	546178
core	HGSVC3	GRCh38	assembly	HGSVC2024v1.0	GRCh38/raw/known_sv/hgsvc3/variants_GRCh38_sv_inv_sym_HGSVC2024v1.0.vcf.gz	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/GRCh38/variants_GRCh38_sv_inv_sym_HGSVC2024v1.0.vcf.gz	95b1312dfd3905442a3a0880be8bb9fb	22606
core	HGSVC3	GRCh38	index	HGSVC2024v1.0	GRCh38/raw/known_sv/hgsvc3/variants_GRCh38_sv_inv_sym_HGSVC2024v1.0.vcf.gz.tbi	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/GRCh38/variants_GRCh38_sv_inv_sym_HGSVC2024v1.0.vcf.gz.tbi	943bb603ea7b38b02bd80f1972279172	8534
experimental	HPRC2	GRCh38	assembly	MCv2.1-preprint	GRCh38/raw/known_sv/hprc2/hprc-v2.1-mc-grch38.wave.vcf.gz	https://human-pangenomics.s3.amazonaws.com/pangenomes/freeze/release2/minigraph-cactus/v2.1/hprc-v2.1-mc-grch38/hprc-v2.1-mc-grch38.wave.vcf.gz	-	2291014302
experimental	HPRC2	GRCh38	index	MCv2.1-preprint	GRCh38/raw/known_sv/hprc2/hprc-v2.1-mc-grch38.wave.vcf.gz.tbi	https://human-pangenomics.s3.amazonaws.com/pangenomes/freeze/release2/minigraph-cactus/v2.1/hprc-v2.1-mc-grch38/hprc-v2.1-mc-grch38.wave.vcf.gz.tbi	-	2212134
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/target/part-00000-ddfc1f8c-60a1-40fe-885a-2c1dd3f9a9c1-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/target/part-00000-ddfc1f8c-60a1-40fe-885a-2c1dd3f9a9c1-c000.zstd.parquet	-	7165956
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/target/part-00001-ddfc1f8c-60a1-40fe-885a-2c1dd3f9a9c1-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/target/part-00001-ddfc1f8c-60a1-40fe-885a-2c1dd3f9a9c1-c000.zstd.parquet	-	7196171
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/target/part-00002-ddfc1f8c-60a1-40fe-885a-2c1dd3f9a9c1-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/target/part-00002-ddfc1f8c-60a1-40fe-885a-2c1dd3f9a9c1-c000.zstd.parquet	-	7270990
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00000-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00000-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	56805103
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00001-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00001-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	63040976
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00002-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00002-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	56267917
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00003-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00003-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	62823845
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00004-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00004-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	56429764
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00005-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00005-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	62944211
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00006-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00006-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	62993707
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00007-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00007-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	56006350
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00008-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00008-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	63109060
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00009-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00009-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	56995477
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00010-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00010-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	62998841
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00011-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00011-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	56700280
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00012-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00012-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	63024391
opentargets	OpenTargets	gene-level	gene_evidence	26.09	gene_evidence/opentargets/26.09/association_overall_direct/part-00013-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/association_overall_direct/part-00013-a3ed3cdf-4640-405e-af76-16c0f0fba85a-c000.zstd.parquet	-	59008926
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/human_hub.html	https://www.ncbi.nlm.nih.gov/dbvar/content/human_hub/	-	0
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/README.txt	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/README.txt	-	31517
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/dbVar_FTP_Manifest.xml	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/dbVar_FTP_Manifest.xml	-	545023
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/common_accession_mapping.txt	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/release_notes/common_accession_mapping.txt	-	541130137
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/nstd102_accession_mapping.txt	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/release_notes/nstd102_accession_mapping.txt	-	2456669
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/clinvar.html	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/sandbox/dbvarhub/hg38/clinvar.html	-	12278
core	dbVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/dbvar/common.html	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/sandbox/dbvarhub/hg38/common.html	-	19574
core	dbVar	GRCh38	checksum	snapshot-2026-10-05	metadata/sources/dbvar/vcf.official-md5.txt	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/vcf/@md5Sum.md5	-	158306
core	dbVar	GRCh38	checksum	snapshot-2026-10-05	metadata/sources/dbvar/gvf.official-md5.txt	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/gvf/@md5Sum.md5	-	79205
core	dbVar	GRCh38	checksum	snapshot-2026-10-05	metadata/sources/dbvar/tsv.official-md5.txt	https://ftp.ncbi.nlm.nih.gov/pub/dbVar/data/Homo_sapiens/by_study/tsv/@md5Sum.md5	-	91967
core	1000G	GRCh38	population	freeze_V3	GRCh38/raw/known_sv/1000g/1KGP_3202.gatksv_svtools_novelins.freeze_V3.wAF.vcf.gz	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/1000G_2504_high_coverage/working/20210124.SV_Illumina_Integration/1KGP_3202.gatksv_svtools_novelins.freeze_V3.wAF.vcf.gz	44be92aae63a812c19c2d6c91b22b4b9	1810096553
core	1000G	GRCh38	index	freeze_V3	GRCh38/raw/known_sv/1000g/1KGP_3202.gatksv_svtools_novelins.freeze_V3.wAF.vcf.gz.tbi	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/1000G_2504_high_coverage/working/20210124.SV_Illumina_Integration/1KGP_3202.gatksv_svtools_novelins.freeze_V3.wAF.vcf.gz.tbi	741189bf43a0a6c1383d55eeb034a81b	1520319
core	1000G	GRCh38	population	freeze_V3	GRCh38/raw/known_sv/1000g/1KGP_3202.Illumina_ensemble_callset.freeze_V3.README.md	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/1000G_2504_high_coverage/working/20210124.SV_Illumina_Integration/1KGP_3202.Illumina_ensemble_callset.freeze_V3.README.md	-	0
core	1000G	GRCh38	population	freeze_V3	GRCh38/raw/known_sv/1000g/1KGP_3202.Illumina_ensemble_callset.freeze_V3.manifest.md5	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/1000G_2504_high_coverage/working/20210124.SV_Illumina_Integration/1KGP_3202.Illumina_ensemble_callset.freeze_V3.manifest.md5	-	0
core	ENCODE	GRCh38	regulatory	ENCSR800VNX_2023-03-27	GRCh38/raw/regulatory/encode/ENCFF420VPZ.bed.gz	https://encode-public.s3.amazonaws.com/2023/02/27/f8be19b8-5226-4e19-bbdf-636b05c6a45f/ENCFF420VPZ.bed.gz	ea1820bd71581ba01c94fc600fbf794d	32795453
core	GENCODE	GRCh38	metadata	v50	metadata/sources/gencode/MD5SUMS	https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_50/MD5SUMS	-	0
core	RefSeq	GRCh38	metadata	RS_2025_08	metadata/sources/refseq/md5checksums.txt	https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/md5checksums.txt	-	0
core	ClinVar	GRCh38	metadata	20260928	metadata/sources/clinvar/clinvar_20260928.vcf.gz.md5	https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20260928.vcf.gz.md5	-	0
core	ClinVar	GRCh38	metadata	snapshot-2026-10-05	metadata/sources/clinvar/variant_summary.txt.gz.md5	https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz.md5	-	0
core	HGSVC3	GRCh38	metadata	HGSVC2024v1.0	metadata/sources/hgsvc3/README_Variant_Calls_1.0.md	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/README_Variant_Calls_1.0.md	-	0
core	HGSVC3	GRCh38	metadata	HGSVC2024v1.0	metadata/sources/hgsvc3/MANIFEST_Variant_Calls_1.0	https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/MANIFEST_Variant_Calls_1.0	-	0
core	ENCODE	GRCh38	metadata	ENCSR800VNX	metadata/sources/encode/ENCSR800VNX.json	https://www.encodeproject.org/annotations/ENCSR800VNX/?format=json	-	0
RESOURCE_CATALOG
}
ROWS=(); PATHS=(); URLS=()
if [[ "$custom_only" == 0 ]]; then
  while IFS=$'\t' read -r group provider assembly role release path url md5 bytes; do
    if [[ "$groups" == *" $group "* ]]; then
      ROWS+=("$group"$'\t'"$provider"$'\t'"$assembly"$'\t'"$role"$'\t'"$release"$'\t'"$path"$'\t'"$url"$'\t'"$md5"$'\t'"$bytes")
    fi
  done < <(catalog)
fi
if [[ -n "$custom" ]]; then
  [[ -r "$custom" ]] || { echo "Cannot read custom TSV: $custom" >&2; exit 2; }
  while IFS=$'\t' read -r provider assembly role release path url md5 rest; do
    [[ -z "$provider" || "$provider" == \#* ]] && continue
    [[ -z "${rest:-}" && -n "${md5:-}" ]] ||
      { echo "Custom TSV needs exactly 7 columns" >&2; exit 2; }
    ROWS+=("custom"$'\t'"$provider"$'\t'"$assembly"$'\t'"$role"$'\t'"$release"$'\t'"$path"$'\t'"$url"$'\t'"$md5"$'\t'"0")
  done < "$custom"
fi
((${#ROWS[@]})) || { echo "No resources selected" >&2; exit 2; }
total=0
for row in "${ROWS[@]}"; do
  IFS=$'\t' read -r group provider assembly role release path url md5 bytes <<< "$row"
  [[ -n "$provider" && -n "$assembly" && -n "$role" && -n "$release" &&
     "$url" == https://* && "$url" != *" "* &&
     "$path" != /* && "$path" != ".." && "$path" != ../* &&
     "$path" != */../* && "$path" != */.. && -n "$path" &&
     "$path" != *"\\"* && "$bytes" =~ ^[0-9]+$ &&
     ( "$md5" == "-" || "$md5" =~ ^[a-f0-9]{32}$ ) ]] ||
    { echo "Invalid catalogue row: $provider / $path" >&2; exit 2; }
  [[ "$path" == metadata/* || "$path" == "$assembly"/* ||
     ( "$assembly" == gene-level && "$path" == gene_evidence/* ) ]] ||
    { echo "Assembly/path mismatch: $assembly / $path" >&2; exit 2; }
  for old in "${PATHS[@]+"${PATHS[@]}"}"; do
    [[ "$old" != "$path" ]] || { echo "Duplicate output: $path" >&2; exit 2; }
  done
  for old in "${URLS[@]+"${URLS[@]}"}"; do
    [[ "$old" != "$url" ]] || { echo "Duplicate URL: $url" >&2; exit 2; }
  done
  PATHS+=("$path"); URLS+=("$url")
  total=$((total + bytes))
done
echo "Selected ${#ROWS[@]} files; known size $total bytes (unknown metadata sizes excluded)."
echo "Destination: $RESOURCE_ROOT"
if [[ "$plan" == 1 ]]; then
  for row in "${ROWS[@]}"; do
    IFS=$'\t' read -r group provider assembly role release path url md5 bytes <<< "$row"
    printf '# %s | %s | %s | %s\n' "$group" "$provider" "$assembly" "$release"
    printf 'nohup wget -c --server-response --timeout=60 --tries=5 %q -O %q > %q 2>&1 &\n' \
      "$url" "$RESOURCE_ROOT/$path.part" "$RESOURCE_ROOT/logs/$path.download.log"
  done
  exit 0
fi
for tool in nohup wget sha256sum md5sum gzip awk mkdir stat date mv cat cp flock; do
  command -v "$tool" >/dev/null || { echo "Missing Linux tool: $tool" >&2; exit 2; }
done
mkdir -p "$RESOURCE_ROOT/metadata" "$RESOURCE_ROOT/logs"
exec 9>"$RESOURCE_ROOT/metadata/download.lock"
flock -n 9 || { echo "Another download run holds this directory lock" >&2; exit 2; }
run_id="$(date -u +%Y%m%dT%H%M%SZ)-$$"
state="$RESOURCE_ROOT/metadata/runs/$run_id"
mkdir -p "$state"
printf 'group\tprovider\tassembly\trole\trelease\tlocal_path\tsource_url\texpected_md5\tknown_bytes\n' > "$state/catalog.tsv"
printf '%s\n' "${ROWS[@]}" >> "$state/catalog.tsv"
cp "$state/catalog.tsv" "$RESOURCE_ROOT/metadata/catalog.tsv"
printf 'file_number\tworker_pid\n' > "$state/jobs.tsv"

check_file() {
  local file="$1" checksum="$2" expected_bytes="$3" accepted_sha="$4"
  [[ -s "$file" ]] || { echo "Empty or missing file: $file" >&2; return 1; }
  [[ "$expected_bytes" == 0 || "$(stat -c %s "$file")" == "$expected_bytes" ]] ||
    { echo "Size differs from catalogue: expected $expected_bytes bytes" >&2; return 1; }
  if [[ "$checksum" != "-" ]]; then
    [[ "$(md5sum "$file" | awk '{print $1}')" == "$checksum" ]] ||
      { echo "MD5 differs from catalogue: expected $checksum" >&2; return 1; }
  fi
  [[ "$file" != *.gz && "$file" != *.gz.part ]] || gzip -t "$file" || return 1
  if [[ -f "$accepted_sha" ]]; then
    [[ "$(sha256sum "$file" | awk '{print $1}')" == "$(cat "$accepted_sha")" ]] ||
      { echo "SHA-256 differs from first accepted download" >&2; return 1; }
  fi
}
download_one() {
  local n="$1" row="$2" started finished status result_file size sha pid rc
  local group provider assembly role release path url md5 bytes dest log accepted_sha
  IFS=$'\t' read -r group provider assembly role release path url md5 bytes <<< "$row"
  dest="$RESOURCE_ROOT/$path"; log="$RESOURCE_ROOT/logs/$path.download.log"
  accepted_sha="$RESOURCE_ROOT/metadata/accepted_sha256/$path.sha256"
  mkdir -p "${dest%/*}" "${log%/*}"
  started="$(date -u +%FT%TZ)"
  status=FAILED; result_file="$dest.part"
  if [[ -e "$dest" ]]; then
    result_file="$dest"
    if check_file "$dest" "$md5" "$bytes" "$accepted_sha" >> "$log" 2>&1; then status=VERIFIED_EXISTING
    else
      status=FAILED_EXISTING_FILE
      echo "Existing file failed verification; retained unchanged: $dest" >> "$log"
    fi
  elif [[ "$verify" == 1 ]]; then status=MISSING
  else
    nohup wget -c --server-response --timeout=60 --tries=5 "$url" \
      -O "$dest.part" > "$log" 2>&1 &
    pid=$!
    printf '%s\n' "$pid" > "$state/$n.wget.pid"
    trap 'kill "$pid" 2>/dev/null || true; exit 130' INT TERM
    rc=0
    wait "$pid" || rc=$?
    if [[ "$rc" == 0 ]]; then
      if check_file "$dest.part" "$md5" "$bytes" "$accepted_sha" >> "$log" 2>&1; then
        mv "$dest.part" "$dest"; result_file="$dest"; status=VERIFIED
      else status=FAILED_CHECKSUM_OR_FORMAT
      fi
    else status="FAILED_WGET_$rc"
    fi
    trap - INT TERM
  fi
  size=0; sha=-
  if [[ -f "$result_file" ]]; then
    size="$(stat -c %s "$result_file")"
    sha="$(sha256sum "$result_file" | awk '{print $1}')"
  fi
  if [[ "$status" == VERIFIED* && ! -f "$accepted_sha" ]]; then
    mkdir -p "${accepted_sha%/*}"
    printf '%s\n' "$sha" > "$accepted_sha"
  fi
  finished="$(date -u +%FT%TZ)"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$provider:$path" "$assembly" "$role" "$release" "$url" "$path" "$status" \
    "$started" "$finished" "$size" "$sha" "$md5" "review_required" "2026-10-05" "$log" \
    > "$state/$n.tsv"
  echo "$status: $provider / $path"
}
workers=()
on_interrupt() {
  trap - INT TERM
  for pid in "${workers[@]+"${workers[@]}"}"; do kill "$pid" 2>/dev/null || true; done
  for pidfile in "$state"/*.wget.pid; do
    [[ -f "$pidfile" ]] || continue
    kill "$(cat "$pidfile")" 2>/dev/null || true
  done
  echo "Interrupted. Partial files and per-run records retained at $state" >&2
  exit 130
}
trap on_interrupt INT TERM
flush_workers() {
  local pid
  for pid in "${workers[@]+"${workers[@]}"}"; do wait "$pid" || true; done
  workers=()
}
i=0
for row in "${ROWS[@]}"; do
  download_one "$i" "$row" &
  workers+=("$!")
  printf '%s\t%s\n' "$i" "$!" >> "$state/jobs.tsv"
  i=$((i + 1))
  if ((${#workers[@]} >= MAX_JOBS)); then flush_workers; fi
done
flush_workers
trap - INT TERM
manifest="$state/download-manifest.tsv"
printf 'resource_id\tassembly\tcategory\trelease\tsource_url\tlocal_path\tstatus\tdownload_started\tdownload_finished\tfile_size\tsha256\texpected_md5\tlicense_status\tcatalog_checked\tlog\n' > "$manifest"
failed=0
for ((i=0; i<${#ROWS[@]}; i++)); do
  if [[ -s "$state/$i.tsv" ]]; then
    cat "$state/$i.tsv" >> "$manifest"
    status="$(awk -F '\t' '{print $7}' "$state/$i.tsv")"
    [[ "$status" == VERIFIED* ]] || failed=$((failed + 1))
  else
    failed=$((failed + 1))
    IFS=$'\t' read -r group provider assembly role release path url md5 bytes <<< "${ROWS[$i]}"
    printf '%s\t%s\t%s\t%s\t%s\t%s\tWORKER_FAILED\t-\t-\t0\t-\t%s\treview_required\t2026-10-05\t-\n' \
      "$provider:$path" "$assembly" "$role" "$release" "$url" "$path" "$md5" >> "$manifest"
  fi
done
cp "$manifest" "$RESOURCE_ROOT/download-manifest.tsv"
awk -F '\t' 'NR>1 && $7 ~ /^VERIFIED/ { print $11 "  " $6 }' "$manifest" \
  > "$RESOURCE_ROOT/metadata/raw.sha256"
printf 'resource_id\tstatus\tofficial_entry\nDGV\tPENDING_VERIFIED_RELEASE\thttps://dgv.tcag.ca/dgv/app/downloads\n4DN_TAD\tPENDING_TISSUE_AND_FILE_ACCESSION\thttps://data.4dnucleome.org/\nDECIPHER\tPENDING_LICENSE_REVIEW\thttps://www.deciphergenomics.org/\nOMIM\tPENDING_LICENSE_REVIEW\thttps://www.omim.org/\n' \
  > "$RESOURCE_ROOT/metadata/pending-resources.tsv"
echo "Finished: $((${#ROWS[@]} - failed)) verified, $failed failed/missing."
echo "Manifest: $RESOURCE_ROOT/download-manifest.tsv"
echo "From the resource root: sha256sum -c metadata/raw.sha256"
[[ "$failed" == 0 ]]
