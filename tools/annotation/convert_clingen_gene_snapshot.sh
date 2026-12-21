#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INPUT="${CLINGEN_GENE_INPUT:-$ROOT/releases/2026-10-09/GRCh38/raw/dosage/clingen/ClinGen_gene_curation_list_GRCh38.tsv}"
REPORT="${CLINGEN_AUDIT_REPORT:-$ROOT/releases/2026-10-09/metadata/verification.json}"
ECC_JAR="${ECC_JAR:-$ROOT/runtime/ecc-alpha-5.1.jar}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
JAVA_BIN="${JAVA_BIN:-java}"
JAVAC_BIN="${JAVAC_BIN:-javac}"
RUN="$(date -u +%Y%m%dT%H%M%SZ)-$$"
for tool in "$PYTHON_BIN" "$JAVA_BIN" "$JAVAC_BIN" sort cp wc; do command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2; exit 1; }; done
for file in "$INPUT" "$REPORT" "$ECC_JAR" "$SCRIPT_DIR/priority_resource_normalizer.py" "$SCRIPT_DIR/normalize_annotation_resource.py" "$SCRIPT_DIR/rank_annotation_intervals.py" "$SCRIPT_DIR/SortedIntervalEccBuilder.java" "$SCRIPT_DIR/AddEccRangeOptions.java" "$SCRIPT_DIR/VerifyResourceEcc.java"; do
  [[ -s "$file" ]] || { echo "Required file missing: $file" >&2; exit 1; }
done

# Accept a changed file only as a new, separately named snapshot. It must still
# match the exact bytes in the user's audit; no failed checksum is bypassed.
SNAPSHOT="$("$PYTHON_BIN" - "$INPUT" "$REPORT" <<'PY'
import datetime,hashlib,json,sys
from pathlib import Path
source=Path(sys.argv[1]); report=json.loads(Path(sys.argv[2]).read_text())
entry=next((x for x in report['files'] if x['resourceId']=='clingen_gene' and Path(x['path']).resolve()==source.resolve()),None)
allowed=('CHECKSUM_VERIFIED','FORMAT_VERIFIED_NO_OFFICIAL_CHECKSUM')
if entry is None or (entry['status'] not in allowed and not (entry['status']=='FAILED' and entry.get('error','').startswith('LOCAL_BASELINE_CHANGED'))):
    raise SystemExit('Source must have passed format audit; only a baseline-change failure can be imported as a separate snapshot')
data=source.read_bytes()
if hashlib.sha256(data).hexdigest()!=entry.get('sha256'):
    raise SystemExit('Source changed after audit; re-inspect it before creating a snapshot')
lines=data.decode('utf-8').splitlines()
if not lines or lines[0]!='#ClinGen Gene Curation Results' or not any('Genomic Locations' in x and 'GRCh38' in x for x in lines[:12]):
    raise SystemExit('Not a ClinGen GRCh38 gene export')
date=datetime.datetime.strptime(lines[1].lstrip('#').strip(),'%d %b,%Y').date().isoformat()
print(date)
PY
)"
OUTPUT="$ROOT/releases/$SNAPSHOT/GRCh38/ecc-builds/$RUN/ClinGen_gene"
STAGE="$OUTPUT.building"
mkdir -p "$(dirname "$OUTPUT")"
mkdir "$STAGE"
trap 'echo "[FAILED] ClinGen snapshot. Partial output retained at $STAGE" >&2' ERR
mkdir "$STAGE/classes" "$STAGE/sort-work"
cp "$INPUT" "$STAGE/source.tsv"
echo "[snapshot] $SNAPSHOT (source export header date)"
echo "[output] $OUTPUT"
"$PYTHON_BIN" "$SCRIPT_DIR/priority_resource_normalizer.py" clingen --input "$STAGE/source.tsv" --output "$STAGE/normalized.tsv"
"$JAVAC_BIN" -source 8 -target 8 -cp "$ECC_JAR" -d "$STAGE/classes" \
  "$SCRIPT_DIR/SortedIntervalEccBuilder.java" "$SCRIPT_DIR/AddEccRangeOptions.java" "$SCRIPT_DIR/VerifyResourceEcc.java"
SORT_ARGS=(-S "${PRIORITY_SORT_MEMORY:-2G}" -T "$STAGE/sort-work" -t $'\t' -k1,1n -k2,2 -k3,3n -k4,4n -k5,5)
if [[ "$(uname)" == Linux ]]; then SORT_ARGS+=(--parallel="${ECC_THREADS:-2}"); fi
"$PYTHON_BIN" "$SCRIPT_DIR/rank_annotation_intervals.py" < "$STAGE/normalized.tsv" \
  | sort "${SORT_ARGS[@]}" \
  | "$JAVA_BIN" "-Xmx${PRIORITY_HEAP:-4g}" -cp "$STAGE/classes:$ECC_JAR" SortedIntervalEccBuilder \
    "$STAGE/ClinGen_gene.raw.ecc" ClinGen_gene "export-$SNAPSHOT" GRCh38
"$JAVA_BIN" "-Xmx${PRIORITY_HEAP:-4g}" -cp "$STAGE/classes:$ECC_JAR" AddEccRangeOptions \
  "$STAGE/ClinGen_gene.raw.ecc" "$STAGE/ClinGen_gene.ecc" 65536
"$JAVA_BIN" -Xmx2g -cp "$STAGE/classes:$ECC_JAR" VerifyResourceEcc \
  "$STAGE/ClinGen_gene.ecc" GRCh38 "$(wc -l < "$STAGE/normalized.tsv")"
"$PYTHON_BIN" - "$INPUT" "$REPORT" "$STAGE" "$SNAPSHOT" <<'PY'
import datetime,hashlib,json,sys
from pathlib import Path
source=Path(sys.argv[1]); report=json.loads(Path(sys.argv[2]).read_text()); stage=Path(sys.argv[3])
entry=next(x for x in report['files'] if x['resourceId']=='clingen_gene' and Path(x['path']).resolve()==source.resolve())
digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
expected=entry['sha256']
if digest(source)!=expected or digest(stage/'source.tsv')!=expected:
    raise ValueError('Source bytes changed during snapshot build')
fields=[x for x in (stage/'source.tsv').read_text().splitlines() if x.startswith('#')]
provenance=dict(resource='ClinGen_gene',assembly='GRCh38',exportHeaderDate=sys.argv[4],sourceHeader=fields[:6],
    sourcePath=str(source),sourceSha256=expected,originalAuditStatus=entry['status'],
    originalAuditGeneratedAt=report['generatedAt'],previousSha256=entry.get('previousSha256'),
    validation='Complete local TSV parsing plus equality to audited bytes; no official checksum verification',
    baseline='Original verification report and baseline retained unchanged',
    annotationScope='gene dosage curation intervals, not a transcript model',
    generatedAt=datetime.datetime.now(datetime.timezone.utc).isoformat())
(stage/'provenance.json').write_text(json.dumps(provenance,indent=2)+'\n')
PY
rmdir "$STAGE/sort-work"
[[ ! -e "$OUTPUT" ]] || { echo 'Output already exists' >&2; exit 1; }
mv "$STAGE" "$OUTPUT"
trap - ERR
echo "[SUCCEEDED] ClinGen_gene export-$SNAPSHOT: $OUTPUT"
