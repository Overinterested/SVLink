# SVLink

**SVLink is a web server for reviewing the evidence that overlaps human structural variants.** Start with a compact overview of a callset, inspect a locus, and follow an individual match back to its source. SVLink supports GRCh37 and GRCh38 and can run locally with private annotation resources.

[Web server](https://pog.fudan.edu.cn/svlink/) · [Guide](https://pog.fudan.edu.cn/svlink/help) · [Saved report](https://pog.fudan.edu.cn/svlink/examples/cn405-2000/index.html) · [HG002 benchmarks](benchmarks/hg002/) · [Local installation](#run-the-website-locally)

The links above point to the SVLink deployment at Fudan University. During the transition to the new address, the web pages and downloads may not yet be available. The source, benchmark scripts and input checksums are in this repository.

![SVLink workflow: reference resources, indexed annotation and evidence review](frontend/public/help/svlink-graphical-abstract.png)

## Explore a callset

1. **Try the saved example.** The CN405 report contains 2,000 GRCh38 variants and a snapshot of 19 resources. It requires no upload or new computation. The small example page in the source distribution links to the hosted report.
2. **Submit your own data.** Choose the assembly matching your coordinates and select compatible resources on the [Annotation page](https://pog.fudan.edu.cn/svlink/submit/annotate). Use tab-delimited VCF, gzip/BGZF VCF or uncompressed BED. SVLink does not lift coordinates between assemblies.
3. **Review the result.** Check input retention and resource execution before interpreting counts. In Variant explorer, filter variants, open a matched identifier and inspect the locus and the available source attributes. Look at both overlap fractions: a query fully contained in a reference interval can cover only a small fraction of it.
4. **Export the right level of detail.** Select columns for a compact variant TSV or use match and source-record exports to recover individual relationships. Within a task, use `variantKey` to identify the query and `recordKey` to find the source record in its resource. Do not infer pairings from positions in separate delimited lists. Use a prepared HTML archive for offline review.

A reported overlap is coordinate evidence. It does not establish allele identity, pathogenicity, phase or the transfer of an SNP association to an SV.

### Input and data handling

- VCF coordinates are one-based. Use a single ALT allele per row. The site projects uploads onto the first eight fields; SVLink does not infer sample genotypes. BED coordinates are zero-based, half-open. See [input requirements](https://pog.fudan.edu.cn/svlink/help#help-input).
- The public benchmark considered the first 50,000 records in each file, then excluded invalid intervals and events longer than 1 Mb. See [current limits](https://pog.fudan.edu.cn/svlink/help#help-limits) or `GET /svlink/api/v1/system/config` on the target installation. Local limits are configurable.
- No account is required on the public site. Treat task links as private and download results before expiry. Use a local installation when data must remain on your own system.

## Reproduce the HG002 benchmarks

The [benchmark download page](https://pog.fudan.edu.cn/svlink/help#help-benchmarks) provides ten existing HG002 ONT/minimap2 caller VCFs, five nested subsets, stratum counts, eligible source-row indices and SHA-256 checksums. They are performance inputs, not a truth set. CN405 is a separate worked example.

| Reproduction question | File |
| --- | --- |
| Which sample, callers and versions were used? | [Provenance and references](benchmarks/hg002/sources.md) |
| Which files were submitted? | [SHA-256 manifest](benchmarks/hg002/SHA256SUMS) |
| How were the five nested subsets selected? | [Instructions](benchmarks/hg002/README.md), [original Java](benchmarks/hg002/StratifiedVcfSample.java), [standalone Python](benchmarks/hg002/sample_hg002.py) |
| Which resource snapshots were used? | [Baseline-27 and All-30](benchmarks/hg002/panels.tsv) |
| What was measured? | [Twenty runs](benchmarks/hg002/runs.tsv), [definitions and execution settings](benchmarks/hg002/runs.md) |

To recreate all subsets from the complete cuteSV 2.0.3 callset, run from a Git checkout with Python 3.11 or later. Use a new output directory.

```sh
cd benchmarks/hg002
mkdir -p source
curl -fL -o source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz \
  https://pog.fudan.edu.cn/svlink/downloads/hg002-v1/source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz
python3 sample_hg002.py source/ONT_HG002_minimap2_cuteSV2_HG002.vcf.gz samples
```

The sampler validates the source and outputs. The five subsets share records. Each was annotated once per panel; historical runtimes are not guarantees for another deployment.

## Run the website locally

Use the [1.0.4 source bundle](https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz) and its [SHA-256 checksum](https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz.sha256). Verify the checksum before extraction and then verify `manifest.sha256` inside the extracted directory. This bundle includes the three Java libraries needed by the website. A plain Git checkout does not include these binaries or annotation databases.

| Installation | Instructions | What runs |
| --- | --- | --- |
| Conda | [English](env/local_site.en.md) · [中文](env/local_site.zh-CN.md) | Create the toolchain, install the local package with pip, and run the site on loopback. |
| Docker Compose | [English](env/local_site.docker.en.md) · [中文](env/local_site.docker.zh-CN.md) | Build the backend and frontend from one bundle. Compose exposes a single website. |
| CLI and private resources | [English](env/README.en.md) · [中文](env/README.zh-CN.md) | Convert a resource, inspect its schema and manage the local registry. |

The website instructions use local builds. They do not require a prepublished SVLink package on Anaconda.org or images on Docker Hub. Start with the seven synthetic resources in the demo. For real analyses, follow the assembly, coordinate and attribute checks in sections 6–7 of the deployment guide. Confirm the active catalog after restart. Resource licenses may restrict redistribution or detail export.

## Build and test from source

The repository contains a Spring Boot API (`backend/`), a React client (`frontend/`), Java annotation routines (`tools/annotation/`), a Python report and export layer (`tools/result_export/`) and a local resource manager (`tools/local/`). See the [architecture diagram](frontend/public/help/svlink-architecture.png).

Use JDK 17, Maven, Python 3.11+, Node.js 22.13+ and npm. Install the [pinned Java dependencies](backend/libs/README.md) first. From the repository root on macOS or Linux, use fresh build directories:

```sh
python3 -m venv build/dbnsfp-python
. build/dbnsfp-python/bin/activate
python -m pip install -r tools/result_export/requirements.txt -e .
bash tools/annotation/build_svlink_annotation_runtime.sh build/annotation
bash tools/annotation/build_dbnsfp_context_runtime.sh build/dbnsfp
mvn -f backend/pom.xml -DskipTests package
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
python -m unittest discover -s tools/local/tests
```

The three-JAR website bundle supports this build. The full backend test suite also exercises the optional registry parser and requires the separately distributed, pinned `annotate-ecc.jar` described in [Java dependencies](backend/libs/README.md).

Use the local setup guide to initialize writable storage and start the API and client together. The website uses the `/svlink/` base path and `/svlink/api/v1/` API prefix. Local builds link to the public download host. A hosted build uses `VITE_SVLINK_HOSTED=true` and requires the download directory and full CN405 report to be served separately. Versioned file-format identifiers are retained for compatibility with existing indexes and results.

## Resource versions, attribution and license

[Resources & assemblies](https://pog.fudan.edu.cn/svlink/help#help-resources) lists available resources, releases, source links and terms. Always check the task's recorded resource versions. Database snapshots may differ between installations. The HG002 data are attributed separately to [W. Peng, Zenodo, 2024](https://doi.org/10.5281/zenodo.13293672) under CC BY 4.0; see [sources and derived files](benchmarks/hg002/sources.md).

Unless otherwise indicated, SVLink source code and documentation are licensed under [CC BY-SA 4.0](LICENSE). Third-party software, data and artwork retain their own terms. See [license information](https://pog.fudan.edu.cn/svlink/help#help-licenses) and [icon notices](tools/resource_manager/ICONS-LICENSE.txt). For reproducible bug reports, use [GitHub Issues](https://github.com/Overinterested/SVLink/issues) with a minimal synthetic example, the commit, assembly and resource versions. Omit private data and task links.
