# Run the Complete SVLink 1.0.4 Website with Docker

Build the React frontend and Spring/Java/Python backend locally from the source bundle with three JARs. Use only `env/docker/compose.local.yml` throughout. It builds both targets in `env/docker/web.Dockerfile`. The backend uses persistent H2 storage. Use `env/local_docker.py` to initialize data, generate seven synthetic resources and check the service. The standalone [CLI and resource manager](README.en.md) use `env/docker/Dockerfile`.

Prepare a Docker engine with Compose v2, Bash and a browser. The first build needs network access for base images and Maven, pip and npm dependencies, plus disk space for caches. The host needs no Conda, Java, Python or Node.js installation. Use Linux containers, build for the local architecture and check the resulting images in section 3.

On Windows, enable Docker Desktop integration for your WSL2 distribution and use Linux containers. Run Bash as a non-root WSL2 user and keep sources and data under the Linux `$HOME`. Run `explorer.exe .` in the data directory to select `private-demo/sources/input.vcf` in a Windows browser. Paths under `/data` belong to the container. These instructions do not cover native Windows containers or PowerShell.

Relative links in a Markdown guide downloaded from Help refer to the extracted source tree. Open `env/local_site.docker.en.md` there to follow them. Historical notes do not establish task, detail or export acceptance for this installation.

## 1. Download and Verify the Source Bundle and Prepare Docker

Start Bash in an empty private directory with `curl`, `tar` and either `shasum` or `sha256sum` available. Check the archive against its companion `.sha256` file before extraction, then verify every file listed in `manifest.sha256` from the extracted root. Stop on any mismatch. Keep the archive, checksum and logs.

```bash
set -euo pipefail
umask 077
export SVLINK_ARCHIVE=svlink-local-site-1.0.4.tar.gz
curl --fail --location --retry 3 --output "$SVLINK_ARCHIVE" \
  https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz
curl --fail --location --retry 3 --output "$SVLINK_ARCHIVE.sha256" \
  https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz.sha256

if command -v shasum >/dev/null; then
  shasum -a 256 -c "$SVLINK_ARCHIVE.sha256"
else
  sha256sum -c "$SVLINK_ARCHIVE.sha256"
fi
test ! -e svlink-local-site-1.0.4 || { printf 'Choose an empty directory.\n'; exit 1; }
(
  umask 022
  tar -xzf "$SVLINK_ARCHIVE"
)
cd svlink-local-site-1.0.4
if command -v shasum >/dev/null; then
  shasum -a 256 -c manifest.sha256
else
  sha256sum -c manifest.sha256
fi
export SVLINK_SOURCE="$PWD"
ls -lh backend/libs/SDFA5.0.jar backend/libs/ecc-alpha-5.1.jar backend/libs/ecc-alpha-5.1-web.jar
```

Run the next commands from `$SVLINK_SOURCE` (`svlink-local-site-1.0.4/`). The bundle contains the source, guides and the three JARs listed above. Annotation databases and private task data are excluded. Keep the extracted directory.

Extraction uses `umask 022` in a subshell so the non-root container user can read the source and JARs copied into the image. The host data directory still uses `umask 077`.

```bash
test -f env/docker/compose.local.yml
test -f env/docker/web.Dockerfile
test -f env/local_docker.py
```

Install/start your institution-supported Docker runtime first. On macOS open Docker Desktop and wait until its engine is running; on Linux have the administrator prepare a working daemon and your non-root user's Docker access. Windows requires a working Docker Desktop/WSL2 Linux Bash setup. Runtime installation is a platform prerequisite, not performed by these files. Stop if docker version cannot report both client and server. Preserve TLS/network errors and use approved proxy/CA configuration; do not disable verification or remove unrelated images/containers.

## 2. Select a Fresh Home, Project and Port

Check `docker compose ls` and `docker image ls` first. This example uses project `svlink-local` and local tag `1.0.4`. For parallel installations, choose a distinct `SVLINK_PROJECT`, `SVLINK_WEB_TAG`, unused port and data home to avoid replacing another build. Restore the same variables on restart. Keep Docker and Conda homes separate.

The default home expands to an absolute path outside the source. Change it now for another disk. Use the actual non-root host UID and actual host GID on all platforms, including macOS. The container write check must prove this bind works; do not force a special group without a measured sharing problem. Do not run the backend as root, chmod 777 or chown unrelated data. The Docker image's ownership of /data does not repair a bind mount's host permissions.

```bash
# Run in Bash from the extracted source root.
set -euo pipefail
cd "$SVLINK_SOURCE"
export SVLINK_HOME="$HOME/SVLink-Docker-data-1.0.4"
export SVLINK_UID="$(id -u)"
export SVLINK_GID="$(id -g)"
export SVLINK_PROJECT=svlink-local
export SVLINK_WEB_PORT=8084
export SVLINK_WEB_TAG=1.0.4
test "$SVLINK_UID" -ne 0 || { printf 'Use a non-root login.\n'; exit 1; }
case "$SVLINK_HOME" in /*) ;; *) printf 'SVLINK_HOME must be absolute.\n'; exit 1 ;; esac
case "$SVLINK_HOME/" in "$SVLINK_SOURCE/"*) printf 'Choose a home outside the source tree.\n'; exit 1 ;; esac
test ! -e "$SVLINK_HOME" || { printf 'Choose a fresh data home for first installation.\n'; exit 1; }
docker version || exit 1
docker compose version || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml config --quiet || exit 1
test -z "$(docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml ps -aq)" || {
  printf 'Project already owns containers: choose a new SVLINK_PROJECT.\n'; exit 1;
}
for service in backend frontend; do
  if docker image inspect "svlink-local-$service:$SVLINK_WEB_TAG" > /dev/null 2>&1; then
    printf 'Local image tag already exists. Choose a fresh SVLINK_WEB_TAG.\n'
    exit 1
  fi
done
umask 077
mkdir -p "$SVLINK_HOME/logs"
docker info --format 'server={{.ServerVersion}} os={{.OSType}} arch={{.Architecture}} cpus={{.NCPU}} memoryBytes={{.MemTotal}}' \
  > "$SVLINK_HOME/logs/docker-server.txt" || exit 1
```

Read `"$SVLINK_HOME/logs/docker-server.txt"`: require a real server version, Linux OS, architecture, nonzero CPU and nonzero allocated memory. A formatted docker info command can sometimes emit error text/empty fields despite exit 0; these are not valid identity/capacity. If the daemon is unavailable, stop here. Record Docker/Compose versions, architecture and allocated VM resources. The backend limit is 4 GiB and 2 CPUs, frontend 256 MiB; the VM needs room beyond those processes for the engine, image builds and other workloads. Start with tiny fixtures; no full-database capacity is promised. Review Docker's own available disk as well as the host bind filesystem.

Save these exact variables for every future shell, then `cd "$SVLINK_SOURCE"`. First-install absence checks apply only to creating a new home; do not repeat them for restart. Compose uses the explicit `-f` so the unrelated production Compose/password/schema settings are not merged.

The Bash failure settings stop this session on a failed step. Reopen Bash and restore the variables before a corrected retry; elapsed time is not evidence that a failed command recovered.

Keep -T --interactive=false on non-heredoc Compose run commands. Compose otherwise attaches stdin and can consume later commands when a whole block is pasted or passed to Bash through stdin; -T alone only disables the terminal. The Python/jshell heredoc commands intentionally retain stdin for their supplied program text, so do not add --interactive=false to those commands.

## 3. Build Both Images Locally and Initialize Persistent Data

Build `backend` and `frontend` from the extracted source root. If a base image or dependency download fails, keep the log and see [Network Recovery](#network-recovery) in section 9. After building, use the same tag for `run` and `up`. The `--pull never` option requires the locally built images.

```bash
if docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml build backend frontend \
  > "$SVLINK_HOME/logs/docker-build.log" 2>&1; then
  printf 'Built both local images. Keep docker-build.log.\n'
else
  printf 'Local build failed. Check docker-build.log and section 9 before retrying.\n'
  exit 1
fi
docker image inspect "svlink-local-backend:$SVLINK_WEB_TAG" "svlink-local-frontend:$SVLINK_WEB_TAG" \
  --format '{{.RepoTags}} id={{.Id}} os={{.Os}} arch={{.Architecture}}' \
  > "$SVLINK_HOME/logs/docker-images.txt" || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_docker.py init || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_docker.py doctor || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import hashlib, pathlib, shutil
for name in ("SDFA5.0.jar", "ecc-alpha-5.1.jar", "ecc-alpha-5.1-web.jar"):
    path = pathlib.Path("/app/backend/libs") / name
    print(name, hashlib.sha256(path.read_bytes()).hexdigest())
space = shutil.disk_usage("/data")
print("Data total/free bytes:", space.total, space.free, "used fraction:", space.used / space.total)
for name in ("state", "uploads", "results", "logs", "tmp", "gene-locus-store"):
    path = pathlib.Path("/data") / name / ".write-check"
    with path.open("x") as stream:
        stream.write("ok")
    path.unlink()
print("Bind mount writable under selected UID/GID")
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend jshell -J-Duser.home=/data <<'JAVA'
import java.nio.file.*;
for (String name : new String[]{"uploads", "results"}) {
    var store = Files.getFileStore(Path.of("/data", name));
    long total = store.getTotalSpace(), usable = store.getUsableSpace();
    System.out.println(name + " totalBytes=" + total + " usableBytes=" + usable + " usedFraction=" + (1.0 - (double) usable / total));
}
/exit
JAVA
```

Check both local image tags, IDs and architectures in `logs/docker-images.txt`. Inspect the Java FileStore output for real total bytes, usable bytes and used fractions on both uploads and results, with no REPL errors. Keep build logs, base image details, package provenance and the source bundle checksum. Mutable base tags and online dependency resolution can change the build.

init creates JSON documents with .yml names (valid YAML), preserving any existing local.yml/resources.yml/catalog. It does not reset settings. It creates the persistent H2 path and writable directories. doctor checks image Python/JDK/SQLite RTree, not website tasks. Runtime includes full JDK17 so resource preparation uses container javac. Maven3.9 is a build-stage tool; frontend Node22/npm build inside its stage. Backend builds run Maven with tests skipped. Backend web heap is 1 GiB; annotation heap is 512 MiB, one active job/resource thread and two parallel slots. Heap sizes exclude native/Python memory. The slot budget must admit a task's actual weight; do not restore an older one-slot setting into this configuration.

| Host under SVLINK_HOME | Container path and purpose |
| --- | --- |
| local.yml, resources.yml | /data/local.yml, /data/resources.yml; server/resource configuration |
| state | /data/state; persistent H2 task metadata |
| uploads, results | /data/uploads, /data/results; submitted files, jobs, reports |
| private-demo, my-sources, enhancers-v1, genes-v1, catalogs | /data/...; originals/schemas, resource generations and catalogs |
| gene-locus-store | /data/gene-locus-store; stable shared source/index digest models |
| logs, tmp, cache | /data/...; application logs, temporary files, writable caches |
| downloads (create with browser/file manager) | /data/downloads; optional shared location for browser downloads |

Application code/JARs live at /app, annotation runtime at /app/runtime/annotation. All generated configuration/catalog/locus paths must use /data, never host /Users/... or /home/... paths. Do not mount data over /app or reuse Conda absolute-path configuration. The selected UID/GID must write the bind; if the write check fails, fix sharing/ownership of this new directory before continuing.

Default disk high/critical watermarks are 0.80/0.90. Check actual /data uploads/results capacity before submitting. If nearly full, free space or select a suitable disk. Only explicitly authorized isolated tiny-fixture QA may use recorded nondefault watermarks, with reason/capacity, changed existing svlink.limits keys, restart and actual task admission evidence. Do not copy a Conda QA override into Docker defaults.

### Verify the Three JARs in the Backend Image

Mount the `manifest.sha256` verified in section 1 as a read-only file. The following check compares all three JARs in the image with their `backend/libs/` entries in that manifest. Save the output. If a file is missing, unreadable or mismatched, check the source directory and local image tag before running the demo.

```bash
export SVLINK_RELEASE_MANIFEST="$SVLINK_SOURCE/manifest.sha256"
test -f "$SVLINK_RELEASE_MANIFEST" || { printf 'Missing manifest.sha256 in the extracted source root.\n'; exit 1; }
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never \
  --volume "$SVLINK_RELEASE_MANIFEST:/release.sha256:ro" backend python - <<'PY'
import hashlib, pathlib, re
expected = {}
for line in pathlib.Path("/release.sha256").read_text().splitlines():
    match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
    if match:
        key = match[2].removeprefix("./")
        assert key not in expected, "Duplicate manifest path"
        expected[key] = match[1].lower()
for name in ("SDFA5.0.jar", "ecc-alpha-5.1.jar", "ecc-alpha-5.1-web.jar"):
    key = "backend/libs/" + name
    assert key in expected, "Missing authoritative manifest entry: " + key
    with (pathlib.Path("/app") / key).open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    assert actual == expected[key], "Release checksum mismatch: " + key
    print("Verified release JAR:", key, actual)
PY
```

### Set the local web VCF record and length limits independently

After initialization and with the service stopped, edit `svlink.limits` in `$SVLINK_HOME/local.yml` (mounted as `/data/local.yml`). This file loads after `resources.yml`. The file created by init uses JSON (valid YAML). Edit the existing `limits` object under `svlink`, keeping JSON syntax and all other keys. The YAML below shows the key path and example values.

```yaml
svlink:
  limits:
    max-input-records: 100000
    max-sv-length-bp: 3000000000
```

The defaults are 50,000 data records and 1,000,000 bp. Each limit can be changed independently. An omitted setting uses its default; zero and negative values do not mean unlimited. This example covers the 89,520-record HG002 test input and sets a finite 3 Gb length ceiling. Upload validates the whole file. A task considers the first N data records, removes invalid coordinates, then applies the length limit, without filling vacancies from later rows. The invalid-coordinate check stays on and does not validate every endpoint against the assembly.

After starting or restarting, use the command below (substitute the configured port if changed) to confirm `maxInputRecords` and `maxSvLengthBp`. After a task finishes, use Input Summary or the task’s `input-filtering.json` to check `consideredRecords`, `skippedByRecordLimit`, `removedByInvalidInterval` and `removedByLength`.

```bash
curl -fsS http://127.0.0.1:8084/svlink/api/v1/system/config
```

## 4. Generate Demo Resources and Start

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_docker.py demo \
  > "$SVLINK_HOME/logs/docker-demo.log" 2>&1 || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import json, pathlib
home = pathlib.Path("/data")
verification = json.loads((home / "private-demo/verification.json").read_text())
assert verification["status"] == "PASSED", verification
print(json.dumps(verification, indent=2))
deployment = json.loads((home / "private-demo/deployment.json").read_text())
assert deployment["geneLocusRoot"] == "/data/gene-locus-store"
print((home / "resources.yml").read_text())
print((home / "local.yml").read_text())
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml up -d --no-build --pull never || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml ps
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml logs --tail=80 backend frontend
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py check || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend python - <<'PY'
import json, urllib.request
for path in ("/svlink/", "/svlink/api/v1/system/config"):
    with urllib.request.urlopen("http://frontend" + path, timeout=10) as response:
        data = response.read()
        if path.endswith("/config"):
            assert isinstance(json.loads(data), dict), "Expected API JSON"
        else:
            assert b"<html" in data.lower(), "Expected frontend HTML"
    print("Frontend proxy ready:", path)
PY
printf 'Browser URL: http://127.0.0.1:%s/svlink/submit/annotate\n' "$SVLINK_WEB_PORT"
printf 'Host upload file: %s/private-demo/sources/input.vcf\n' "$SVLINK_HOME"
```

If a check immediately follows container startup, allow the healthchecks to finish and repeat the check; inspect logs instead of treating a transient error as success. demo generates sources/schemas, SVLink Format files, provenance, audit commands/logs, catalog and complete gene models under /data, using /app/runtime/annotation and the stable /data/gene-locus-store. Expect verification status PASSED. It backs up resources.yml before selecting the seven-resource catalog. This verifies the native fixture/Java pipeline, not HTTP or task/export acceptance.

The demo output directory refuses overwrite, including failed partial output. Preserve logs/output; diagnose before choosing a fresh home or new advanced build generation. init preserves existing configuration; rerunning it is not a repair/reset. Run demo only while services are stopped. The image uses CMD for serve, so the explicit python /app/env/local_docker.py ACTION in Compose run replaces serve; it is not an ENTRYPOINT argument. For a failed demo, use the fresh retry procedure below rather than deleting or renaming its files to bypass the guard.

If a non-root process reports a write error under `/app/.cache`, check that the local image came from this build. The bundled builder runs Java in the writable resource output directory. The jshell option `-J-Duser.home=/data` keeps preferences on the writable mount. Leave `/app` permissions and the non-root user in place.

### Retry a Failed Demo

Keep the failed home unchanged, including private-demo/commands.json and logs. The helper's demo output path is fixed relative to its home, so use a fresh home for a new complete attempt. The example below also selects fresh project/tag/port; replace values if already used. It assumes no services from the failed attempt need stopping; if services exist, wait for jobs/exports and stop the old project before changing variables.

```bash
export SVLINK_FAILED_HOME="$SVLINK_HOME"
export SVLINK_HOME="$HOME/SVLink-Docker-data-1.0.4-retry"
export SVLINK_PROJECT=svlink-local-retry
export SVLINK_WEB_TAG=1.0.4-retry
export SVLINK_WEB_PORT=8086
test ! -e "$SVLINK_HOME" || { printf 'Choose another unused retry home.\n'; exit 1; }
umask 077
mkdir -p "$SVLINK_HOME/logs"
printf 'Failed evidence retained: %s\nNew home: %s\n' "$SVLINK_FAILED_HOME" "$SVLINK_HOME"
```

From `$SVLINK_SOURCE`, repeat the local build, image checks, init, doctor and manifest verification in section 3 with these variables. Then run demo, up and check from section 4. Keep both sets of logs. Let init generate new local.yml and resources.yml in the new home because the old files contain paths and settings from the previous attempt.

Open the printed host URL. Nginx publishes only 127.0.0.1; backend port 8080 stays on the Compose network. Backend JSON check and frontend/proxy checks establish readiness only. In the browser confirm seven available resources. Use logs for errors; H2 needs no PostgreSQL/Redis/password bootstrap. The file chooser uses the printed host input path, not /data and not a literal shell variable.

## 5. Accept Tasks, Details and Exports

Upload `"$SVLINK_HOME/private-demo/sources/input.vcf"` using its actual printed absolute host path. Choose GRCh38, all seven synthetic resources, and leave additional thresholds off. Save this task as A; keep its Task ID private.

The web form accepts `.vcf`, `.vcf.gz`, `.vcf.bgz` and uncompressed `.bed`. VCF sample columns are discarded; genotypes are not analyzed. A supported single-ALT breakend is queried at its parsed breakpoint endpoint(s), as separate point sub-events under one input SV. These are coordinate matches, not a reconstructed interval between chromosomes or evidence of a resolved rearrangement. Multi-ALT VCF records are rejected; caller-specific translocation encodings may require the matching caller profile.

Expected fixture results, not a claim that this Docker run passed: three inputs, two annotated inputs. POSITIVE_DEL and TYPE_MISMATCH_DUP are chr1:120-180; NEGATIVE_DEL is chr1:10000-10060 and has zero associations.

| Resource | Relations per positive input | Detail to check |
| --- | ---: | --- |
| private_interval | 1 | PRIVATE_INTERVAL 100-200; inclusive overlap 61 bp |
| private_known_sv | 2 | Both reference DEL and DUP before type filtering |
| private_clinical | 1 | Synthetic CLNSIG/CLNDN; no clinical conclusion |
| private_regulatory | 1 | synthetic_tissue and target PRIVATE_G1 |
| private_point | 1 | Position 150; 1 bp; measurement 1E-400 text |
| private_conservation | 2 | Original scores 0.2 and 0.8, no weighted website summary |
| private_gene | 4 | PRIVATE_G1/PRIVATE_T1; second exon 250-300 |

Inspect each Resource execution status, Input Summary, reference details, original attributes and Genome locus. COMPLETED_WITH_ERRORS requires investigation; a missing/failed resource is not a valid zero-hit control. Same-contig inclusive overlap is max(0, min(end1,end2)-max(start1,start2)+1); different contigs have zero overlap. Plain intervals have no transcript diagram.

Submit the same VCF with Require type match enabled and minimum reciprocal overlap 0.5. In input order expect known-SV retained counts 1,1,0 and clinical 1,0,0; other resources unchanged. BED inputs have UNKNOWN type, so use VCF for this filter acceptance.

Download selected-attribute TSV.gz in Variant explorer. Generate HTML, download its ZIP, extract the whole archive and open index.html with neighboring files. Check table rows/attributes/filter scope and the gene model in the extracted report; archive integrity alone is insufficient. Export permission/budgets may reject an export despite successful annotation.

To check archives without host Python, use the browser/file manager to create `"$SVLINK_HOME/downloads"` and save the actual downloaded files there as your-table.tsv.gz and your-report.zip, then:

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend python - <<'PY'
import csv, gzip, pathlib, zipfile
with gzip.open("/data/downloads/your-table.tsv.gz", "rt") as stream:
    rows = list(csv.reader(stream, delimiter="\t"))
assert len(rows) > 1
print("Header:", rows[0], "data rows:", len(rows) - 1)
with zipfile.ZipFile("/data/downloads/your-report.zip") as archive:
    assert archive.testzip() is None
    assert any(pathlib.PurePosixPath(name).name == "index.html" for name in archive.namelist())
    print("Archive entries:", len(archive.namelist()))
PY
```

Record actual task outcomes, details and downloaded filenames. HTTP health alone does not establish task admission, correct results or complete exports.

## 6. Prepare Real Resources

All selected resources need the actual same assembly and authoritative contig dictionary, preferably from one reference FASTA .fai. The demo declares only chr1: do not mix its dictionary into full-genome data. Aliases only rename chromosomes; assembly selection does not perform liftover. Use UTF-8, literal tabs, explicit coordinate/missing conventions and real source permissions. Keep provider/release/date/URL when supplied, checksum, raw original, schema and normalization provenance.

The table below describes source files used to build private reference resources, not query files uploaded for annotation. In particular, the `sv_event` converter's BND/TRA restriction does not describe the web input handling in section 5.

| Source | Route and scientific limit |
| --- | --- |
| BED | interval; no header; 0-based half-open converted by start+1 |
| Regulatory/dosage TSV | interval with explicit header/column mapping; overlaps and attributes |
| Known/clinical SV VCF | sv_event; eight sites-only columns, one ALT, DEL/DUP/INV/CNV/INS; no BND/TRA/multi-ALT |
| Point/association TSV | Map start=end to one position; preserve duplicates and text values; no new GWAS/allele equivalence |
| Coordinate score TSV | Point/interval attributes; no weighted conservation or pathogenicity algorithm |
| Complete GTF | gene_feature with gene/transcript/exon/CDS hierarchy, child IDs, strand/containment; BED genes do not create transcripts |
| Existing SVLink Format | Only a release/schema-compatible validated bundle; not arbitrary renamed input |
| BigWig conservation, coordinate-free lookup, dbNSFP | Separate specialized pipelines; not established by this website exercise |

Native fields types are string/integer/decimal/boolean. Exact scientific values/IDs should use string, e.g. `"fields":{"pValue":"string"}`. Native private TSV decimal accepts only finite values passing Decimal(str(float(value))) == Decimal(value): 0.2 is accepted, decimal 1E-400 rejected, string 1E-400 retained. This is not exact binary representation or formatting retention. Missing attributes become dot, with original tokens retained in source/original record data, distinct from zero. Older affected SVLink Format files are not repaired by rebuilding the image: regenerate from source/schema into new coordinate/output/catalog, verify details/exports, retain old task dependencies. The separate registry converter is outside this correction.

The optional manager's standard TSV uses a different contig/startPos/endPosition/ID contract and fieldTypes string/int32/int64/float64. Do not treat BED/VCF/GTF as that TSV. GFF requires a separately validated normalizer. Unknown contigs and real permissions must be reconciled explicitly; labels do not install algorithms.

## 7. Build and Install Two Custom Resources

Finish task A and its gene/detail/export checks first. Wait for jobs/exports to finish, then stop the project:

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml stop
```

The following exercise copies synthetic regulatory and complete gene sources/schema and changes their IDs. For real sources edit the copied host files under `"$SVLINK_HOME/my-sources"` with your editor before builds: actual assembly/dictionary/aliases, column mappings, labels, new coordinate and permission. The commands below deliberately retain synthetic chr1 data and permission.

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import json, pathlib, shutil
home = pathlib.Path("/data")
sources = home / "my-sources"
sources.mkdir(mode=0o700, exist_ok=False)
for old, new, suffix, resource_id, label in [
    ("regulatory", "enhancers", "tsv", "my-enhancers", "My synthetic enhancers"),
    ("gene", "genes", "gtf", "my-genes", "My synthetic genes")]:
    shutil.copy2(home / "private-demo/sources" / (old + "." + suffix), sources / (new + "." + suffix))
    schema = json.loads((home / "private-demo/sources" / (old + ".schema.json")).read_text())
    schema.update(id=resource_id, coordinate="local:" + resource_id + ":v1", label=label)
    with (sources / (new + ".schema.json")).open("x") as stream:
        json.dump(schema, stream, indent=2)
print("Copied sources/schema under host SVLINK_HOME/my-sources")
PY
```

Pause here. For the unchanged synthetic exercise, proceed to the next block. For real resources, open the printed host my-sources directory in your editor now and replace the two sources and schema values before building. Verify the actual assembly/full reference dictionary/aliases, source mappings and fields, permission, resource IDs and new version coordinates. Retain original sources separately. Recalculate positive/negative expectations for your data; the synthetic counts below no longer apply after substitution. Save the edited files, then run:

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_site_private_resources.py build \
  --source /data/my-sources/enhancers.tsv --schema /data/my-sources/enhancers.schema.json \
  --category regulatory --output /data/enhancers-v1 \
  --runtime /app/runtime/annotation --locus-store /data/gene-locus-store || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_site_private_resources.py build \
  --source /data/my-sources/genes.gtf --schema /data/my-sources/genes.schema.json \
  --category gene --output /data/genes-v1 \
  --runtime /app/runtime/annotation --locus-store /data/gene-locus-store || exit 1
```

For the other five examples use /data/private-demo/sources/interval.bed plus interval.schema.json (category interval), known_sv.vcf/schema (known_sv), clinical.vcf/schema (clinical), point.tsv/schema (point), conservation.tsv/schema (conservation). The full schema filenames are known_sv.schema.json, clinical.schema.json, point.schema.json and conservation.schema.json. known_sv requires sv_event; clinical events use known_sv storage for type filters. Points/scores display as Other with evidenceFamily retained.

One build creates one catalog. The next complete advanced composition installs exactly two choices, replacing the seven demo choices, without deleting old generations. It checks ID, assembly/dictionary/aliases, SVLink Format hashes, containing resource paths and both historical/custom gene references. All locus generations stay in /data/gene-locus-store; switching that global root breaks historical model reachability even if old directories remain.

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import hashlib, json, pathlib
from tools.result_export.gene_locus_store import LocusReader
home = pathlib.Path("/data")
store = home / "gene-locus-store"
target = home / "catalogs/custom-v1.json"
assert not target.exists(), "Choose a new catalog generation"
combined, ids, identity = [], set(), None
for generation in ("enhancers-v1", "genes-v1"):
    folder = home / generation
    deployment = json.loads((folder / "deployment.json").read_text())
    assert pathlib.Path(deployment["geneLocusRoot"]).resolve() == store
    root = pathlib.Path(deployment["resourceRoot"]).resolve()
    catalog = json.loads(pathlib.Path(deployment["catalog"]).read_text())
    assert len(catalog) == 1
    for row in catalog:
        entry = dict(row)
        assert entry["id"] not in ids
        ids.add(entry["id"])
        ecc = (root / entry["path"]).resolve(strict=True)
        assert ecc.is_relative_to(root) and ecc.is_relative_to(home)
        schema = json.loads((ecc.parent / "schema.json").read_text())
        current = (schema["assembly"], schema["contigs"], schema.get("aliases", {}))
        if identity is None:
            identity = current
        assert identity == current
        assert entry["assembly"] == schema["assembly"] and entry["available"] is True
        provenance = json.loads((ecc.parent / "provenance.json").read_text())
        digest = hashlib.sha256()
        with ecc.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        assert digest.hexdigest() == provenance["eccSha256"], "SVLink Format checksum mismatch"
        if entry["category"] == "gene":
            demo_catalog = json.loads((home / "private-demo/catalog.json").read_text())
            demo_gene = next(row for row in demo_catalog if row["id"] == "private_gene")
            assert entry["geneModelSchema"] == demo_gene["geneModelSchema"], "Gene model schema mismatch"
        entry["path"] = str(ecc.relative_to(home))
        combined.append(entry)
assert ids == {"my-enhancers", "my-genes"}
for generation, resource_id in [("private-demo", "private_gene"), ("genes-v1", "my-genes")]:
    reference = json.loads((home / generation / "resources" / resource_id / "locus-reference.json").read_text())
    with LocusReader(store, reference) as reader:
        assert reader.get("PRIVATE_G1", chrom="chr1"), "Historical/custom model missing"
    print("Reachable source/index:", reference["sourceSha256"], reference["indexSha256"])
target.parent.mkdir(exist_ok=True)
with target.open("x") as stream:
    json.dump(combined, stream, indent=2)
config = home / "resources.yml"
with (home / "resources.before-custom-v1.yml").open("x") as stream:
    stream.write(config.read_text())
value = {"svlink": {"gene-locus-root": str(store)},
         "sdfa": {"annotation-resource-root": str(home), "annotation-catalog": str(target),
                  "local-repository": "", "public-resource-packages": "", "dbnsfp-context-ecc": "", "dbnsfp-context-ecc-grch37": ""}}
config.write_text(json.dumps(value, indent=2) + "\n")
print("Installed catalog:", target, "stable locus root:", store)
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml up -d --no-build --pull never || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py check || exit 1
```

Confirm choices my-enhancers and my-genes. Upload the original host input.vcf, select both, no extra thresholds. Save new task B. Expect each positive to have one enhancer relation (61 bp; synthetic_tissue/PRIVATE_G1) and four gene relations; negative input zero for both. Check PRIVATE_G1/PRIVATE_T1 and second exon 250-300, reference attributes and new TSV/HTML exports. Compute different expected results independently after replacing sources.

Under this custom configuration reopen A's gene model and regenerate A's HTML now; a ZIP prepared before the switch does not test current reachability. Check B too. After idle stop/up repeat A/B details and fresh HTML generation. Restore demo selection with:

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml stop
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
from pathlib import Path
home = Path("/data")
(home / "resources.yml").write_text((home / "resources.before-custom-v1.yml").read_text())
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml up -d --no-build --pull never
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py check
```

Confirm seven demo choices, then repeat A/B historical details and newly generated HTML under that configuration. This tests persistence across selection changes; do not claim success until both remain readable/exportable.

For updates use a new coordinate (e.g. local:my-enhancers:v2), new output and catalog generation; adapt the script paths. Outputs refuse overwrite but ordinary SVLink Format does not enforce coordinate uniqueness across directories. Preserve all referenced SVLink Format/schema/provenance/runtime and stable source/index model generations. Registry digest guarantees are separate. Never delete models merely because they are no longer selected.

If an earlier pasted build block produced enhancers-v1 but never ran the genes-v1 command, retain the successful enhancer generation and its audit logs. Run only the missing gene build with the corrected noninteractive command, then resume catalog validation; rerunning the whole block would correctly refuse the existing enhancer output. Confirm both build exit statuses and both deployment.json files before switching the catalog. This practical stdin failure is separate from an SVLink Format/schema failure and requires no backend product change.

## 8. Restart, Backup and Troubleshoot

Restore the exact source/home/UID/GID/port/tag variables in each shell and use the same Compose project. Normal idle shutdown uses stop; startup uses up -d --no-build --pull never, then ps/logs/check as above. Closing the browser does not stop jobs. Wait for important tasks/exports before stopping; interrupted-job recovery is not established by an idle restart.

A normal down removes project containers/network while retaining this host bind, but stop is sufficient for routine use. Do not delete the data home, use down -v as cleanup, prune unrelated Docker assets or replace the home with an empty directory. Back up while stopped: full bind home including H2, tasks, raw sources/schemas, catalogs, shared locus store and resource generations; also preserve source revision, image IDs/tags, JAR manifest and build/dependency evidence. Task folders alone omit shared references. New tasks are retained for 15 days and prepared exports for 2 hours by default; save important exports before expiry.

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml ps
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml logs --tail=100 backend frontend
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py doctor
```

| Symptom | Action |
| --- | --- |
| Daemon unavailable/empty server fields | Start/fix your Docker runtime, repeat server checks; client presence is insufficient |
| Missing SDFA_DB_PASSWORD | You selected production Compose; use the explicit local -f file |
| Build/TLS/download fails | Preserve log and verify source/JAR/network/approved trust; do not disable TLS |
| Bind permission error | Check new home ownership/sharing and UID/GID; image chown cannot repair host bind |
| Port in use | Choose a free SVLINK_WEB_PORT before up; restart project with matching origin |
| Healthy page but task fails | Inspect per-resource logs, disk/queue/admission and actual task result |
| Catalog absent | Use container /data paths, stable store, available entries and no conflicting local.yml overrides |
| Historical gene unavailable | Verify all referenced source/index generations remain under /data/gene-locus-store |
| Memory/OOM | Inspect container state/logs; reduce input/concurrency and budget Docker VM/native/Python memory |
| Disk/watermark rejection | Check /data filesystem and svlink.limits existing keys; defaults remain 0.80/0.90 |
| Export missing/denied | Check real permission/budget, fresh generation, gzip/ZIP contents and browser download |

local.yml loads after resources.yml and can override its paths. After editing existing keys while stopped, restart backend; appending duplicate YAML sections is unsafe. Image replacement alone does not rewrite preserved config. Keep private logs/Task IDs confidential.

## 9. Advanced Scope and Evidence

Optional website registry annotation requires the [CLI](README.en.md) and [manager](annotation_resources_manage/README.md) workflow for import, verification, activation and linkage, an exact digest allowlist and a separately supplied matching `backend/libs/annotate-ecc.jar`. Enabling package mode replaces ordinary SVLink Format selection.

This release rejects new annotation jobs that include dbNSFP. Keep this resource disabled and its paths empty. Historical conversion utilities are for maintenance only and are not part of website setup.

Record the platform, image IDs, resource preparation logs, seven-resource tasks, filters, details, downloads, A/B history, idle restart and restoration. Verify tasks and exports on the Docker installation itself, even if the Conda installation passed.

### Network Recovery

If downloading a base image or dependency fails, preserve `docker-build.log` and check the Docker and package manager proxy and CA settings. Keep TLS verification enabled. Retry the local build from `$SVLINK_SOURCE` with the section 2 variables. On success, resume at `docker image inspect` in section 3, then initialize data, run doctor and verify the JARs.

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml build backend frontend \
  > "$SVLINK_HOME/logs/docker-build-retry.log" 2>&1 || exit 1
```

