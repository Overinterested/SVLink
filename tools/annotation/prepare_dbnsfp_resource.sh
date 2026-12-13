#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C

# dbNSFP is an allele keyed SNV resource, not a generic interval ECC.
if [[ $# -lt 2 || $# -gt 4 ]]; then
  echo 'Usage: prepare_dbnsfp_resource.sh INPUT.dbNSFP.gz OUTPUT_DIR [RELEASE] [SOURCE_URL]' >&2
  exit 2
fi
INPUT="$1"
OUTPUT="$2"
RELEASE="${3:-5.4a}"
SOURCE_URL="${4:-https://www.gersteinlab.org/dbNSFP/}"
ROOT="$(cd "$(dirname "$0")" && pwd)"
[[ -s "$INPUT" ]] || { echo "Missing or empty dbNSFP input: $INPUT" >&2; exit 1; }
for tool in python3 gzip; do command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }; done

# This reads only the header. The normalizer then streams the complete file.
HEADER="$(python3 - "$INPUT" <<'PY'
import gzip, sys
with gzip.open(sys.argv[1], 'rt', encoding='utf-8', errors='replace') as stream:
    for line in stream:
        if line.startswith(('#chr\t', '#chrom\t', '#chromosome\t')):
            print(line.rstrip('\r\n'))
            break
PY
)"
[[ -n "$HEADER" ]] || { echo 'Could not read a dbNSFP header' >&2; exit 1; }
read -r CHROM POS REF ALT < <(python3 - "$HEADER" <<'PY'
import sys
header = sys.argv[1].lstrip('#').rstrip('\r\n').split('\t')
def choose(candidates):
    for name in candidates:
        if name in header:
            return name
    return ''
chrom = choose(['hg38_chr', 'chr', 'chrom', 'chromosome', 'hg38_chrom'])
pos = choose(['hg38_pos(1-based)', 'pos(1-based)', 'hg38_pos', 'pos'])
ref = choose(['ref', 'reference', 'ref_allele'])
alt = choose(['alt', 'alternate', 'alt_allele'])
if not all((chrom, pos, ref, alt)):
    raise SystemExit('Cannot identify dbNSFP columns. Header columns: ' + ','.join(header[:80]))
print(chrom, pos, ref, alt)
PY
)
echo "[dbNSFP] columns chrom=$CHROM pos=$POS ref=$REF alt=$ALT"

bash "$ROOT/prepare_snv_resource.sh" "$INPUT" "$OUTPUT" GRCh38 "$RELEASE" \
  "$CHROM" "$POS" "$SOURCE_URL"

python3 - "$OUTPUT/manifest.json" "$INPUT" "$CHROM" "$POS" "$REF" "$ALT" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
manifest = json.loads(path.read_text())
manifest['resourceId'] = 'dbnsfp'
manifest['inputFile'] = sys.argv[2]
manifest['inputColumns'] = {'chrom': sys.argv[3], 'pos': sys.argv[4], 'ref': sys.argv[5], 'alt': sys.argv[6]}
manifest['engine'] = 'BGZF+Tabix/CSI exact SNV allele lookup'
manifest['ecc'] = False
manifest['licenseStatus'] = 'review_required'
path.write_text(json.dumps(manifest, indent=2) + '\n')
PY
echo "dbNSFP indexed resource ready: $OUTPUT/manifest.json"
