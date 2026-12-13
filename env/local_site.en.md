# Complete SVEvi Website with Conda

## SVEvi 1.0.4 Local Deployment

The `svevi-local=1.0.4` CLI and resource-manager package is available on Anaconda.org. The complete website has a separate source bundle.

> Use the matching 1.0.4 artifacts for the Conda installation.

Use the matching `svevi-local-site-1.0.4.tar.gz` source/JAR bundle and its
`manifest.sha256`. Extract it and run commands from `svevi-local-site-1.0.4/`.
The three required JARs are included; annotation databases and private task data
are not. Verify the checksum of the archive before extracting, then verify
`manifest.sha256` from the extracted root.

The `svevi-local` Conda package installs the CLI and resource manager. It does
not install the complete React/Spring website on its own. For this website,
follow sections 2-5 below with the matching source bundle. Conda and Docker
use separate data homes. Windows users run this Bash tutorial inside WSL2
Linux with Linux Conda. A native Windows Conda installation is untested.

The historical notes below identify earlier failures and their fixes. They
are not acceptance evidence for version 1.0.4. Keep installation logs and check
the task/detail/export results on your own installation.

This tutorial starts the React interface and Spring/Java task service on one computer, installs synthetic reference resources, and teaches private-resource preparation. It uses a selected Conda prefix without shell activation. The CLI, report server, resource manager and CLI Docker image are separate entry points. This is a loopback development deployment. Each new build copies its frontend and installs its own dependencies; the report Python environment and some backend scripts still depend on the source checkout. Retain that checkout; do not describe the entire running site as an immutable snapshot.

Supported command style: Bash on macOS or Linux; Windows users need a separately prepared WSL2 Linux installation and Linux Conda. Cross-platform installation has not been established by this review. Start with tiny fixtures and sufficient free disk; 16 GiB RAM is a starting suggestion, not measured full-database capacity. Initial Conda, pip, Maven and npm operations require network access.

If you downloaded this Markdown alone, its relative links work only inside the matching source tree; the document is not an installation bundle. Open this guide as env/local_site.en.md in the extracted source, or open references directly from that source root: env/README.en.md (CLI), env/annotation_resources_manage/README.md (manager), docs/dbnsfp-ecc-server-guide.md (specialized conversion). The public release files are listed in section 1. Keep this reference tree with the guide when packaging it for offline use.

## 1. Obtain a Matching Source Release

After publication, download the matching 1.0.4 release and checksum from the Anaconda file package below. Until then, use the candidate artifacts supplied by the maintainer; remote URLs may not yet be available. The bundle includes the program, revised guides, all three dependency JARs and the internal manifest. Keep the archive, checksum and logs together.

```bash
set -euo pipefail
export SVEVI_ARCHIVE=svevi-local-site-1.0.4.tar.gz
export SVEVI_RELEASE_URL=https://anaconda.org/wenjiepeng/svevi-local-site/1.0.4/download
curl --fail --location --retry 3 --output "$SVEVI_ARCHIVE" "$SVEVI_RELEASE_URL/$SVEVI_ARCHIVE"
curl --fail --location --retry 3 --output "$SVEVI_ARCHIVE.sha256" "$SVEVI_RELEASE_URL/$SVEVI_ARCHIVE.sha256"
```

For candidate testing, obtain the matching archive and external SHA-256 file from the maintainer, place both in one directory and skip the download commands above. Use those commands only after both artifacts are public. From the directory containing both files, run:

```bash
set -euo pipefail
export SVEVI_ARCHIVE=svevi-local-site-1.0.4.tar.gz
if command -v shasum >/dev/null; then
  shasum -a 256 -c "$SVEVI_ARCHIVE.sha256"
else
  sha256sum -c "$SVEVI_ARCHIVE.sha256"
fi
tar -xzf "$SVEVI_ARCHIVE"
cd svevi-local-site-1.0.4
if command -v shasum >/dev/null; then shasum -a 256 -c manifest.sha256; else sha256sum -c manifest.sha256; fi
```

Extract the archive into a private directory. Open Terminal, type `cd `, drag the extracted directory into Terminal and press Enter. Start Bash with `bash`. All relative commands below run from this source root.

```bash
pwd
ls backend frontend tools env pyproject.toml
ls -lh backend/libs/SDFA5.0.jar backend/libs/ecc-alpha-5.1.jar backend/libs/ecc-alpha-5.1-web.jar
```

All three are needed: ordinary SVEvi Format builds the annotation runtime; the web SVEvi Format JAR is a separate Maven dependency. Compare the supplied manifest from its documented base directory using `shasum -a 256 -c manifest.sha256` on macOS or `sha256sum -c manifest.sha256` on Linux, replacing the filename with the actual provided manifest. Locally calculating checksums without an authoritative manifest records identity but does not authenticate the release.

The basic website needs only these three JARs. Optional website registry annotation also uses the separate pinned `backend/libs/annotate-ecc.jar`; ask the maintainer for the artifact matching the checksums/API in `backend/src/main/java/com/fudan/sdfa/service/LocalInputParser.java` before attempting that branch. This is not the newly built annotate-ecc-sveiv.jar. The basic launcher does not check that optional fourth JAR.

## 2. Select Data Home and Create the Conda Environment

Install Conda first through your institution's supported distribution or administrator. This guide assumes `conda --version` works. It supplies Python 3.11, OpenJDK 17, Maven 3.9, Node.js 22 (including npm) and pip through the project recipe; host Maven/Node are not prerequisites.

The defaults below expand to absolute paths under your login home. Change them now if you need another disk. Keep research data outside the source checkout; use a new prefix for a first-install test and keep the same data home on restart. A new environment does not imply empty Maven/npm caches.

```bash
# Run in Bash, from the extracted source root.
export SVEVI_SOURCE="$PWD"
export SVEVI_HOME="$HOME/SVEvi-data"
export SVEVI_CONDA_PREFIX="$HOME/SVEvi-conda-20261105"
umask 077
mkdir -p "$SVEVI_HOME/logs"
conda --version
export CONDARC="$SVEVI_SOURCE/env/conda/condarc.yml"
export CONDA_CHANNEL_PRIORITY=strict
export CONDA_SSL_VERIFY=true
conda config --show-sources > "$SVEVI_HOME/logs/conda-sources.txt"
conda config --show channels channel_alias channel_priority ssl_verify \
  > "$SVEVI_HOME/logs/conda-config.txt"
cat "$SVEVI_HOME/logs/conda-config.txt"
cat env/conda/environment.yml
```

The local `condarc.yml` selects strict priority and normal TLS verification without editing global Conda files. Conda can still merge configuration sources: `CONDARC` alone is not complete isolation. The environment YAML uses the literal official conda-forge URL and `nodefaults` to select solver channels. Inspect both the saved effective configuration and the create log's actual Channels list. Expected solver source: `https://conda.anaconda.org/conda-forge` only, with platform/noarch subdirectories. If creation attempts a mirror/defaults/other channel, stop and preserve the log for your administrator; do not count it as the documented recipe. Notices for defaults alone do not establish installed package provenance; inspect the explicit package URLs. Keep configuration diagnostics private and redact credentials/tokens before sharing.

Run the next block by itself. Failure exits this Bash session so later deployment commands cannot continue with a missing environment. Reopen Bash and restore the variables above after resolving the failure.

```bash
if test -e "$SVEVI_CONDA_PREFIX"; then
  printf '%s\n' "Prefix already exists: choose a new SVEVI_CONDA_PREFIX for first-install testing."
  exit 1
fi
if conda env create --prefix "$SVEVI_CONDA_PREFIX" \
    --file "$SVEVI_SOURCE/env/conda/environment.yml" --no-default-packages \
    > "$SVEVI_HOME/logs/conda-create.log" 2>&1; then
  cat "$SVEVI_HOME/logs/conda-create.log"
else
  create_status=$?
  cat "$SVEVI_HOME/logs/conda-create.log"
  printf 'Environment creation failed, exit=%s. Stop here.\n' "$create_status"
  exit "$create_status"
fi
test -d "$SVEVI_CONDA_PREFIX/conda-meta" || exit 1
conda list --prefix "$SVEVI_CONDA_PREFIX" --explicit \
  > "$SVEVI_HOME/logs/conda-explicit.txt"
conda env export --prefix "$SVEVI_CONDA_PREFIX" \
  > "$SVEVI_HOME/logs/conda-resolved.yml"
```

A TLS/SSL error is an installation failure, not an application failure. Check institutional proxy/network settings and certificate trust. If required, set `CONDA_SSL_VERIFY` to the absolute path of an administrator-approved CA bundle before retrying and record that change. Keep certificate verification enabled; do not use `--insecure` or `ssl_verify: false`. Preserve failed prefixes/logs and choose a new prefix for a fresh retry. The R1 exercise failed while fetching an inherited USTC mirror; it did not create an environment or start the website.

Prove every tool comes from the selected prefix. Conda OpenJDK can install under lib/jvm instead of exposing bin/java. Select that prefix's actual JDK and put its bin and the prefix bin first in PATH. R2 package creation succeeded but the original identity check resolved Java/Node to host paths; package presence alone is insufficient. Restore this block and the path variables in each new shell.

```bash
export SVEVI_PYTHON="$SVEVI_CONDA_PREFIX/bin/python"
export SVEVI_JAVA_HOME="$(conda run --prefix "$SVEVI_CONDA_PREFIX" \
  "$SVEVI_PYTHON" -c 'import pathlib,sys
p = pathlib.Path(sys.argv[1]).resolve()
candidates = [p / "lib/jvm", p / "lib/jvm/Contents/Home", p]
for home in candidates:
    java = home / "bin/java"
    if java.is_file() and java.resolve().is_relative_to(p):
        print(java.resolve().parent.parent)
        break
else:
    raise SystemExit("No JDK inside chosen prefix")' "$SVEVI_CONDA_PREFIX")"
test -n "$SVEVI_JAVA_HOME" || exit 1
export JAVA_BIN="$SVEVI_JAVA_HOME/bin/java"
export JAVAC_BIN="$SVEVI_JAVA_HOME/bin/javac"
export JAR_BIN="$SVEVI_JAVA_HOME/bin/jar"
export PYTHON_BIN="$SVEVI_PYTHON"
export JAVA_HOME="$SVEVI_JAVA_HOME"
export PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_PYTHON" - "$SVEVI_CONDA_PREFIX" <<'PY'
import pathlib, shutil, subprocess, sys
prefix = pathlib.Path(sys.argv[1]).resolve()
print("Python:", sys.executable, sys.version)
for name, option in [("java","-version"), ("javac","-version"),
                     ("jar","--version"), ("mvn","-version"),
                     ("node","--version"), ("npm","--version")]:
    path = pathlib.Path(shutil.which(name) or "/missing").resolve()
    assert path.is_relative_to(prefix), (name, "outside chosen prefix", path)
    print(name, path, flush=True)
    subprocess.run([str(path), option], check=True)
PY
```

Require Python 3.11, Java/javac/jar 17, Maven 3.9 and Node 22; record the npm version installed with Node. A missing command, wrong version or path outside the selected prefix stops this tutorial. Save this output with the resolved environment export for an acceptance exercise.

### Optional Conda CLI

Once you have verified the environment above, install the CLI in that prefix
if you also want to use it from the terminal. Install version 1.0.4 from the channel below.

```bash
conda install --prefix "$SVEVI_CONDA_PREFIX" \
  --override-channels -c https://conda.anaconda.org/wenjiepeng \
  -c https://conda.anaconda.org/conda-forge svevi-local=1.0.4
conda run --prefix "$SVEVI_CONDA_PREFIX" svevi-local --help
```

For a supplied `.conda` or `.tar.bz2` package, replace the channel install
command with `conda install --prefix "$SVEVI_CONDA_PREFIX" "/absolute/path/to/package.conda"`,
using the actual path and filename. Use the wheel with pip only for the
separate Python CLI installation.

## 3. Configure, Build and Generate References

Stop after any failing command. Configure creates `"$SVEVI_HOME/local.yml"`, `resources.yml`, `site.json` and private directories. Default backend/frontend ports are 8083/5176. Before startup, choose different free ports by adding `--backend-port 8085 --frontend-port 5178` to the configure command. Preserve those values and use the URLs printed by start/check.

The current build helper copies frontend sources into its new build generation, excludes existing node_modules/dist, and runs npm ci there. It leaves the source checkout's frontend dependencies alone. Cache-assisted npm/Maven/Conda downloads should be recorded as such; a new prefix does not prove empty-cache downloads. Older completed builds may still refer to the source frontend, so keep their paths until retired.

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh configure --home "$SVEVI_HOME"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh preflight --home "$SVEVI_HOME"
df -h "$SVEVI_HOME"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh build --home "$SVEVI_HOME"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh demo --home "$SVEVI_HOME"
cat "$SVEVI_HOME/private-demo/verification.json"
cat "$SVEVI_HOME/private-demo/deployment.json"
cat "$SVEVI_HOME/resources.yml"
```

Preflight checks presence, SQLite RTree and JDK; it is not a full version check or task-admission test. Its disk check covers the source filesystem: inspect the actual data filesystem too. Defaults pause task starts at 80% used and treat 90% as critical. Free space or select a suitable filesystem before real analysis. See section 9 for controlled QA handling.

Build installs a private Python venv at `"$SVEVI_HOME/python"`, report dependencies, Java annotation runtime, backend JAR and frontend build. It records npm ci and other build output under `"$SVEVI_HOME/logs"`, artifacts under `"$SVEVI_HOME/builds"` and updates the `runtime` link. The frontend copy is frontend-source, with its own node_modules and copied tutorial Markdown beside it. Maven packaging skips unit tests. The shared Python venv and some scripts remain source-dependent; keep this matching checkout.

Demo must report `status: PASSED` in `"$SVEVI_HOME/private-demo/verification.json"`. This tests generated SVEvi Format files, coordinates, SV filters, gene loci and separate lookup/conservation tools. It does not start HTTP services, submit a website task or verify exports. Demo writes the seven-resource catalog and actual absolute paths into `"$SVEVI_HOME/resources.yml"`. A failed or successful output generation is retained; do not rerun demo into the same directory. Diagnose logs and use a new home/output for a fresh generation.

Read `"$SVEVI_HOME/private-demo/deployment.json"` and `"$SVEVI_HOME/resources.yml"`: ordinary SVEvi Format mode needs `sdfa.annotation-resource-root`, `sdfa.annotation-catalog` and `svevi.gene-locus-root`. Registry/package and dbNSFP settings stay empty. Update existing keys rather than appending duplicate YAML sections. `local.yml` loads after `resources.yml`; remove/update any old conflicting resource overrides while stopped.

### Set the local web VCF record and length limits independently

After initialization and with the service stopped, edit `svevi.limits` in `$SVEVI_HOME/local.yml`. This file loads after `resources.yml`. Edit the existing YAML keys as shown below and preserve the other settings.

```yaml
svevi:
  limits:
    max-input-records: 100000
    max-sv-length-bp: 3000000000
```

The defaults are 50,000 data records and 1,000,000 bp. Each limit can be changed independently. An omitted setting uses its default; zero and negative values do not mean unlimited. This example covers the 89,520-record HG002 test input and sets a finite 3 Gb length ceiling. Upload validates the whole file. A task considers the first N data records, removes invalid coordinates, then applies the length limit, without filling vacancies from later rows. The invalid-coordinate check stays on and does not validate every endpoint against the assembly.

After starting or restarting, use the command below (substitute the configured port if changed) to confirm `maxInputRecords` and `maxSvLengthBp`. After a task finishes, use Input Summary or the task’s `input-filtering.json` to check `consideredRecords`, `skippedByRecordLimit`, `removedByInvalidInterval` and `removedByLength`.

```bash
curl -fsS http://127.0.0.1:8083/svevi/api/v1/system/config
```

## 4. Start and Establish HTTP Readiness

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh start --home "$SVEVI_HOME"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh check --home "$SVEVI_HOME"
printf 'Upload this absolute file: %s\n' "$SVEVI_HOME/private-demo/sources/input.vcf"
```

Default page: `http://127.0.0.1:5176/svevi/submit/annotate`. Backend-direct configuration is `http://127.0.0.1:8083/svevi/api/v1/system/config`; Swagger is backend-direct `http://127.0.0.1:8083/svevi/swagger-ui.html`. Use your configured ports. The frontend proxies API routes; its Swagger path is not a valid documentation check.

Start returns after readiness and leaves background services running. Check validates frontend HTML, direct API JSON, frontend-proxied API JSON and the catalog. Expect seven available synthetic entries. An HTTP 200, zero available resources or a displayed page is insufficient for task acceptance. Inspect `"$SVEVI_HOME/logs/backend.log"`, `frontend.log` and `application.log` when needed. H2 stores task metadata; SQLite stores annotation indexes. No additional database service is required.

## 5. Accept a Task, Details and Exports

In the browser file chooser open the directory printed in section 4, then choose `input.vcf`. A browser does not expand `$SVEVI_HOME`; use its printed absolute path. Select GRCh38 and all seven synthetic resources. Leave extra matching thresholds disabled for the first task. Save its Task ID privately.

The web form accepts `.vcf`, `.vcf.gz`, `.vcf.bgz` and uncompressed `.bed`. VCF sample columns are discarded; genotypes are not analyzed. A supported single-ALT breakend is queried at its parsed breakpoint endpoint(s), as separate point sub-events under one input SV. These are coordinate matches, not a reconstructed interval between chromosomes or evidence of a resolved rearrangement. Multi-ALT VCF records are rejected; caller-specific translocation encodings may require the matching caller profile.

Expected results below are derived from the fixtures, not evidence of a new successful run. Inputs are `POSITIVE_DEL` and `TYPE_MISMATCH_DUP` at chr1:120-180 and `NEGATIVE_DEL` at chr1:10000-10060. Expect three inputs, two annotated inputs and no associations for the negative input.

| Resource ID | Unfiltered relations per positive input | Inspect |
| --- | ---: | --- |
| private_interval | 1 | PRIVATE_INTERVAL at 100-200, inclusive overlap 61 bp |
| private_known_sv | 2 | Both reference DEL and DUP before type filtering |
| private_clinical | 1 | Synthetic CLNSIG, not a clinical conclusion |
| private_regulatory | 1 | tissue=synthetic_tissue; target=PRIVATE_G1 |
| private_point | 1 | Position 150; overlap 1 bp; 1E-400 preserved as text |
| private_conservation | 2 | Scores 0.2 and 0.8 as source attributes |
| private_gene | 4 | PRIVATE_G1 / PRIVATE_T1; complete model includes exon 250-300 |

Inspect each resource execution status. A task may finish `COMPLETED_WITH_ERRORS`; missing/failed resources are not valid zero-hit controls. Check Input Summary, reference details, original attributes and Genome locus. For intervals on the same contig, inclusive overlap is `max(0, min(end1,end2)-max(start1,start2)+1)`; different contigs have zero overlap. Plain intervals do not have transcript diagrams.

Submit the same VCF again with Require type match and minimum reciprocal overlap 0.5. Known-SV retained counts should be 1, 1, 0; clinical counts 1, 0, 0 in input order. Other resource evidence stays unchanged. BED inputs have UNKNOWN SV type, so use this VCF for the type test.

In Variant explorer choose reference attributes and download TSV.gz. Prepare and download HTML as ZIP, then extract the whole archive and open its `index.html` with neighboring files. Permission and export budgets can reject exports independently of annotation. Inspect both downloads with the prepared Python; replace these sample absolute filenames with the actual downloaded filenames:

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" - "$HOME/Downloads/your-table.tsv.gz" "$HOME/Downloads/your-report.zip" <<'PY'
import csv, gzip, pathlib, sys, zipfile
with gzip.open(sys.argv[1], "rt") as stream:
    rows = list(csv.reader(stream, delimiter="\t"))
assert len(rows) > 1, "Inspect selected export scope and expected rows"
print("TSV header:", rows[0], "data rows:", len(rows) - 1)
with zipfile.ZipFile(sys.argv[2]) as archive:
    assert archive.testzip() is None, "Corrupt ZIP"
    assert any(pathlib.PurePosixPath(name).name == "index.html" for name in archive.namelist())
    print("ZIP entries:", len(archive.namelist()))
PY
```

Confirm exported rows/attributes agree with selected filters, and the extracted report opens. Archive integrity alone does not establish correct annotation. Record actual task IDs, per-resource results, detail checks and downloaded filenames. Only after these checks call the local website accepted.

## 6. Prepare Real Private Sources

The primary route builds an ordinary SVEvi Format catalog plus complete gene locus models. The optional registry in section 8 replaces ordinary catalog selection; it does not append packages to it. Resource names describe evidence and do not install algorithms.

The table below describes source files used to build private reference resources, not query files uploaded for annotation. In particular, the `sv_event` converter's BND/TRA restriction does not describe the web input handling in section 5.

| Source | Preparation and meaning |
| --- | --- |
| BED intervals | No header, literal tabs, 0-based half-open; stored start = BED start + 1 |
| Regulatory/dosage interval TSV | Header and explicit mappings; overlap plus source attributes |
| Point/association TSV | Map start and end to the same position; preserve IDs, duplicates, missing values and tiny P values as text; no allele matching or new GWAS |
| Known/clinical SV VCF | sv_event model; exactly eight sites-only columns, one ALT, DEL/DUP/INV/CNV/INS; no BND/TRA/multi-ALT; retain clinical evidence |
| GTF | Complete gene/transcript/exon/CDS hierarchy, child IDs, strand and containment; gene BED gives intervals only; GFF needs a validated normalizer |
| Coordinate score TSV | Point/interval overlap; no weighted conservation summary or SV pathogenicity score |
| Compatible SVEvi Format | Actual schema and release-matched JAR, audited catalog; not arbitrary renamed input |
| BigWig conservation | Separate conversion/batch tools; generic website tasks do not run weighted phyloP/phastCons aggregation |
| Coordinate-free lookup | Storage/collection only; website annotation needs a separately implemented key-join adapter |
| dbNSFP | Specialized context pipeline with separate GRCh37/GRCh38 generations; section 8 |

Determine assembly from upstream release/reference documentation; selecting another assembly is not liftover. Use one authoritative full reference FASTA `.fai` dictionary for all real sources selected together. Aliasing `1` to `chr1` changes names only. The demo contains a chr1 subset and must not simply be combined with full-genome resources. Explicitly document contig lengths, aliases, coordinate conventions and unknown-contig policy.

Use UTF-8 and literal tabs. Native schemas use `fields` types `string/integer/decimal/boolean`. The optional manager's standard TSV adapter instead expects `contig/startPos/endPosition/ID` (points omit endPosition) and `fieldTypes` `string/int32/int64/float64`; it is a different interface. Do not upload BED/VCF/GTF as standard TSV.

For the native private importer, declare exact scientific values and identifiers as string, for example `"fields": {"pValue": "string"}`. TSV decimal fields accept only finite values whose decimal value survives the implemented conversion, `Decimal(str(float(value))) == Decimal(value)`: decimal 0.2 is accepted, decimal 1E-400 is rejected, and string 1E-400 is preserved. This is not a guarantee of exact binary floating-point representation or retention of formatting such as trailing zeros. Missing source tokens become `.` in SVEvi Format attributes; original tokens remain in original/source record data and are distinct from numeric zero.

Migration: these native-importer corrections do not repair previously built SVEvi Format files that may contain underflow-to-zero or literal-null attributes. Regenerate affected resources from retained source/schema with a new coordinate, output and catalog generation; check Java output, browser details and exports. Keep old task dependencies intact. This correction does not change the separate shared registry converter.

Keep raw originals, release/provider/acquisition date, source URL when available, SHA-256, permission and transformation records. Preserve zero separately from missing values, identifiers as text and scientific values such as `1e-400` without underflow. Structural validation does not prove upstream identity or genome assembly.

## 7. Build and Install Two Custom Resources

First finish the seven-resource task acceptance above and retain its task as A, including a working gene model and original gene reference. The following exercise copies the synthetic regulatory and complete gene examples, changes their identities, builds two independent generations and installs a validated combined catalog. It deliberately retains synthetic chr1 coordinates and permissions. For real data, edit both source and schema first: actual assembly/dictionary/aliases, fields/mapping, label, new coordinate and real permission. Do not copy synthetic export permission to someone else's data.

Keep one stable shared locus root: `"$SVEVI_HOME/private-demo/gene-locus-store"`, initially installed by demo. Pass it as --locus-store to subsequent builds. Historical task references contain source/index digests resolved under the current global root, so retaining a different old store directory is insufficient. Add validated immutable source/index generations to this same store; never switch the root to genes-v1, reset it or overwrite existing models. Run the build commands only with a builder supporting --locus-store; an unknown-option error requires the matching corrected source release, not removal of the flag.

```bash
mkdir -p "$SVEVI_HOME/my-sources"
cp "$SVEVI_HOME/private-demo/sources/regulatory.tsv" "$SVEVI_HOME/my-sources/enhancers.tsv"
cp "$SVEVI_HOME/private-demo/sources/regulatory.schema.json" "$SVEVI_HOME/my-sources/enhancers.schema.json"
cp "$SVEVI_HOME/private-demo/sources/gene.gtf" "$SVEVI_HOME/my-sources/genes.gtf"
cp "$SVEVI_HOME/private-demo/sources/gene.schema.json" "$SVEVI_HOME/my-sources/genes.schema.json"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" - "$SVEVI_HOME" <<'PY'
import json, pathlib, sys
home = pathlib.Path(sys.argv[1])
for name, resource_id, label in [
    ("enhancers", "my-enhancers", "My synthetic enhancers"),
    ("genes", "my-genes", "My synthetic genes")]:
    path = home / "my-sources" / (name + ".schema.json")
    schema = json.loads(path.read_text())
    schema.update(id=resource_id, coordinate="local:" + resource_id + ":v1", label=label)
    path.write_text(json.dumps(schema, indent=2) + "\n")
PY
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" env/local_site_private_resources.py build \
  --source "$SVEVI_HOME/my-sources/enhancers.tsv" \
  --schema "$SVEVI_HOME/my-sources/enhancers.schema.json" \
  --category regulatory --output "$SVEVI_HOME/enhancers-v1" \
  --runtime "$SVEVI_HOME/runtime/annotation" \
  --locus-store "$SVEVI_HOME/private-demo/gene-locus-store"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" env/local_site_private_resources.py build \
  --source "$SVEVI_HOME/my-sources/genes.gtf" \
  --schema "$SVEVI_HOME/my-sources/genes.schema.json" \
  --category gene --output "$SVEVI_HOME/genes-v1" \
  --runtime "$SVEVI_HOME/runtime/annotation" \
  --locus-store "$SVEVI_HOME/private-demo/gene-locus-store"
```

Other supplied source/schema pairs under `"$SVEVI_HOME/private-demo/sources"` are `interval.bed/interval.schema.json`, `known_sv.vcf/known_sv.schema.json`, `clinical.vcf/clinical.schema.json`, `point.tsv/point.schema.json` and `conservation.tsv/conservation.schema.json`. Use categories `interval`, `known_sv`, `clinical`, `point`, `conservation` respectively; `dosage` and `other` describe ordinary intervals. Clinical SVs are stored as known_sv for filters. Points/scores display as Other with evidenceFamily retained. Category known_sv requires sv_event; a label cannot infer SVTYPE.

Each generation contains resource SVEvi Format/schema/provenance, audit logs, commands.json, catalog.json and deployment.json. Gene builds append validated models to the selected stable shared locus store. A single build's catalog selects that resource only. The composition below installs exactly two resources, replacing the seven demo choices. It keeps all original generations intact, resolves each SVEvi Format under one common resource root, checks IDs/assembly/dictionaries/checksums and opens both historical and custom gene references under the stable store. This is an explicit advanced composition example, not a general catalog merge utility.

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" - "$SVEVI_HOME" <<'PY'
import hashlib, json, pathlib, sys
from tools.result_export.gene_locus_store import LocusReader
home = pathlib.Path(sys.argv[1]).resolve()
target = home / "catalogs" / "custom-v1.json"
if target.exists():
    raise SystemExit("Use a new catalog generation; existing catalog retained")
entries, ids, dictionary = [], set(), None
for generation in ("enhancers-v1", "genes-v1"):
    folder = home / generation
    deployment = json.loads((folder / "deployment.json").read_text())
    root = pathlib.Path(deployment["resourceRoot"]).resolve()
    catalog = json.loads(pathlib.Path(deployment["catalog"]).read_text())
    assert len(catalog) == 1
    for original in catalog:
        entry = dict(original)
        assert entry["id"] not in ids
        ids.add(entry["id"])
        ecc = (root / entry["path"]).resolve(strict=True)
        assert ecc.is_relative_to(root) and ecc.is_relative_to(home)
        schema = json.loads((ecc.parent / "schema.json").read_text())
        identity = (schema["assembly"], schema["contigs"], schema.get("aliases", {}))
        if dictionary is None:
            dictionary = identity
        assert identity == dictionary, "Assembly/dictionary/alias mismatch"
        assert entry["assembly"] == schema["assembly"] and entry["available"] is True
        provenance = json.loads((ecc.parent / "provenance.json").read_text())
        digest = hashlib.sha256()
        with ecc.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        assert digest.hexdigest() == provenance["eccSha256"], "ECC changed"
        if entry["category"] == "gene":
            assert entry["geneModelSchema"] == "svevi-gene-rna/v2"
            reference = json.loads((ecc.parent / "locus-reference.json").read_text())
            with LocusReader(deployment["geneLocusRoot"], reference) as reader:
                assert reader.get("PRIVATE_G1", chrom="chr1"), "Synthetic gene model missing"
        entry["path"] = str(ecc.relative_to(home))
        entries.append(entry)
assert ids == {"my-enhancers", "my-genes"}
# Historical task A and custom task B must share one stable root.
shared_store = home / "private-demo/gene-locus-store"
for folder, resource_id in [(home / "private-demo", "private_gene"),
                            (home / "genes-v1", "my-genes")]:
    deployment = json.loads((folder / "deployment.json").read_text())
    assert pathlib.Path(deployment["geneLocusRoot"]).resolve() == shared_store.resolve()
    reference = json.loads((folder / "resources" / resource_id / "locus-reference.json").read_text())
    with LocusReader(shared_store, reference) as reader:
        assert reader.get("PRIVATE_G1", chrom="chr1"), "Historical/custom model unavailable"
    print("Reachable gene source/index:", reference["sourceSha256"], reference["indexSha256"])
target.parent.mkdir(parents=True, exist_ok=True)
with target.open("x") as stream:
    json.dump(entries, stream, indent=2)
    stream.write("\n")
print("sdfa.annotation-resource-root =", home)
print("sdfa.annotation-catalog =", target)
print("svevi.gene-locus-root =", home / "private-demo" / "gene-locus-store")
print("Validated catalog paths/checksums/schema identity and synthetic gene model")
PY
```

Stop services before installing the new resource configuration. The backup command below is for the first custom installation; choose a new backup name on subsequent changes.

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh stop --home "$SVEVI_HOME"
```

```bash
cp "$SVEVI_HOME/resources.yml" "$SVEVI_HOME/resources.before-custom-v1.yml"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" - "$SVEVI_HOME" <<'PY'
import json, pathlib, sys
home = pathlib.Path(sys.argv[1]).resolve()
# JSON documents are valid YAML; write one complete resource configuration.
value = {"svevi": {"gene-locus-root": str(home / "private-demo/gene-locus-store")},
         "sdfa": {"annotation-resource-root": str(home),
                  "annotation-catalog": str(home / "catalogs/custom-v1.json"),
                  "local-repository": "", "public-resource-packages": "",
                  "dbnsfp-context-ecc": "", "dbnsfp-context-ecc-grch37": ""}}
(home / "resources.yml").write_text(json.dumps(value, indent=2) + "\n")
PY
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh start --home "$SVEVI_HOME"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh check --home "$SVEVI_HOME"
```

The printed root is your actual absolute data home; the catalog is `"$SVEVI_HOME/catalogs/custom-v1.json"`; the locus root is `"$SVEVI_HOME/private-demo/gene-locus-store"`. Check `local.yml` has no conflicting keys. Expect selectable `my-enhancers` and `my-genes`. Upload the original printed `input.vcf`, select both, and run without added thresholds. Each positive input must have one enhancer relation (61 bp, synthetic_tissue/PRIVATE_G1) and four gene relations; the negative input has zero for both. Open PRIVATE_G1/PRIVATE_T1 and verify the second exon at 250-300. Repeat export checks. These expectations apply only to the copied synthetic data; independently calculate controls after substituting real sources.

For updates use a new coordinate such as `local:my-enhancers:v2`, new output directory and new combined catalog name; update the script paths and expected IDs as appropriate. Ordinary builds refuse an existing output but do not enforce coordinate uniqueness across directories. Maintain immutability yourself. Keep every referenced SVEvi Format, schema, locus store and runtime generation while old tasks need them. Do not edit/delete old models. Registry coordinates have separate digest-conflict protection; do not infer it for ordinary SVEvi Format.

Save the new custom task as B. While the custom catalog is active, reopen historical task A and verify PRIVATE_G1/PRIVATE_T1 and the second exon at 250-300. Generate A's HTML export again after the switch and inspect that newly generated ZIP; downloading an already prepared ZIP does not test current model reachability. Check B's model/details and newly generated HTML too. Stop/start while idle and repeat A/B gene details and new HTML generation. After restoring demo choices, repeat A/B checks under that restored configuration. Do not declare history/update persistence accepted until both tasks remain readable and exportable under the same stable root.

To restore the demo choices, stop, restore `resources.before-custom-v1.yml` to `resources.yml`, then start/check and verify the seven-resource list. Existing task dependencies still require their original generations.

## 8. Advanced Routes and Limits

### Optional Registry

See the separate [CLI tutorial](README.en.md) and [resource-manager reference](annotation_resources_manage/README.md). Registry packages use interval, sv_event and gene_feature models, explicit activation and digest linkage. The basic SVEvi Format builder did not import a registry package. Obtain the optional matching input-parser JAR before registry annotation; imports/query alone do not test that parser. Keep all commands inside the selected prefix:

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/svevi-local" --repo "$SVEVI_HOME/repository" \
  import "$SVEVI_HOME/my-sources/enhancers.tsv" --schema "$SVEVI_HOME/my-sources/enhancers.schema.json"
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/svevi-local" --repo "$SVEVI_HOME/repository" verify local:my-enhancers:v1
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/svevi-local" --repo "$SVEVI_HOME/repository" activate local:my-enhancers:v1
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  env PYTHON="$SVEVI_HOME/python/bin/python" SVEVI_LOCAL_REPOSITORY="$SVEVI_HOME/repository" \
  bash env/annotation_resources_manage/run.sh linkage --assembly GRCh38
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/svevi-local" --repo "$SVEVI_HOME/repository" query local:my-enhancers:v1 chr1 120 180
```

Copy the returned real recordKey into `detail`:

```bash
# Replace ACTUAL_RECORD_KEY with a key from the preceding query.
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/svevi-local" --repo "$SVEVI_HOME/repository" \
  detail local:my-enhancers:v1 ACTUAL_RECORD_KEY
```

For copied synthetic data the query returns the enhancer; chr1:10000-10060 returns zero. To install on the website, stop, edit existing `sdfa.local-repository` and `sdfa.public-resource-packages` in `"$SVEVI_HOME/resources.yml"` to the returned absolute repository and exact comma-separated digests, then use section 4's start/check. Returned springArguments are JSON data, not a shell command. Verify this single registry choice and run positive/negative tasks and exports again. Registry mode replaces ordinary SVEvi Format choices; the allowlist name does not publish private data. Gene registry packages have their own loci, distinct from the ordinary locus store; package gene-flank controls are unsupported.

A changed active package requires regenerated linkage and restart. Tasks remain pinned to exact package digests. local-only/recipe-only registry permissions permit local annotation but currently reject table and portable exports, including summary tables. Ordinary SVEvi Format uses another policy path. An available export button does not grant permission; use the actual source policy.

### Existing Gene SVEvi Format

Use a maintainer-audited catalog and SVEvi Format files with correct assembly, schema, counts and indexed seeks. Preserve `geneModelSchema`; install new index versions in the existing stable shared store and generate a new catalog while stopped:

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  "$SVEVI_HOME/python/bin/python" tools/annotation/install_gene_locus_indexes.py \
  --catalog "$SVEVI_HOME/resources/catalog.json" --resource-root "$SVEVI_HOME/resources" \
  --store "$SVEVI_HOME/private-demo/gene-locus-store" --output-catalog "$SVEVI_HOME/resources/catalog-with-loci-v1.json" \
  --runtime "$SVEVI_HOME/runtime/annotation" --java "$JAVA_BIN"
```

These inputs must be actual previously obtained compatible files, not demo-generated paths. Expect INSTALLED and CATALOG_NOT_ACTIVATED; update the catalog key while retaining the same stable shared locus root, then restart/check and repeat historical/new task gene detail and newly generated HTML checks. Gene BED cannot produce a complete transcript model. Migrating an existing separate store requires installing/verifying all still-referenced source/index generations under the stable root before switching configuration; a common parent of separate stores does not have the required source/index layout.

### dbNSFP and Specialized Analyses

Leave dbNSFP disabled for basic acceptance. The specialized context pipeline needs a separate dbnsfp-grouped-v4 SVEvi Format and ECC-bound coordinate index for each installed assembly (GRCh37 or GRCh38), plus a matching Java runtime. Context metadata and index bytes live in the context ECC Options; no separate context manifest or index TSV is generated. It requires permitted release-matched genomic source, additional bgzip/tabix tools, sort/temp space and explicit release/memory/thread limits. See the [assembly installation guide](../docs/dbnsfp-reenable-20261107.md), the [dbNSFP conversion guide](../docs/dbnsfp-ecc-server-guide.md) and runtime/install contracts in `tools/annotation/build_dbnsfp_context_runtime.sh`. Treat those guides' server paths as examples, not your local paths.

This Conda exercise has not tested dbNSFP installation, browser background or exports. Additional tools are not included in the basic recipe; prepare and verify them inside a separate documented Conda extension before running specialized commands. Run any script through `conda run --prefix "$SVEVI_CONDA_PREFIX"` and use the selected explicit Python/JDK tools. The BGZF-only manifest from prepare_dbnsfp_resource.sh remains a source-preparation record; runtime context metadata and index bytes are stored in the context ECC Options. Do not register renamed dbNSFP input as a generic interval. Source-record, unique-position and score-element counts differ; CADD_raw background distributions are not observed sample SNVs or SV pathogenicity scores. Preserve source SVEvi Format and data identity.

## 9. Restart, Backup and Troubleshoot

Closing the browser does not stop services. Wait for important tasks/exports, then:

```bash
conda run --no-capture-output --prefix "$SVEVI_CONDA_PREFIX" \
  env PATH="$SVEVI_CONDA_PREFIX/bin:$SVEVI_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh stop --home "$SVEVI_HOME"
```

Expect `Managed services stopped`; data is retained. Tomorrow restore the absolute source/home/prefix variables and tool-selection block, `cd "$SVEVI_SOURCE"`, then start/check. Do not recreate the environment, rebuild or rerun demo for an ordinary restart. After source changes stop/build/restart with matching frontend/backend/runtime; retain historical generations. The configured limits use 2 GiB web/annotation heaps, one active task and one resource thread; native memory is extra.

Back up source revision, source/JAR checksums, environment export, npm/Maven cache provenance, build logs, configuration, original sources/schemas, all referenced SVEvi Format/locus/runtime generations or pinned registry packages and full task folders. Stop before copying H2/SQLite state. A task folder alone omits shared references. Retention/expiry still apply locally; export important results before expiry.

| Symptom | Action |
| --- | --- |
| Conda create fails | Preserve log/status; inspect actual channels, network/proxy/CA; fix then create a new prefix |
| Wrong tool/version | Repeat selected-prefix provenance check; do not replace with host tools |
| Missing JAR/systemPath | Obtain all three matching JARs; web SVEvi Format is distinct |
| Port occupied | Use new paired ports before startup; do not stop unrelated services |
| UI works but API fails | Check direct/proxied JSON and backend/frontend logs; HTML fallback is not API success |
| Empty/missing resource | Check absolute catalog/root, available entries, conflicting local.yml keys; registry needs linkage |
| Zero hits | Compare positive control, assembly/dictionary/coordinates, coverage and filters; inspect resource execution |
| Missing gene diagram | Verify complete hierarchy and correct locus backend/store |
| Export failure | Inspect real permission, budgets and errors; check downloaded gzip/ZIP |
| Output exists | New coordinate/directory/catalog; preserve failed and historical generations |
| Queue paused/upload rejected | Check actual uploads/results filesystem usage and backend disk/watermark errors |

Disk authority for this launcher is `svevi.limits.disk-high-watermark` and `svevi.limits.disk-critical-watermark` in `"$SVEVI_HOME/local.yml"`; defaults are 0.80/0.90. The managed service removes inherited SVEVI/SDFA/Spring overrides, so edit these existing YAML keys while stopped and restart. Changing only sdfa.disk-* does not cover all admission checks. system/config exposes a subset of limits and cannot establish effective disk thresholds.

For an explicitly authorized isolated tiny-fixture QA on a nearly full disk, a reviewer may choose 0.95/0.98 in those exact keys, record the reason/free bytes, restart and verify actual task admission. This is a contextual test deviation, not a default installation step or recommendation for real data. Do not silently weaken watermarks; free space or select another volume first.

Useful diagnostics: `df -h "$SVEVI_HOME"`, `tail -n 80 "$SVEVI_HOME/logs/backend.log"`, `tail -n 80 "$SVEVI_HOME/logs/frontend.log"`. Keep Task IDs and private paths confidential.

## 10. Evidence Status

Preliminary R3 evidence: the AI student used the existing R2 prefix and actually ran Python 3.11.18, JDK/javac/jar 17.0.18, Maven 3.9.16, Node 22.23.4, npm 10.9.9 and pip 26.2.2 from that prefix. Configure/preflight/build/demo/start/check exited 0; build took 145 s and demo 12 s (including Conda overhead, not a performance promise). Seven resources and HTTP readiness were established at ports 8092/5183. The run reused developer caches and used an explicitly authorized isolated QA disk-watermark deviation. That preliminary report does not establish task/detail/export/restart or historical A/B acceptance; do not call the deployment finally accepted from those results alone.

The 2026-11-05 R1 AI student exercise failed at Conda environment creation, with inherited channels and an SSL EOF error. R2 created the environment from official package URLs but failed the tool-identity gate; no website/task/export success was established by those reports. Writer/backend reviews are independent AI reviews, not human usability studies or certification. A synthetic seven-resource check cannot establish real-database acquisition, full-genome scientific correctness, arbitrary SVEvi Format compatibility, dbNSFP, specialized conservation/lookup algorithms or cross-platform installation. Docker acceptance is assessed separately.

