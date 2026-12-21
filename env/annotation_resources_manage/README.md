# SVLink Annotation Resource Manager

This directory contains an independently runnable web manager, a CLI, a Java ECC converter, examples, tests, and Linux/macOS service scripts. It reuses the project's central registry, shared indexes and details, reference locks, and signed catalog under `tools/local/svlink_local`; it does not create a second resource database.

See [the local website guide](../local_site.en.md) for a synthetic example and [the CLI guide](../README.en.md) for registry commands.

## Run the local web manager

Requirements: Python 3.11 or later with SQLite RTree support, a JDK (`java` and `javac`), and the ECC JAR shipped with the project. No pip or npm packages are required.

```bash
cd /path/to/SDFA_web

# Optional: use the Python runtime already prepared for this project.
export PYTHON="$PWD/data/local-web-test/python/bin/python"

# Use an isolated repository by default. To share an existing SVLink repository,
# set this variable to its absolute path instead.
export SVLINK_LOCAL_REPOSITORY="$PWD/env/annotation_resources_manage/_state/repository"

bash env/annotation_resources_manage/deploy.sh start \
  --port 8766 \
  --root "$PWD/env/annotation_resources_manage/examples"
```

The terminal prints a URL such as `http://127.0.0.1:8766/#token=...`. Open the full URL. The page removes the token from the address bar after loading it into memory. Reopen the startup URL after refreshing the page. `_state/service/manager.log` also contains the private URL; do not share that log.

```bash
bash env/annotation_resources_manage/deploy.sh status
bash env/annotation_resources_manage/deploy.sh stop

# Foreground mode. Press Ctrl+C to stop. Repeat --root to scan multiple paths.
bash env/annotation_resources_manage/run.sh serve --port 8766 \
  --root /absolute/path/to/resources
```

The web interface includes installed resources, the official catalog, custom imports, local file discovery, jobs and SVLink integration, and a guide. Jobs run serially with a queue limit of 16. The manager listens only on `127.0.0.1` and does not modify existing SVLink services on ports such as 5174 or 8081.

Use `.tsv` files for web imports. The CLI also accepts gzip-compressed standard tables. Browser uploads use the existing 500 MiB staging limit; this is not a public annotation upload policy. Use the CLI for large files to avoid an extra upload copy.

## Try the example records

```bash
# Preview without creating a resource package.
bash env/annotation_resources_manage/run.sh preview \
  env/annotation_resources_manage/examples/point.tsv \
  --recipe env/annotation_resources_manage/examples/point.recipe.json

# Convert: disk sort, Java ECC output, and shared query package import.
# The report includes the digest, ECC path, and record ranges.
bash env/annotation_resources_manage/run.sh import \
  env/annotation_resources_manage/examples/point.tsv \
  --recipe env/annotation_resources_manage/examples/point.recipe.json

bash env/annotation_resources_manage/run.sh list
bash env/annotation_resources_manage/run.sh verify local:demo_point:v1
bash env/annotation_resources_manage/run.sh activate local:demo_point:v1

# Existing query and detail commands are forwarded to svlink-local.
bash env/annotation_resources_manage/run.sh native query \
  local:demo_point:v1 chr1 12 12
```

The examples contain three manually written records and are not biological evidence. Their contig map includes only `chr1` and `chr2`, not a complete GRCh38 dictionary. Duplicate rsIDs remain separate associations, and a P value such as `1e-400` retains its original text.

## Standard TSV and recipes

Standard interval columns:

```text
contig<TAB>startPos<TAB>endPosition<TAB>ID<TAB>other attributes...
```

Standard point columns:

```text
contig<TAB>startPos<TAB>ID<TAB>other attributes...
```

`<TAB>` means a literal tab. By default, lines beginning with `#` are comments, the first non-empty non-comment line is the header, encoding is UTF-8, and coordinates are 1-based inclusive. Quoted fields spanning physical lines are not supported. ID must be non-empty; it is a display label, not a uniqueness key.

The web form asks for an ID, version coordinate, assembly, category, model, and license. A reference `.fai` file can populate the first two columns of the contig length map. Advanced settings support a delimiter, comment prefix, coordinate system, column-name or zero-based-index mappings, and ECC field types. Download the recipe to repeat the import with the CLI.

Optional recipe fields:

```json
{
  "delimiter": "\t",
  "commentPrefix": "#",
  "header": true,
  "columns": {"contig": "CHROM", "start": "POS", "id": "SNP"},
  "aliases": {"1": "chr1"},
  "fieldTypes": {"sample_count": "int32", "effect": "float64", "PValue": "string"},
  "maxDecodedBytes": 21474836480
}
```

These fields are combined with required fields from the example recipes. The CLI supports `header: false` with `columnNames`; the first web version requires a header. Coordinate systems are `0-based-half-open` and `1-based-inclusive`; the converter does not guess from a file extension. A zero-based point is converted internally by adding one; it has no separate end coordinate.

Attributes default to string. Core ECC coordinates use int32 and source line numbers use int64. Additional attributes may use int32, int64, or float64. Missing numeric values, overflow, and non-zero underflow fail validation; keep the value as text or define missing-value handling explicitly. P values are not inferred as floating point. All original columns and values are also stored in `sourceFields`; duplicate IDs and distinct associations at the same coordinate are retained.

**BED, VCF, GTF, GFF, and arbitrary ECC files are not standard TSV input.** Do not upload them as if they had a TSV header. Use the existing dedicated import paths, for example:

```bash
bash env/annotation_resources_manage/run.sh native import \
  /absolute/resource.gtf --schema /absolute/validated-gene.schema.json

bash env/annotation_resources_manage/run.sh native import-ecc \
  /absolute/resource.ecc --schema /absolute/validated.schema.json \
  --ecc-jar "$ECC_JAR"
```

Those paths retain their existing format constraints. In particular, a hierarchical gene ECC must not be flattened into an older generic schema. The dedicated gene ECC builder remains responsible for that format. dbNSFP continues to use its existing specialized context service; a generic resource name cannot bypass those constraints.

## Discovery and resource lifecycle

```bash
bash env/annotation_resources_manage/run.sh discover /absolute/resources /another/root
bash env/annotation_resources_manage/run.sh jobs
bash env/annotation_resources_manage/run.sh deactivate local:demo_point:v1
bash env/annotation_resources_manage/run.sh remove local:demo_point:v1
```

Discovery compares file stat fingerprints and visits at most 10,000 directory/file entries. It skips symlinks and the current repository, does not open every ECC file, does not identify an assembly, and never imports or activates a file automatically. Missing roots and truncated scans are reported. A file whose contents change without a stat fingerprint change may not be detected; import and verification still use SHA-256.

Activation verifies the complete package and deactivates other versions with the same ID and assembly. Task pins prevent removal of referenced versions. New data must use a new version coordinate. Removing a query package does not remove original source files, upload copies, or ECC conversion archives.

## Official catalog and downloads

No real Fudan server URL or public key is hard-coded in this directory. The manager makes no catalog request until an administrator configures the existing signed catalog:

```bash
bash env/annotation_resources_manage/deploy.sh stop

# Replace the placeholders with the actual deployment configuration.
bash env/annotation_resources_manage/deploy.sh start --port 8766 \
  --catalog-url 'https://YOUR-REAL-HOST/resources/catalog.json' \
  --public-key /absolute/trusted-public.pem \
  --key-id svlink-official-v1 \
  --allow-host YOUR-REAL-HOST
```

The web action for refreshing the catalog verifies its signature and expiry. Installation verifies SHA-256, the package manifest, and indexes. Downloads use an allowed-host list and the existing resume support. Installed packages are not activated automatically.

Equivalent CLI operations:

```bash
bash env/annotation_resources_manage/run.sh native sync \
  'https://YOUR-REAL-HOST/resources/catalog.json' \
  --public-key /absolute/trusted-public.pem --key-id svlink-official-v1 \
  --allow-host YOUR-REAL-HOST

bash env/annotation_resources_manage/run.sh native install PACKAGE_DIGEST \
  --public-key /absolute/trusted-public.pem --key-id svlink-official-v1 \
  --allow-host YOUR-REAL-HOST
```

Official publication continues to use `native publish-catalog`; only query packages explicitly allowed for redistribution may be published. ECC conversion archives are excluded from the v1 runtime package to preserve existing installation checks.

## Integrate with local SVLink

```bash
bash env/annotation_resources_manage/run.sh linkage --assembly GRCh38
```

The command prints `springArguments` containing the central repository path and an allowlist of verified, active package digests. Add these arguments to your own backend startup command; do not paste JSON directly into a shell.

The existing `env/local_web_test.sh` explicitly passes an empty `sdfa.local-repository` and therefore continues to use its original ECC test path. This manager does not silently alter that script. If you use the shared registry, apply the generated arguments in a separate, controlled backend startup command. The current frontend offers GRCh37, GRCh38 and T2T-CHM13v2.0, but each analysis still needs matching installed resources and a consistent authoritative contig dictionary. The synthetic complete-website tutorial in `env/local_site.en.md` tests GRCh38 fixtures; this is not acceptance evidence for every real resource or assembly.

The existing local engine can also run a standalone query or annotation:

```bash
bash env/annotation_resources_manage/run.sh native annotate \
  --input /absolute/sites-only-SV.vcf \
  --output /absolute/new-result-directory \
  --resources local:demo_point:v1 \
  --assembly GRCh38 --profile local_custom
```

This command uses the existing local engine input contract; this manager does not change VCF parsing or visualization. Administrator resource publication for a local deployment is separate from public user upload policies. Do not expose this tool directly to the internet.

## Linux node deployment

Copy or clone the full SVLink project while preserving the relative locations of `tools/local`, this directory, and `backend/libs/ecc-alpha-5.1.jar`. The resource manager can run without starting the Java web backend.

```bash
cd /absolute/SDFA_web
export PYTHON=python3
export JAVA_HOME=/absolute/jdk
export SVLINK_LOCAL_REPOSITORY=/data/svlink/resource-repository
export SVLINK_MANAGER_RUN_DIR=/data/svlink/resource-manager-service

bash env/annotation_resources_manage/deploy.sh start --port 8766 \
  --root /data/svlink/resource-sources
bash env/annotation_resources_manage/deploy.sh status
```

From your workstation, create an SSH tunnel and open the complete token URL printed in the server log:

```bash
ssh -N -L 8766:127.0.0.1:8766 YOUR_SERVER
```

Use the same local forwarded port, 8766, to satisfy strict Host and Origin checks. Do not put the token in a public proxy access log. Do not run multiple manager instances against the same repository; restart recovery assumes one administrator service.

## Storage and resource limits

- SQLite sort cache is 16 MiB per conversion process. The Java ECC writer uses `-Xmx512m`; the ECC verifier uses `-Xmx256m`. These are component settings, not a whole-machine RSS guarantee.
- Child processes have a 3,600-second CPU limit, a 20 GiB per-file limit, and a 128-file-descriptor limit. The wall-clock limit is about 3,700 seconds. Larger resources may need to be split or handled by a dedicated converter.
- Conversion still creates temporary sort data, normalized tables, and JSONL. Temporary storage grows with the source record count; this is not a zero-intermediate-file workflow. Free space is checked every 10,000 rows and must remain above 256 MiB. The temporary directory is cleaned on failure.
- The shared query package and ECC archive are each stored once in the repository, not copied per task. Build reports record bytes and elapsed time at the end of stages; they are not peak storage or RSS measurements.
- Browser source copies remain in `uploads/`, job logs in `staging/*.log`, and download cache in `downloads/`. The first version has no automatic retention period to avoid deleting files in active use. For larger deployments, prefer the CLI and periodically review actual references while the service is stopped and backups are available.
- A failed build or version conflict may leave an unreferenced ECC archive. These archives are not garbage-collected automatically. Do not delete `packages/` based on this note; the registry and task pins own those references.

Measure one import on Linux with:

```bash
/usr/bin/time -v bash env/annotation_resources_manage/run.sh import \
  /absolute/source.tsv --recipe /absolute/recipe.json \
  > /absolute/import-report.json 2> /absolute/import-time.log

du -sk "$SVLINK_LOCAL_REPOSITORY/packages" \
  "$SVLINK_LOCAL_REPOSITORY/manager" \
  "$SVLINK_LOCAL_REPOSITORY/uploads" \
  "$SVLINK_LOCAL_REPOSITORY/staging"
```

On macOS, use `/usr/bin/time -l`. Functional tests for this manager do not establish peak memory for large real resources or public concurrency capacity.

## Verification commands

```bash
python3 -m unittest discover -s env/annotation_resources_manage -v
PYTHONPATH=tools/local:tools/local/tests python3 -m unittest discover -s tools/local/tests -v
bash -n env/annotation_resources_manage/run.sh env/annotation_resources_manage/deploy.sh
```

The new tests invoke the JDK and ECC writer to check sorting, contig ranges, raw attributes, duplicate records, very small P values, coordinate conversion, incremental discovery, task-pin removal protection, and web upload, preview, asynchronous build, and authorization. Existing regressions cover local signed-catalog publication, sync, install, and download resume. No real official server is used by these tests.
