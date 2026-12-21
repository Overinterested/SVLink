#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RESOURCE_ROOT:-/srv/svlink/resources}"
INPUT="${DBNSFP_INPUT:-$ROOT/releases/2026-10-09/GRCh38/snv/dbnsfp/dbNSFP5.4a_grch38.gz}"
OUTPUT="${DBNSFP_OUTPUT:-$ROOT/releases/2026-10-09/GRCh38/snv/dbnsfp/ecc-builds/$(date -u +%Y%m%dT%H%M%SZ)-$$}"
ECC_JAR="${ECC_JAR:-$ROOT/runtime/ecc-alpha-5.1.jar}"
RELEASE="${DBNSFP_RELEASE:-5.4a}"
ASSEMBLY="${DBNSFP_ASSEMBLY:-GRCh38}"
THREADS="${DBNSFP_THREADS:-8}"
HEAP="${DBNSFP_HEAP:-8g}"
SORT_MEMORY="${DBNSFP_SORT_MEMORY:-4G}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
JAVA_BIN="${JAVA_BIN:-java}"
JAVAC_BIN="${JAVAC_BIN:-javac}"
SORT_BIN="${SORT_BIN:-sort}"

usage() {
  echo 'Usage: bash build_dbnsfp_ecc.sh [--input FILE] [--output DIR] [--ecc-jar FILE] [--assembly GRCh37|GRCh38]'
  echo 'Environment: DBNSFP_THREADS=8 DBNSFP_HEAP=8g DBNSFP_SORT_MEMORY=4G DBNSFP_RELEASE=5.4a'
  echo 'Creates grouped ECC + exact BGZF/CSI details. No gzip -t, raw file removal, or downloads.'
}
while (($#)); do
  case "$1" in
    --input|--output|--ecc-jar|--assembly)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      case "$1" in --input) INPUT="$2";; --output) OUTPUT="$2";; --ecc-jar) ECC_JAR="$2";; --assembly) ASSEMBLY="$2";; esac
      shift 2;;
    --help|-h) usage; exit 0;;
    *) usage; exit 2;;
  esac
done
[[ "$ASSEMBLY" == GRCh37 || "$ASSEMBLY" == GRCh38 ]] || { echo 'Unsupported assembly' >&2; exit 2; }
[[ "$THREADS" =~ ^[1-9][0-9]*$ ]] || { echo 'Invalid thread count' >&2; exit 2; }
for tool in "$PYTHON_BIN" "$JAVA_BIN" "$JAVAC_BIN" "$SORT_BIN" bgzip tabix; do
  command -v "$tool" >/dev/null || { echo "Missing dependency: $tool" >&2; exit 1; }
done
for file in "$INPUT" "$ECC_JAR" "$SCRIPT_DIR/dbnsfp_ecc_schema.py" "$SCRIPT_DIR/DbnsfpEccBuilder.java"; do
  [[ -s "$file" ]] || { echo "Missing/empty input: $file" >&2; exit 1; }
done
[[ "$OUTPUT" != / && ! -e "$OUTPUT" && ! -L "$OUTPUT" ]] || { echo 'Output already exists or is invalid; choose a new directory' >&2; exit 1; }
STAGE="$OUTPUT.building"
mkdir -p "$(dirname "$OUTPUT")"
# An exclusive directory creation also prevents two builds with this output.
mkdir "$STAGE" || { echo "Unfinished/running build exists: $STAGE" >&2; exit 1; }
trap 'echo "Build stopped. Partial output retained at $STAGE; final directory was not published." >&2' ERR
mkdir "$STAGE/classes"
if [[ -n "${DBNSFP_SORT_TMP:-}" ]]; then
  mkdir -p "$DBNSFP_SORT_TMP"
  SORT_WORK="$(mktemp -d "$DBNSFP_SORT_TMP/dbnsfp-sort.XXXXXX")"
else
  SORT_WORK="$STAGE/sort-work"
  mkdir "$SORT_WORK"
fi
echo "[input] $INPUT"
echo "[output] $OUTPUT"
echo "[limits] Java heap=$HEAP; sort buffer=$SORT_MEMORY; threads=$THREADS"
echo "[sort-work] $SORT_WORK"
"$JAVA_BIN" -version
"$JAVAC_BIN" -version

"$PYTHON_BIN" - "$INPUT" "$ECC_JAR" "$STAGE/source-snapshot.json" <<'PY'
import json,sys
from pathlib import Path
value={}
for key,name in zip(['input','eccJar'],sys.argv[1:3]):
    path=Path(name).resolve(); stat=path.stat()
    value[key]=dict(path=str(path),size=stat.st_size,mtimeNs=stat.st_mtime_ns,inode=stat.st_ino)
Path(sys.argv[3]).write_text(json.dumps(value,indent=2)+'\n')
PY

echo '[1/4] Compile grouped ECC converter'
"$JAVAC_BIN" -source 8 -target 8 -cp "$ECC_JAR" -d "$STAGE/classes" "$SCRIPT_DIR/DbnsfpEccBuilder.java"
SORT_ARGS=(-S "$SORT_MEMORY" -T "$SORT_WORK" -t $'\t' -k1,1n -k2,2 -k3,3n -k4,4 -k5,5 -k6,6n)
if [[ "$(uname)" == Linux ]]; then SORT_ARGS+=(--parallel="$THREADS"); fi

echo '[2/4] Stream source, externally sort, write grouped ECC and exact BGZF details'
"$PYTHON_BIN" "$SCRIPT_DIR/dbnsfp_ecc_schema.py" --input "$INPUT" --stage "$STAGE" --assembly "$ASSEMBLY" \
  | "$SORT_BIN" "${SORT_ARGS[@]}" \
  | "$JAVA_BIN" "-Xmx$HEAP" -cp "$STAGE/classes:$ECC_JAR" DbnsfpEccBuilder build "$STAGE" "$RELEASE" "$THREADS" "$ASSEMBLY"

echo '[3/4] Build CSI; read all ECC records, validate ordering/counts, generate ranges and test seeks'
tabix -C -s 1 -b 2 -e 2 "$STAGE/records.tsv.gz"
EXPECTED="$("$PYTHON_BIN" - "$STAGE/normalization.json" <<'PY'
import json,sys
with open(sys.argv[1]) as stream: print(json.load(stream)['outputRecords'])
PY
)"
"$JAVA_BIN" "-Xmx$HEAP" -cp "$STAGE/classes:$ECC_JAR" DbnsfpEccBuilder verify "$STAGE" "$EXPECTED" "$ASSEMBLY"
tabix -l "$STAGE/records.tsv.gz" > "$STAGE/contigs.txt"

echo '[4/4] Record schema, counts and SHA-256; publish the new directory'
"$PYTHON_BIN" - "$STAGE" "$RELEASE" "$ASSEMBLY" <<'PY'
import datetime,hashlib,json,sys
from pathlib import Path
root=Path(sys.argv[1]); snapshot=json.loads((root/'source-snapshot.json').read_text())
for item in snapshot.values():
    stat=Path(item['path']).stat()
    if (stat.st_size,stat.st_mtime_ns,stat.st_ino)!=(item['size'],item['mtimeNs'],item['inode']):
        raise ValueError('Input or runtime changed during conversion: '+item['path'])
normalization=json.loads((root/'normalization.json').read_text())
stats=json.loads((root/'ecc-stats.json').read_text())
if stats['records']!=normalization['outputRecords']: raise ValueError('ECC / source count mismatch')
if normalization['inputRecords']!=normalization['outputRecords']+normalization['missingPrimaryCoordinates']:
    raise ValueError('Source row accounting mismatch')
checksums={}
for name in ['dbNSFP.ecc','dbNSFP.ecc.ranges.tsv','records.tsv.gz','records.tsv.gz.csi','schema.json']:
    digest=hashlib.sha256()
    with (root/name).open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''): digest.update(block)
    checksums[name]=dict(sha256=digest.hexdigest(),bytes=(root/name).stat().st_size)
manifest=dict(resource='dbNSFP',release=sys.argv[2],assembly=sys.argv[3],schema='dbnsfp-grouped-v4',
              ecc='dbNSFP.ecc',ranges='dbNSFP.ecc.ranges.tsv',details='records.tsv.gz',index='records.tsv.gz.csi',
              licenseStatus='review_required',source=snapshot['input'],sourceChecksumVerification='not performed',
              eccRuntime=snapshot['eccJar'],normalization=normalization,eccStats=stats,
              precision='float16 projections are lossy; exact source text preserved in details',
              coordinateSystem='1-based-inclusive',files=checksums,
              generatedAt=datetime.datetime.now(datetime.timezone.utc).isoformat())
(root/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
with (root/'checksums.sha256').open('w') as out:
    for name,value in checksums.items(): out.write(value['sha256']+'  '+name+'\n')
PY
rmdir "$SORT_WORK"
[[ ! -e "$OUTPUT" && ! -L "$OUTPUT" ]] || { echo 'Output appeared during build; refusing to replace it' >&2; exit 1; }
mv "$STAGE" "$OUTPUT"
trap - ERR
echo "[SUCCEEDED] dbNSFP ECC + indexed details: $OUTPUT"
