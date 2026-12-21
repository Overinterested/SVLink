#!/usr/bin/env bash
set -euo pipefail
ROOT="${1:-/srv/svlink/resources}"
HERE="$(cd "$(dirname "$0")" && pwd)"
DEPLOY="$(cd "$HERE/../.." && pwd)"
PYTHON="${PYTHON_BIN:-$HOME/miniconda3/bin/python3}"
JAVA="${JAVA_BIN:-$HOME/bin/java17}"
OUT="$ROOT/management/cn405-shared-gene-locus-$(date -u +%Y%m%dT%H%M%SZ)-$$"
STORE="$ROOT/gene-locus-store"
mkdir -p "$OUT"
printf '%s\n' "$OUT" > "$ROOT/management/latest-shared-gene-locus.txt"
CATALOG="$ROOT/script/coordinate-index-20261030/server-cn405-catalog.json"
RUNTIME="$DEPLOY/runtime"
/usr/bin/time -v -o "$OUT/install-time.txt" "$PYTHON" "$HERE/install_gene_locus_indexes.py" \
  --catalog "$CATALOG" --resource-root "$ROOT" --store "$STORE" \
  --output-catalog "$OUT/catalog.json" --runtime "$RUNTIME" --java "$JAVA" --heap 2g --only gene,refseq
/usr/bin/time -v -o "$OUT/reuse-time.txt" "$PYTHON" "$HERE/install_gene_locus_indexes.py" \
  --catalog "$CATALOG" --resource-root "$ROOT" --store "$STORE" \
  --output-catalog "$OUT/reused-catalog.json" --runtime "$RUNTIME" --java "$JAVA" --heap 2g --only gene,refseq
/usr/bin/time -v -o "$OUT/annotation-time.txt" "$JAVA" -Xmx20g -XX:ActiveProcessorCount=4 \
  "-Decc.cache=$OUT/ecc-cache" -cp "$RUNTIME/annotate-ecc-svlink.jar:$RUNTIME/*" \
  edu.sysu.pmglab.sdfa.command.AnnotateEccProgram \
  --input "$ROOT/script/coordinate-index-20261030/annotation-input-truncated.vcf" \
  --output "$OUT/task" --catalog "$OUT/catalog.json" --resource-root "$ROOT" \
  --assembly GRCh38 --resources gene,refseq --threads 4 --query-plan auto \
  --require-type-match --min-overlap-bp 1 --min-input-fraction 0.2 --min-reference-fraction 0.2 \
  --min-reciprocal-overlap 0.0 > "$OUT/stdout.log" 2> "$OUT/stderr.log"
PYTHONPATH="$DEPLOY" "$PYTHON" - "$ROOT" "$OUT" "$STORE" <<'PY'
import gzip, hashlib, json, statistics, sys, time
from pathlib import Path
from tools.result_export.gene_locus_store import LocusReader
root,out,store=map(Path,sys.argv[1:])
baseline=root/'management/cn405-locus-json-fix-20261030T163155Z-5094/task'
def digest(path):
    h=hashlib.sha256()
    with gzip.open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
runs=[r for r in json.loads((out/'task/resource-runs.json').read_text()) if r['id'] in ('gene','refseq')]
assert {r['id'] for r in runs}=={'gene','refseq'}
assert not list((out/'task').rglob('*.gtf'))
queries={}
for run in runs:
    assert run['status']=='SUCCEEDED',run
    assert run['locusPreparation']=='shared_index_on_demand' and run['locusRecordsScanned']==0,run
    assert digest(baseline/'raw'/run['id']/'hits.tsv.gz')==digest(out/'task'/run['hitsFile']),run['id']
    ref=run['sharedGeneLocus']
    # Complete resource models include features outside the input SV's overlap.
    import sqlite3
    index=store/ref['sourceSha256']/ref['indexSha256']/'loci.sqlite'
    with sqlite3.connect(index.as_uri()+'?mode=ro',uri=True) as db:
        keys=db.execute('SELECT gene_id,chrom FROM models ORDER BY gene_id LIMIT 100').fetchall()
    times=[]
    for gene,chrom in keys:
        started=time.perf_counter()
        with LocusReader(store,ref) as reader:
            model=reader.get(gene,chrom)
        times.append((time.perf_counter()-started)*1000)
        assert model['geneId']==gene and 'selectedSv' not in model
    queries[run['id']]={'queries':len(times),'medianMilliseconds':statistics.median(times),
                       'p95Milliseconds':sorted(times)[int(.95*(len(times)-1))],
                       'maxMilliseconds':max(times),'scope':'local indexed reader; not HTTP or browser latency'}
    run['hitsUnchanged']=True
result={'status':'PASSED','scope':'CN405 49971 sites; GENCODE and RefSeq; four configured workers; 20g heap limit',
        'resources':runs,'queries':queries,'timings':{name:(out/(name+'-time.txt')).read_text() for name in ('install','reuse','annotation')}}
(out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
print('[PASSED] '+str(out),flush=True)
PY
