# Reproduce the SVLink HG002 benchmark inputs

Run `sample_hg002.py` (version 1.0.0) to rebuild the five nested GRCh38 VCFs used for the SVLink input size benchmark. The script uses the Python standard library. It runs offline in a single process and needs no Java installation, SVLink service, database, precomputed index or reference samples.

## Data and evidence

- [Download the 10 original VCFs, five subsets and two TSVs](https://pog.fudan.edu.cn/svlink/help#help-benchmarks) · [Input checksums](SHA256SUMS) · [Sample and caller references](sources.md)
- [Benchmark panel versions](panels.tsv) · [20 measured runs](runs.tsv) · [Run notes and units](runs.md)
- [Original Java sampler](StratifiedVcfSample.java) · [Standalone Python reproduction](sample_hg002.py)

## Input and command

Use the complete **HG002 ONT/minimap2 cuteSV 2.0.3** callset, in its original record order. The file name uses the label `cuteSV2`. The caller version comes from the VCF 4.2 header. The source VCF is supplied separately. Neither a fresh variant call nor a subset exported from the web interface is equivalent to this input.

| Source property | Expected value |
| --- | --- |
| File | `ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz` |
| Compressed size | 9,158,671 bytes |
| SHA-256 of gzip file | `5c366d4da7cc6139d8d0f7c1e1971e94ff815f7a74c8bed514b79ef6bc5a1625` |
| SHA-256 of uncompressed VCF | `2d5a939da1da49b9b192bf807422e4771bdfeabd3b1ea36cab23dfcfc066ad29` |

Place the input in `source/` and run the following command from the directory containing this script. Use Python 3.11 or later with gzip support. Choose a new output directory under an existing parent.

```sh
mkdir -p source
curl -fL -o source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz \
  https://pog.fudan.edu.cn/svlink/downloads/hg002-v1/source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz
python3 sample_hg002.py source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz samples
```

The script checks the source content before sampling. Recompression is accepted if the entire decoded VCF is unchanged. A different input, an existing destination, or a mismatch in any VCF content or TSV stops the run with a nonzero exit code. The script verifies the output in a temporary directory before moving it into place.

### Run the original sampler instead

From the same directory, with JDK 17 and the ECC library in the [local website bundle](../../env/local_site.en.md), use a different, new directory. The Python version also writes a checksum file. Both implementations reproduced the five archived gzip files and the two TSVs byte for byte in our validation environment.

```sh
java -cp ../../backend/libs/ecc-alpha-5.1.jar StratifiedVcfSample.java source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz java-samples
```

## Output and verification

The output directory contains five `HG002_<N>_SV_test.vcf.gz` files, the two tables below and `SHA256SUMS`. The sample size counts VCF data rows. The final column gives an independent comparison with the historical web runs under both resource panels. Server filtering occurs after sampling.

| Input records | Invalid intervals removed by the server | Records retained for annotation |
| ---: | ---: | ---: |
| 1,000 | 1 | 999 |
| 3,000 | 2 | 2,998 |
| 5,000 | 2 | 4,998 |
| 10,000 | 3 | 9,997 |
| 20,000 | 8 | 19,992 |

- `sampling-counts.tsv` gives the eligible count and the five allocated counts for each of 119 nonempty chromosome and SV type combinations (Supplementary Table S2).
- `source-row-index.tsv` lists **all eligible source rows** in each stratum before shuffling. Row numbers are zero-based and count all data records, including excluded contigs. Header lines do not count.

The script checks each decoded VCF and both TSVs against embedded reference hashes. It also compares gzip bytes and reports any compression differences. The generated `SHA256SUMS` records the actual output hashes. To compare all seven files with the archived byte sequences, use the supplied `expected.sha256` from inside the output directory.

```sh
cd samples
shasum -a 256 -c ../expected.sha256
```

On systems with GNU coreutils, `sha256sum -c ../expected.sha256` performs the same check. Different compression libraries may change the gzip bytes while leaving the VCF text identical. CPython 3.11.6, 3.12.16 and 3.14.6 with zlib 1.2.12 on macOS arm64 reproduced all seven files byte for byte, as did the original Java sampler under OpenJDK 17.0.18.

## Sampling procedure

1. Read all 89,520 VCF records. Keep records whose `CHROM` is exactly `chr1` through `chr22`, `chrX` or `chrY`. The resulting sampling frame contains 86,251 records and excludes 3,269. Use the first nonempty `SVTYPE` value in the INFO field. Each VCF row is a separate unit, including each breakend row. Apply no length, interval, genotype, quality or FILTER checks at this stage.
2. For each target size, allocate quotas to chromosomes in numeric order followed by X and Y. Within each chromosome, allocate its quota to SV types in lexicographic order (BND, DEL, DUP, INS, INV when present). At each step, assign the integer part of the proportional quota, then award the remaining units to the largest integer remainders. Resolve ties in the order just specified.
3. Initialize a single stream equivalent to `java.util.Random(20261207L)`. Traverse strata in that same chromosome and type order. Starting from source order, shuffle each list of row indices once by descending Fisher–Yates. For each index `i` from the last through 1, swap with `nextInt(i + 1)`. Continue the stream across strata. Take the first quota rows of each shuffled list for each size. All five sets are nested for this input and these sizes. They share records and cannot serve as independent replicates.
4. Restore source order and preserve the complete header and all columns, including FORMAT and the sample column labeled `NULL`. Emit ordinary gzip with compression level 6, zero modification time and no stored filename. The web parser separately uses the eight site fields.

The source caller recorded `--genotype --max_cluster_bias_INS 100 --diff_ratio_merging_INS 0.3 --max_cluster_bias_DEL 100 --diff_ratio_merging_DEL 0.3 -t 20 -s 2 -l 30`. These flags describe upstream calling. The sampler uses no worker pool.

## Historical benchmark context

The ten original caller files formed a separate compatibility series. Only the cuteSV callset supplied records for the five size subsets. The CN405 example in the web interface uses a different input and sampling method.

The size series used the same five files under Baseline-27 and All-30 (labeled Expanded-30 in the archived results). The latter added GWAS Catalog, phyloP100way and phastCons100way. Both panels excluded dbNSFP. Each size and panel combination was run once. The batches were submitted sequentially on 8 and 9 December 2026, respectively. The logs record one active job at dispatch, three resource processing threads per annotation job and a `20g` annotation JVM heap limit. Peak RSS was measured separately. The web pipeline considered the first 50,000 rows, removed invalid intervals and excluded events longer than 1,000,000 bp. No size subset lost rows to the record or length limit.

This script reproduces the benchmark inputs. Timing measurements depend on the deployed engine, resource snapshots, hardware and cache state.
