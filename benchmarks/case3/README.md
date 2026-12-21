# Reproduce the GRCh38 overlap comparison

This directory contains the query conversion, SNP schema and an independent replay of the **component** comparison. Obtain the input studies from the GWAS Catalog under the provider's terms. No study data, private tasks or third-party program code are bundled here. Run from this directory with Python 3.11+, Tcl (`tclsh`) and bedtools (tested with 2.31.1). Do not use Python's `-O` flag. Choose fresh output directories.

## 1. Prepare inputs

- [GCST90933433](https://ftp.ebi.ac.uk/pub/databases/gwas/summary_statistics/GCST90933001-GCST90934000/GCST90933433/): type 2 diabetes mellitus with multiple complications, structural variant analysis ([Atanur et al.](https://doi.org/10.1016/j.cell.2026.09.035)). Save the original gzip archive as `GCST90933433.tsv.gz`.
- [GCST007517](https://ftp.ebi.ac.uk/pub/databases/gwas/summary_statistics/GCST007001-GCST008000/GCST007517/harmonised/29632382-GCST007517-EFO_0001360.h.tsv.gz): harmonized type 2 diabetes summary statistics ([Mahajan et al.](https://doi.org/10.1038/s41588-018-0084-1)). Keep the original compression, ordering and header. Both input SHA-256 digests are pinned in the scripts.

```sh
python3 convert_sv_to_bed.py GCST90933433.tsv.gz converted
```

The converter checks autosomal reference bounds and deduplicates 197,864 model rows by chromosome, start, end and SV type. It produces 181,761 queries, a source-line map and an audit report. For DEL and DUP, the declared 1-based inclusive interval becomes BED [start − 1, end); INS uses only [start − 1, start). The fifth field is the SVLink type extension. This is a query convention, not a claim about the original breakpoint caller.

For a local SVLink run, use [the local deployment guide](../../env/local_site.en.md), the [SNP conversion schema](GCST007517.schema.json) and only this custom resource. Map both endpoints to `hm_pos` (1-based inclusive), retain repeated positions, preserve the source line and raw P-value text, and apply no significance threshold. The 131,218 records occupy 131,215 positions. Configure the input cap to accommodate all queries, retain invalid-coordinate filtering and upload the typed BED as GRCh38. The largest interval is 981,801 bp. The original local run used a Conda environment on macOS ARM64 (Apple M2), one resource worker and a 2 GiB annotation JVM heap limit.

## 2. Replay AnnotSV AnyOverlap and compare pairs

Download [the two original AnnotSV 3.5.10 modules](https://github.com/lgmgeo/AnnotSV/tree/2e80f00620d64ed7f58b68ff4c6c92d833246b7e/share/tcl/AnnotSV) at the pinned commit. The script verifies each module before invoking it.

```sh
mkdir -p annotsv
for name in AnnotSV-general.tcl AnnotSV-userBED.tcl; do
  curl -fL -o "annotsv/$name" "https://raw.githubusercontent.com/lgmgeo/AnnotSV/2e80f00620d64ed7f58b68ff4c6c92d833246b7e/share/tcl/AnnotSV/$name"
done
python3 compare.py converted/GCST90933433.grch38.svlink.bed \
  29632382-GCST007517-EFO_0001360.h.tsv.gz annotsv comparison
```

The script independently computes overlaps by binary search on sorted point positions. It passes preformatted BED inputs to `userBEDannotation` with default and uncapped list handling. A source identifier is the physical line in the original harmonized file (header = 1). The expected totals are 36,096 pairs and 7,609 matched queries. Default lists omit 990 pair identifiers across 52 queries. Even without truncation, 45 queries have fewer distinct P-value strings than identifiers.

Optional checks, appended to the same command:

- `--exports PATH` compares the full coordinate reference with three unfiltered SVLink exports in PATH: `variants.tsv.gz`, `associations.tsv.gz` and `matched-source-records.jsonl.gz`. The script uses variant and record keys to recover the original source line. Check `svlink_exports_checked` in the output. Without these exports the script tests the component against coordinates only.
- `--catalog study-table.json` joins on rsID, chromosome and position using [the study-page API response](https://www.ebi.ac.uk/gwas/api/v2/studies/GCST007517/associations?page=0&size=100&includeChildTraits=false&includeBgTraits=false). The key digest is pinned to the 32 entries checked on 12 December 2026. A changed study page stops this check. Ten pairs involve nine SVs; this does not transfer the SNP association to an SV.

## 3. Check the viewer

The script writes controlled `default.tsv` and `uncapped.tsv` fixtures. Render each with [knotAnnotSV 1.1.5](https://github.com/mobidic/knotAnnotSV/tree/v1.1.5), [viewer.yml](viewer.yml) and `--genomeBuild hg38`. Search for source line `108289`: the duplication `GCST90933433_DUP_152916` appears only with the uncapped input. The default TSV already lacks the identifier. Gene and classification fields are placeholders. The comparison does not test the end-to-end AnnotSV CLI, speed or clinical ranking.
