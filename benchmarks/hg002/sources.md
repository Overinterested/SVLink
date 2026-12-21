# HG002 benchmark data sources

SVLink used ten existing structural variant callsets from one individual, HG002, to test VCF compatibility and annotation performance on GRCh38. Only the cuteSV 2.0.3 callset supplied the five nested inputs for the size benchmark. These experiments did not evaluate variant detection accuracy against a truth set.

## Data attribution and changes

**Wenjie Peng (2024).** [Comprehensive Structural Variant Benchmark Dataset: 1100 VCF files from long-read sequencing of 10 NCBI individuals](https://doi.org/10.5281/zenodo.13293672), version 1. Zenodo. DOI `10.5281/zenodo.13293672`. Licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).

We used the ten files labelled `ONT_HG002_minimap2_<caller>_HG002.vcf.gz` without realigning reads or calling variants. For the size benchmark, we selected rows from the cuteSV file, preserved the header, all columns and original row order, and compressed each subset with gzip. We also generated the sampling tables and checksums.

[Peng et al. (2025), *Genome Biology* 26, 322](https://doi.org/10.1186/s13059-025-03730-3) describe the SDFA collection of 1,100 VCFs across 44 pipelines. Additional file 1, Note S1 lists the software versions and traces the pipeline rules to [Liu, Xie and Li (2024), *Genome Biology* 25, 188](https://doi.org/10.1186/s13059-024-03324-5). Liu et al. cite a [separate Zenodo deposit](https://doi.org/10.5281/zenodo.11351869) for their pipeline evaluation.

The filenames and recorded commands are consistent with the SDFA collection. Zenodo lists MD5 `9fa003148eab0b7e8770cd02b7b03945` for the complete `1100VCF.zip` archive. We could not independently establish which archive supplied the ten files or verify their bytes against individual archive members. [SHA256SUMS](SHA256SUMS) identifies the exact files used by SVLink.

## Sample, reads and alignment

HG002 (NA24385) is the son in the Genome in a Bottle (GIAB) Ashkenazim trio. Liu et al. cite the [UCSC Oxford Nanopore PromethION reads for HG002](https://ftp-trace.ncbi.nlm.nih.gov/giab/ftp/data/AshkenazimTrio/HG002_NA24385_son/UCSC_Ultralong_OxfordNanopore_Promethion/) in reference 68. [Shafin et al. (2020)](https://doi.org/10.1038/s41587-020-0503-6) describe the sequencing study. Liu et al. used the GIAB v0.6 insertion and deletion benchmark separately for accuracy assessment.

Liu et al. report the IGSR/HGSVC2 reference `20200513_hg38_NoALT/hg38.no_alt.fa.gz`. The ten filenames identify minimap2, and SDFA Note S1 lists version **2.17-r941** ([Li, 2018](https://doi.org/10.1093/bioinformatics/bty191)). Nine VCFs declare 194 contigs with primary chromosome lengths consistent with GRCh38. Picky omits the contig declarations. The VCFs alone cannot confirm the exact read files, sequencing depth, reference checksum, aligner version or alignment parameters.

## Caller versions and citations

Counts include all data rows before server filtering. The VCF column reports the version recorded in the `##source` header or the `INFO/SVMETHOD` field. The Note S1 column gives the published SDFA version. The citations describe the methods or software releases.

| Caller | Input rows | Version in VCF | Note S1 | Method DOI or software release |
| --- | ---: | --- | --- | --- |
| NanoVar | 38,582 | **1.5.0** (header) | 1.3.2 | Tham et al. (2020), [10.1186/s13059-020-01968-7](https://doi.org/10.1186/s13059-020-01968-7) |
| DELLY | 48,228 | **0.8.5** (`SVMETHOD`) | 0.8.1 | Rausch et al. (2012), [10.1093/bioinformatics/bts378](https://doi.org/10.1093/bioinformatics/bts378) |
| pbsv | 50,560 | 2.3.0 (header) | 2.3.0 | Pacific Biosciences, [pbsv v2.3.0](https://github.com/PacificBiosciences/pbsv/releases/tag/v2.3.0). No dedicated DOI verified. |
| DeBreak | 57,116 | Unspecified | 1.0.2 | Chen et al. (2023), [10.1038/s41467-023-35996-1](https://doi.org/10.1038/s41467-023-35996-1) |
| Sniffles2 | 65,283 | 2.2 (header) | 2.2 | Smolka et al. (2024), [10.1038/s41587-023-02024-y](https://doi.org/10.1038/s41587-023-02024-y) |
| SVision | 76,487 | 1.3.8 (header) | 1.3.8 | Lin et al. (2022), [10.1038/s41592-022-01609-w](https://doi.org/10.1038/s41592-022-01609-w) |
| cuteSV (`cuteSV2`) | 89,520 | 2.0.3 (header) | 2.0.3 | Jiang et al. (2020), [10.1186/s13059-020-02107-y](https://doi.org/10.1186/s13059-020-02107-y). Note S1 cites Jiang et al. (2022), [10.1007/978-1-0716-2293-3_9](https://doi.org/10.1007/978-1-0716-2293-3_9). |
| NanoSV | 100,297 | 1.2.4 (`SVMETHOD`) | 1.2.4 | Cretu Stancu et al. (2017), [10.1038/s41467-017-01343-4](https://doi.org/10.1038/s41467-017-01343-4) |
| Picky | 102,379 | Unspecified | 0.2.a | Gong et al. (2018), [10.1038/s41592-018-0002-6](https://doi.org/10.1038/s41592-018-0002-6) |
| SVIM | 651,879 | 1.4.2 (header) | 1.4.2 | Heller and Vingron (2019), [10.1093/bioinformatics/btz041](https://doi.org/10.1093/bioinformatics/btz041) |

For NanoVar and DELLY, we use the versions recorded in the benchmark files. The NanoVar header reads `NanoVar-1.5.0`, and every DELLY row reports `EMBL.DELLYv0.8.5`. The reason for the discrepancies is unknown. DeBreak and Picky record only tool names, so their versions are supported solely by Note S1.

## Checking the five subsets

The [sampler](sample_hg002.py) starts with all 89,520 cuteSV rows and retains the 86,251 on chromosomes 1 through 22, X and Y. It assigns quotas first by chromosome and then by SV type across 119 nonempty strata. The sampler shuffles each stratum once using a single stream equivalent to `java.util.Random(20261207L)` across all strata. For each size, it takes the first rows of each shuffled list up to the assigned quota, without replacement, then restores source order. The [sampling instructions](README.md#sampling-procedure) specify how to reproduce it.

The five nested subsets contain 1,000, 3,000, 5,000, 10,000 and 20,000 VCF rows. Each breakend row counts separately. The file `source-row-index.tsv` lists every eligible row before shuffling. The regenerated gzip files and both TSVs matched all seven checksums in [expected.sha256](expected.sha256) with CPython 3.14.6 and zlib 1.2.12. The [server retention counts](README.md#output-and-verification) reflect filtering after sampling.
