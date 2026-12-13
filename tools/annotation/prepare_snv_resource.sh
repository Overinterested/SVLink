#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 7 ]]; then
  echo 'Usage: prepare_snv_resource.sh INPUT.tsv[.gz] OUTPUT_DIR ASSEMBLY RELEASE CHROM_COLUMN POS_COLUMN SOURCE_URL' >&2
  echo 'Choose columns belonging to that assembly explicitly; no liftover is performed.' >&2
  exit 2
fi
INPUT="$1"; OUTPUT="$2"; ASSEMBLY="$3"; RELEASE="$4"; CHROM="$5"; POS="$6"; SOURCE="$7"
ROOT="$(cd "$(dirname "$0")" && pwd)"
for tool in python3 bgzip tabix sort head tail; do command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 2; }; done
[[ -f "$INPUT" ]] || { echo 'Source file does not exist' >&2; exit 2; }
[[ ! -e "$OUTPUT" ]] || { echo 'Output exists. Use a new release directory; immutable indexes are never overwritten.' >&2; exit 2; }
STAGE="$OUTPUT.building"
[[ ! -e "$STAGE" ]] || { echo "Unfinished build exists: $STAGE" >&2; exit 2; }
mkdir -p "$STAGE/sort-work"
python3 "$ROOT/snv_resource.py" normalize --input "$INPUT" --assembly "$ASSEMBLY" \
  --chrom-column "$CHROM" --pos-column "$POS" > "$STAGE/normalized.tsv" 2> "$STAGE/normalization.json"
SORT_ARGS=(-S "${SDFA_SORT_MEMORY:-4G}" -T "$STAGE/sort-work" -k1,1 -k2,2n)
if [[ "$(uname)" == Linux ]]; then SORT_ARGS+=(--parallel="${SDFA_INDEX_THREADS:-8}"); fi
{
  head -n 1 "$STAGE/normalized.tsv"
  tail -n +2 "$STAGE/normalized.tsv" | LC_ALL=C sort "${SORT_ARGS[@]}"
} | bgzip -@ "${SDFA_INDEX_THREADS:-8}" -c > "$STAGE/records.tsv.gz"
tabix -C -s 1 -b 2 -e 2 "$STAGE/records.tsv.gz"
python3 - "$STAGE" "$ASSEMBLY" "$RELEASE" "$SOURCE" "$INPUT" <<'PY'
import datetime, gzip, hashlib, json, pathlib, sys
root=pathlib.Path(sys.argv[1])
data=root/'records.tsv.gz'
digest=hashlib.sha256()
with data.open('rb') as stream:
    for chunk in iter(lambda:stream.read(1024*1024),b''): digest.update(chunk)
with gzip.open(data,'rt') as stream: columns=stream.readline().rstrip('\r\n').lstrip('#').split('\t')
manifest={'assembly':sys.argv[2],'release':sys.argv[3],'sourceUrl':sys.argv[4],
 'licenseStatus':'review_required','sourceFile':sys.argv[5],'file':data.name,
 'columns':columns,'coordinateSystem':'1-based-inclusive','sha256':digest.hexdigest(),
 'size':data.stat().st_size,'index':'records.tsv.gz.csi','engine':'BGZF+Tabix',
 'generatedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'normalization':json.loads((root/'normalization.json').read_text())}
(root/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
(root/'normalized.tsv').unlink()
(root/'sort-work').rmdir()
PY
mv "$STAGE" "$OUTPUT"
echo "Immutable SNV resource ready: $OUTPUT/manifest.json (license review remains required)"
