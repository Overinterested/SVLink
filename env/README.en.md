# SVEvi local deployment tutorial

Package: `svevi-local 1.0.4` · Updated: 2026-12-08 · [Chinese tutorial](README.zh-CN.md)

## 1. Choose the right workflow

Use this tutorial to annotate a **sites-only SV call set** with resources installed on your own computer. You will install one runtime, import a synthetic BED resource, annotate two SVs, and open a report. The example contains no patient data and needs no annotation-resource download.

The local Python engine accepts eight-column VCF (`.vcf`, `.vcf.gz`, `.vcf.bgz`) or BED (`.bed`, `.bed.gz`). Supported VCF SV types are `DEL`, `DUP`, `INV`, `CNV`, and `INS`; multi-ALT, BND and TRA are excluded in this local version. BED inputs have type `UNKNOWN`. INS is represented at its POS as a point; interval fractions are not applicable. No genotype, carrier, family tracing, de novo, GWAS or dbNSFP analysis is provided by this local workflow. A hit is coordinate evidence, not proof of allele equivalence or pathogenicity.

| Entry point | Purpose |
| --- | --- |
| `svevi-local` | Resource import, annotation and export CLI |
| `svevi-web-local` | Single-user local resource manager and basic task inspection |
| Full SVEvi website | Separate React/Spring/Java deployment; see [project README](../README.md) |

**Before starting:** use Terminal on macOS or Linux, or a Linux shell under WSL2 on Windows. These examples use Bash/zsh syntax; do not paste them into PowerShell or Command Prompt. Obtain the project source from your maintainer and open its root directory, which contains `pyproject.toml`, `env/` and `tools/`. This tutorial does not assume a public source-download URL.

Choose **Conda** for a workstation workflow with local browser reports, or **Docker** for a container workflow. You need Conda or a running Docker daemon respectively, a writable workspace, and network access for the initial environment/build. Local annotation after installation uses local files. Large real resources need space for the source, registry index/details, task database and export copies; there is no single memory/disk estimate for all datasets. Start with the synthetic example.

## 2. Install one runtime

Run the following in the project root. Keep the same terminal open: the `svevi` helper and variables below last for that shell session. `svevi` is a tutorial helper, not an additional installed executable.

```bash
umask 077
export SVEVI_WORK="$HOME/svevi-tutorial"
mkdir -p "$SVEVI_WORK"/{input,schemas,repo,exports}
```

`SVEVI_WORK` is your private data workspace. Change its path before creating it if needed; quote paths containing spaces. Do not put inputs or resource data into the package/image.

### Option A: Conda

Check that `conda --version` works, then:

```bash
conda env create -f env/conda/environment.yml
conda run -n svevi-local python -m pip install --no-deps .

svevi() {
  conda run --no-capture-output -n svevi-local svevi-local \
    --repo "$SVEVI_WORK/repo" "$@"
}
cd "$SVEVI_WORK"
svevi doctor
```

The environment constrains Python to 3.11 and OpenJDK to 17; it is not a patch-level or platform lock. `pip install --no-deps .` installs this checkout. Build isolation may still download `setuptools>=68`; this is not an offline installation recipe. The CLI has no third-party Python runtime dependencies. ECC conversion additionally needs `java`, `javac` and a compatible external ECC JAR. Signing/replay needs an `openssl` executable supporting OpenSSL 3 Ed25519 operations; these optional tools are not validated by `doctor`.

### Option B: Docker

Check `docker version` and ensure the daemon is running. From the project root:

```bash
docker build -f env/docker/Dockerfile -t svevi-local:1.0.4 .
export SVEVI_IMAGE=svevi-local:1.0.4
SVEVI_GROUP=$(id -g)
if [ "$(uname -s)" = Darwin ]; then SVEVI_GROUP=0; fi

svevi() {
  docker run --rm --user "$(id -u):$SVEVI_GROUP" \
    -v "$SVEVI_WORK:/work" -w /work \
    "$SVEVI_IMAGE" --repo /work/repo "$@"
}
cd "$SVEVI_WORK"
svevi doctor
```

This builds the supplied Debian Bookworm / Python 3.11 / OpenJDK 17 image for the builder's architecture. For an ARM64 machine, build on that machine or use your supported cross-build setup; this tutorial does not verify published Docker Hub tags or a multi-architecture manifest. The build context allowlist excludes user resources and inputs.

| Host path | Container path | Purpose |
| --- | --- | --- |
| `$SVEVI_WORK` | `/work` | Persistent workspace |
| `$SVEVI_WORK/repo` | `/work/repo` | Registry, packages, manager uploads and tasks |
| `$SVEVI_WORK/input` | `/work/input` | Original input files |
| `$SVEVI_WORK/exports` | `/work/exports` | Exported files |

The helper always passes `--repo /work/repo`; `--rm` removes the container, while the mounted workspace persists. CLI options such as `--output` use paths inside the container. Relative paths below resolve under `/work`. The group selection accommodates common Docker Desktop/macOS mounts; Linux uses your current UID/GID. If permissions fail, inspect host directory ownership rather than running the workflow as root.

### Confirm installation

`doctor` should print JSON containing `repository`, `packages`, `sqlite: "ready"`, and `excluded: ["FAM", "PED", "dbNSFP"]`. A new registry has `packages: 0`; an existing one may have more. It checks basic registry initialization, not reference-genome correctness, Java availability or deployment performance.

Outside this helper, the installed CLI defaults to `~/.local/share/svevi`. Override it with `--repo` before the subcommand or the environment variable `SVEVI_LOCAL_REPOSITORY`. Spell all commands and this variable exactly as shown.

## 3. Annotate the synthetic example

You should now be in `$SVEVI_WORK`. The example resource covers **chr1 only** and declares GRCh38. This is a teaching fixture, not an enhancer database. `redistribution: allowed` applies to these invented records only; it does not grant permission for real resources. The `printf` commands create real Tab-separated files.

```bash
printf '%s\n' \
  '##fileformat=VCFv4.2' \
  '##contig=<ID=chr1,length=248956422>' \
  '##INFO=<ID=SVTYPE,Number=1,Type=String,Description="SV type">' \
  '##INFO=<ID=END,Number=1,Type=Integer,Description="End position">' \
  > input/examples.vcf
printf '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n' >> input/examples.vcf
printf 'chr1\t1000\texample-1\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=2000\n' >> input/examples.vcf
printf 'chr1\t5000\texample-2\tN\t<DUP>\t.\tPASS\tSVTYPE=DUP;END=6500\n' >> input/examples.vcf
printf 'chr1\t900\t2100\texample_enhancer_1\nchr1\t5200\t6400\texample_enhancer_2\n' \
  > input/enhancers.bed

cat > schemas/enhancers.json <<'JSON'
{
  "id": "tutorial-enhancers",
  "coordinate": "local:tutorial-enhancers:1",
  "label": "Synthetic tutorial enhancers",
  "model": "interval",
  "domain": "regulatory",
  "format": "bed",
  "assembly": "GRCh38",
  "coordinateSystem": "0-based-half-open",
  "contigs": {"chr1": 248956422},
  "aliases": {"1": "chr1"},
  "columns": {"chrom": 0, "start": 1, "end": 2, "id": 3},
  "license": {"redistribution": "allowed"}
}
JSON

svevi import input/enhancers.bed --schema schemas/enhancers.json
REFERENCE=local:tutorial-enhancers:1
svevi list
svevi verify "$REFERENCE"
svevi annotate input/examples.vcf \
  --output repo/tasks/demo --resources "$REFERENCE" \
  --assembly GRCh38 --owner tutorial-demo
```

Import returns a JSON string containing a 64-character package digest. `REFERENCE` selects the exact immutable coordinate `local:tutorial-enhancers:1`; it never selects a resource by list order. `verify` checks installed payload checksums. A CLI annotation can explicitly select an installed resource without activation; activation is needed for the manager's “Run with active resources”.

**Expected result, derived from the source and coordinates (not a new execution result):** two input variants, two distinct annotated variants, and two retained input/reference relations. `resource-runs.json` should show `SUCCEEDED`, `rawHitCount: 2`, and `matchedRecordCount: 2` for the synthetic resource.

| Input ID | Input interval, 1-based inclusive | Reference interval after BED conversion | Overlap |
| --- | --- | --- | ---: |
| `example-1` | `chr1:1000–2000` | `chr1:901–2100` | 1,001 bp |
| `example-2` | `chr1:5000–6500` | `chr1:5201–6400` | 1,200 bp |

The calculation uses inclusive overlap: `min(end1,end2) - max(start1,start2) + 1`. BED starts are converted by adding one. These interval hits do not classify an SV as pathogenic.

The task should contain:

```text
svevi-tutorial/
  input/                         # Original input files
  schemas/                       # Resource declarations
  repo/
    registry.sqlite
    packages/<digest>/           # Immutable shared reference data
    tasks/demo/
      results.sqlite
      analysis.lock
      engine-manifest.json
      resource-runs.json
      export/index.html
  exports/
```

Annotation prints a JSON manifest after completion. Check `variantCount` in `export/data/overview.json` and `status` in `resource-runs.json`; do not infer success from an HTML file alone. No wall-time target is promised. `SUCCEEDED_ZERO_HITS` is a valid completed resource run, not a failure or evidence of a benign variant.

## 4. Open and export results

### Start with the generated summary

Open `$SVEVI_WORK/repo/tasks/demo/export/index.html` using your browser's **Open File** command. On macOS you can use:

```bash
open "$SVEVI_WORK/repo/tasks/demo/export/index.html"
```

The generated local-engine report has `offlineScope: summary_only` and `offlineExplorerAvailable: false`, even for this small example. Its summary and compact input index can be viewed offline; full shared reference attributes are resolved from the registry. Copying `index.html` alone does not create a complete report. Keep its assets and the full task directory.

### Export tables and a portable report

For the synthetic resource, in the same shell/workspace:

```bash
svevi export-table repo/tasks/demo --output exports/summary.tsv.gz --scope summary
svevi export-table repo/tasks/demo --output exports/evidence.tsv.gz --scope evidence
svevi export-portable repo/tasks/demo --output exports/demo-report.zip
```

Tables are gzip-compressed TSV, with a companion `.manifest.json` recording scope, row count and checksum. The demo summary should have two data rows; evidence should have two data rows with overlap bp 1001 and 1200. Evidence export includes candidate relations and a `retained` field, so rows may include rejected candidates in filtered real analyses.

**`demo-report.zip` is a ZIP archive, not an HTML file.** Extract it into a new folder using your file manager and open the extracted `index.html`. Retain the other files beside it. The CLI portable export takes the whole task, has no filtering option, and has default budgets of 20,000 input records, 500,000 annotation relations and 512 MiB of compressed reference detail. If it exceeds a budget, keep the original task and use table exports; do not assume a ZIP can bypass detail/report limits.

All selected resources must permit the requested export scope. `local-only` and `recipe-only` resources can be annotated locally but are rejected by these table, portable and replay export gates, including summary tables. The report detail server also checks the `detail` scope. Do not change a resource's declared policy merely to bypass a restriction.

### Optional: use the local report service

For resources permitting the `detail` scope, Conda can run the bundled report module for online report interaction:

```bash
conda run --no-capture-output -n svevi-local \
  python -m svevi_report_export.serve_report \
  --report "$SVEVI_WORK/repo/tasks/demo/export" \
  --database "$SVEVI_WORK/repo/tasks/demo/results.sqlite" \
  --repository "$SVEVI_WORK/repo" --port 8895
```

Open the exact `[REPORT] http://127.0.0.1:PORT/` address printed in the terminal. It may choose another free port if 8895 is occupied. Keep that process running, and stop it with Ctrl+C when finished.

This service does not currently resolve every `sharedRef` into full registry attributes: its record handler reads task-local detail, whereas this local engine stores full detail in shared packages. Do not treat the service as a complete reference-detail viewer for this workflow. For full permitted offline details, use the portable ZIP above. For local registry inspection, `svevi query "$REFERENCE" chr1 1000 2000` lists compact matching records; copy the exact `recordKey` from a record and pass it to `svevi detail "$REFERENCE" RECORD_KEY` to read its stored attributes. Replace `RECORD_KEY` with that actual key.

The report server binds to loopback inside its runtime and has no host-binding option. A normal Docker `-p` mapping does not reach it, so this tutorial uses portable ZIPs for Docker report viewing. The local manager below is a different service and supports normal port publishing.

## 5. Use the local browser manager

Choose the command for your installed runtime. Variables are from section 2; if opening another terminal, restore them first.

Conda:

```bash
conda run --no-capture-output -n svevi-local svevi-web-local \
  --repo "$SVEVI_WORK/repo" --host 127.0.0.1 --port 8765
```

Docker:

```bash
docker run --rm --user "$(id -u):$SVEVI_GROUP" \
  -p 127.0.0.1:8765:8765 -v "$SVEVI_WORK:/work" \
  --entrypoint svevi-web-local "$SVEVI_IMAGE" \
  --repo /work/repo --host 0.0.0.0 --port 8765
```

Open the exact `http://127.0.0.1:8765/#token=...` URL printed at startup. Use `127.0.0.1`, not `localhost`; Host/Origin checks expect that address. The token is valid for the manager process, not a one-time link. The page stores it in browser session storage and removes it from the address bar. Every restart generates a new token; reopen the new complete URL after restarting. Keep the token private.

1. Under **Installed resources**, activate the intended version and deactivate unrelated resources before running. Every active resource is selected by the manager.
2. To import, choose the resource file under **Import custom annotation data**, paste its schema, then select **Validate and convert**.
3. Under **Annotate locally**, choose the input and matching assembly, then **Run with active resources**.
4. Use **Refresh** to update job progress. Imports finish as `READY`; annotations finish as `COMPLETED`. A `FAILED` job needs its error inspected.
5. Under **Tasks and job progress**, open a task and a variant for basic JSON inspection. The current page exposes the first 25 input variants and at most 100 annotations for a selected variant; it is not a complete paginated report browser. Use the report/table workflows above for broader inspection where policy permits.

The manager stores uploads under `repo/uploads` and generated tasks under `repo/tasks/<jobId>`. Mounting sibling `/data/uploads` or `/data/tasks` does not persist these paths. The demo CLI task is visible because it was also written under `repo/tasks`.

Uploads are limited to 500 MiB per file. Manager workers run one job at a time with a one-hour limit and additional process limits; CLI execution has a different operating path. For larger jobs, use the CLI with sufficient resources. Closing the browser does not stop a job. Ctrl+C stops the manager; on restart unfinished jobs are marked failed and must be resubmitted. Check partial task directories before retrying.

An empty **Official catalog** is expected without an operator-configured signed catalog. The image includes no annotation databases. Sync/install requires a trusted catalog URL, public key, key ID and host allowlist configured by the operator; do not use arbitrary keys or download hosts.

## 6. Import your own resources

Keep original source files and record their provider, release, assembly, checksum and permission terms. Import validates structure and computes checksums; it does not independently establish that an upstream file really belongs to the claimed release or assembly. Inspect `packages/<digest>/manifest.json`, `schema.json` and `build-report.json` before activation.

| Resource | Required declaration and checks |
| --- | --- |
| BED | `model: interval`, `format: bed`, `coordinateSystem: 0-based-half-open`; zero-based column indices as in the demo |
| TSV | `format: tsv`; a unique header row; `columns` may use header names or zero-based indices; declare coordinate system and optional `fields` types (`string`, `integer`, `decimal`, `boolean`) |
| GTF | `model: gene_feature`, `format: gtf`, `coordinateSystem: 1-based-inclusive`; consistent gene/transcript/child hierarchy, IDs, strand and containment |
| Known-SV VCF | `model: sv_event`, `format: vcf`, `coordinateSystem: 1-based-inclusive`; eight-column sites-only VCF with supported SV types |
| ECC | A compatible external ECC JAR, JDK and explicit model/schema; use `import-ecc` rather than ordinary `import` |

For GTF, start from the demo schema, replace `id`, `coordinate`, `label`, `model`, `format`, `coordinateSystem`, `contigs`, `aliases` and `license`, and remove BED-specific `columns`. Include parent gene/transcript records, not an exon-only file. For known-SV VCF, a chr1-only schema template is:

```json
{
  "id": "study-known-sv",
  "coordinate": "local:study-known-sv:1",
  "label": "Study known SV",
  "model": "sv_event",
  "format": "vcf",
  "assembly": "GRCh38",
  "coordinateSystem": "1-based-inclusive",
  "contigs": {"chr1": 248956422},
  "aliases": {"1": "chr1"},
  "license": {"redistribution": "local-only"}
}
```

Save it as `schemas/known-sv.json`, place a compatible sites-only source at `input/known-sv.vcf.gz`, then run `svevi import input/known-sv.vcf.gz --schema schemas/known-sv.json`. For GTF, use `svevi import input/genes.gtf.gz --schema schemas/genes.json` after preparing that schema. These are user-supplied files, not bundled examples.

For ECC, place the source, compatible JAR and schema under the workspace; for example:

```bash
svevi import-ecc input/resource.ecc --schema schemas/resource.json --ecc-jar input/ecc.jar
```

Use a complete, authoritative contig dictionary for real analyses. Every selected resource must have exactly the same contig dictionary digest and matching assembly. Renaming `1` to `chr1` through `aliases` does not perform liftover. The first resource's aliases normalize input chromosomes. `unknownContigPolicy: exclude` can skip unknown **resource** contigs during import; it is not a supported workaround for unknown chromosomes in annotation input. Prefer strict validation and explicitly reconcile the input with the reference dictionary.

Versions use `namespace:name:version`. Reusing a coordinate with changed contents is rejected: change the version and re-import. Import does not activate a package automatically. `svevi verify "$REFERENCE"` checks payload integrity, and `svevi activate "$REFERENCE"` selects that resource version for the manager. Existing tasks remain pinned to their original digests.

## 7. Matching and reproducibility

After preparing and importing the files in section 6, an example real known-SV analysis is:

```bash
svevi annotate input/study.vcf.gz \
  --output repo/tasks/study-v1 --resources local:study-known-sv:1 \
  --assembly GRCh38 --owner study-v1 --plan auto \
  --filters-json '{"require_type_match":true,"min_reciprocal_overlap":0.5}'
```

The input `input/study.vcf.gz` must be supplied by you. These options are not needed for the synthetic BED demo.

- `--filters-json` matching thresholds and `require_type_match` apply to `sv_event` resources only; BED/GTF overlap relations are not filtered by these known-SV settings. Defaults impose no additional type/fraction thresholds.
- Interval reciprocal overlap is the minimum of input-covered and reference-covered fractions. Point INS events have no interval fractions; fraction thresholds therefore do not evaluate them as interval evidence. This does not measure insertion sequence identity.
- `--plan auto|indexed|scan` controls query execution, not the biological matching definition.
- `--max-records N` is an optional first-N-record subset, not random sampling. Omit it for a full analysis and inspect `analysisScope` and `maxRecords` before interpreting counts.
- The parser trusts the supplied assembly argument and contig declaration; it does not detect or convert the genome build. Genotype/FORMAT and pedigree metadata are rejected; prepare and independently validate a sites-only derivative if starting from a population VCF. This loses carrier/family information.

Keep the original input and checksum, resource sources and provenance, schemas, full registry, full task directory, software source revision, and runtime version/image identity. `analysis.lock` records input and engine digests, resource digests, filters, plan and scope. `engine-manifest.json` and `resource-runs.json` record execution/report metadata and resource outcomes. Shared reference detail lives in pinned registry packages: the task folder alone is not a complete backup. Stop jobs and manager processes before copying the registry, including its SQLite state. Conda and the Dockerfile constrain versions but do not by themselves reproduce a specific environment byte-for-byte.

Counts have different meanings: annotation hits are retained input/reference relations; annotated variants are distinct input records with retained hits; known-SV counts refer to reference records. Multiple resource hits are not independent biological confirmations.

### Optional signed replay

Requires an OpenSSL 3 executable with Ed25519 support and permission for `replay` and `locus` scopes. This same-registry example is optional:

```bash
svevi keygen --private exports/replay-private.pem --public exports/replay-public.pem
svevi export-replay repo/tasks/demo --output exports/demo-replay.zip \
  --private-key exports/replay-private.pem --key-id tutorial-key
svevi import-replay exports/demo-replay.zip --output repo/tasks/restored-demo \
  --public-key exports/replay-public.pem --key-id tutorial-key --owner restored-demo
```

The output directory must be new/empty; do not rerun key generation over existing keys. Keep the private key private. Replay restores saved candidate relations; it does not rerun annotation, bundle the installed reference packages, or certify source authenticity. Another registry must already contain the exact locked resource digests and trust the signing public key through a separate channel.

## 8. Troubleshooting and maintenance

| Symptom | Next action |
| --- | --- |
| `svevi: command not found` | Recreate the section 2 helper in this terminal; it is not an installed command. For a missing installed executable, repeat installation from the source root. |
| `conda: command not found` / Docker daemon unavailable | Install/configure that prerequisite first, then check `conda --version` / `docker version`. |
| Wrong or empty registry | Check `svevi doctor` and `svevi list`. Use the same explicit repository and Docker mount for import, annotation and export. |
| Eight-column/sites-only error | Validate a derived VCF with exactly the eight fixed columns and no FORMAT/sample/pedigree declarations; re-run into a new task path. |
| Multi-ALT/BND/unsupported type | Use a validated workflow suitable for that event model. Do not simply strip ALT alleles or breakend notation to force acceptance. |
| Unknown contig / outside reference / dictionary mismatch | Correct assembly, authoritative lengths and aliases; rebuild compatible resource versions, inspect `svevi list`, then retry. |
| `Existing result cannot be overwritten` | Preserve the old task. Choose a new `--output repo/tasks/demo-2` and new `--owner tutorial-demo-2`. |
| `Immutable coordinate already points to different content` | Increment the schema coordinate version and import again; run `svevi verify` on the selected version. |
| Resource license forbids export/detail | Check the installed package policy. Continue with permitted local inspection or obtain suitable permission and a correctly versioned resource. |
| Manager 403/token failure | Reopen the current startup URL with `127.0.0.1` and its new token; keep the mapped/container manager port at 8765 in these examples. |
| Zero hits | Confirm `SUCCEEDED_ZERO_HITS`, assembly, coordinate system and matching settings. A completed zero-hit run is not a clinical conclusion. |
| Docker permission error | Check write permission on `$SVEVI_WORK/repo`, UID/GID mapping and Docker Desktop file sharing; re-run `svevi doctor`. |
| `java`/`javac` unavailable or ECC conversion fails | Inspect the selected runtime and compatible JAR; `doctor` cannot validate ECC toolchain compatibility. |
| Portable export budget exceeded | Use compressed tables or a validated smaller task; this CLI's `export-portable` has no selection filter. |

After Ctrl+C or a failed CLI run, inspect the message and preserve diagnostic files. A partial `analysis.lock` is not a completed result. Retry into a new task path after fixing the cause. Failed exports may also leave partial artifacts; use a new export name and verify the companion manifest before using a table.

Before reclaiming space, back up complete tasks and their pinned registry packages. Deleting a task folder alone does not release its pin. Only when you deliberately retire that task, use `svevi release OWNER` with its recorded `taskId`; do not release owners still needed for replay/detail. A resource can be removed only after it is inactive and unpinned by every task: use `deactivate`, then `remove` for the explicit reference. Do not manually delete package directories. Original files in `input/` are separate from registry packages.
