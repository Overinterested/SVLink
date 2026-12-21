#!/usr/bin/env bash
set -euo pipefail
ROOT="${1:-/srv/svlink/resources}"
RUNTIME="$(cd "$(dirname "$0")/runtime" && pwd)"
OUT="$ROOT/management/cn405-locus-json-fix-$(date -u +%Y%m%dT%H%M%SZ)-$$"
if [[ "${2:-}" == --verify-only ]]; then
OUT="${3:?Pass the completed benchmark directory}"
else
mkdir -p "$OUT"
printf '%s\n' "$OUT" > "$ROOT/management/latest-locus-json-fix.txt"
CP="$RUNTIME/annotate-ecc-svlink.jar:$RUNTIME/SDFA5.0.jar:$RUNTIME/ecc-alpha-5.1.jar"
/usr/bin/time -v -o "$OUT/time.txt" "$HOME/bin/java17" -Xmx20g -XX:ActiveProcessorCount=4 \
  "-Decc.cache=$OUT/ecc-cache" -cp "$CP" edu.sysu.pmglab.sdfa.command.AnnotateEccProgram \
  --input "$ROOT/script/coordinate-index-20261030/annotation-input-truncated.vcf" \
  --output "$OUT/task" --catalog "$ROOT/script/coordinate-index-20261030/server-cn405-catalog.json" \
  --resource-root "$ROOT" --assembly GRCh38 --resources gene,refseq --threads 4 --query-plan auto \
  --require-type-match --min-overlap-bp 1 --min-input-fraction 0.2 --min-reference-fraction 0.2 \
  --min-reciprocal-overlap 0.0 > "$OUT/stdout.log" 2> "$OUT/stderr.log"
fi
python3 - "$ROOT" "$OUT" <<'PY'
import gzip, hashlib, json, re, sys
from pathlib import Path
root, out = map(Path, sys.argv[1:])
old = root / 'management/cn405-resource-workers-20261030T153500Z-4138/workers-4/task'
def digest(path):
    h = hashlib.sha256()
    with gzip.open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()
runs = [r for r in json.loads((out / 'task/resource-runs.json').read_text()) if r['id'] in ('gene', 'refseq')]
assert {r['id'] for r in runs} == {'gene', 'refseq'}
for run in runs:
    assert run['status'] == 'SUCCEEDED', run
    assert run['locusFeatureCount'] > 0 and run['matchedGeneCount'] > 0, run
    rid = run['id']
    assert digest(old / 'raw' / rid / 'hits.tsv.gz') == digest(out / 'task' / run['hitsFile']), rid
    count = 0
    features = {}
    sample_gene, sample = None, []
    with (out / 'task' / run['locusInputFile']).open() as f:
        for line in f:
            c = line.rstrip('\n').split('\t')
            assert len(c) == 9 and int(c[3]) <= int(c[4]), c
            assert c[0].startswith('chr'), c[0]
            features[c[2]] = features.get(c[2], 0) + 1
            if sample_gene is None:
                sample_gene = re.search(r'gene_id "([^"]+)"', c[8]).group(1)
            if 'gene_id "' + sample_gene + '"' in c[8]:
                sample.append(line)
            count += 1
    assert count == run['locusFeatureCount'], rid
    assert features.get('exon', 0) > 0 and features.get('CDS', 0) > 0, features
    run['validatedLocusFeatures'] = features
    run['hitsUnchanged'] = True
    (out / (rid + '.sample.gtf')).write_text(''.join(sample))
result = dict(status='PASSED', scope='CN405 49971 sites; GENCODE/RefSeq only; four resource workers',
              resources=runs, time=(out / 'time.txt').read_text())
(out / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
print('[PASSED] ' + str(out), flush=True)
PY
