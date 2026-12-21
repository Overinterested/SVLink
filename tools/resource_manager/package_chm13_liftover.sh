#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUTPUT="${1:-$REPO/data/resource-management/svlink-chm13-liftover-20261107.tar.gz}"
"${PYTHON_BIN:-python3}" - "$HERE" "$REPO" "$OUTPUT" <<'PY'
import hashlib,json,sys,tarfile,tempfile,shutil
from pathlib import Path
here,repo,output=map(Path,sys.argv[1:])
if output.exists() or Path(str(output)+'.sha256').exists():
    raise SystemExit('Archive/checksum exists; choose a new name: '+str(output))
names=['chm13_resources.sh','chm13_liftover.py','lift_interval_resource.py','LiftIntervalEcc.java',
       'EccSortIntervals.java','AuditResourceEcc.java','InventoryEccInfo.java','assembly_runtime.py',
       'collection_pipeline.py','plan_active_resources.py','render_resource_snapshot.py',
       'resource_inventory.py','resource_guidance.py','record_operation.py','resource-plan.tsv',
       'collection-manifest.json','inventory.html','inventory.css','inventory.js','icons.json','ICONS-LICENSE.txt',
       'test_chm13_liftover.py','CHM13-LIFTOVER.md']
output.parent.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as temp:
    stage=Path(temp)
    for name in names:
        shutil.copy2(here/name,stage/name)
    shutil.copy2(repo/'tools/annotation/SortedIntervalEccBuilder.java',stage/'SortedIntervalEccBuilder.java')
    shutil.copy2(repo/'tools/annotation/runtime-src/EccCoordinateIndex.java',stage/'EccCoordinateIndex.java')
    evidence=repo/'data/resource-management/chm13-link-checks-20261107/links.json'
    if evidence.exists():shutil.copy2(evidence,stage/'dependency-link-checks.json')
    files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in stage.iterdir()}
    (stage/'bundle-manifest.json').write_text(json.dumps(dict(schema='svlink-chm13-tools/v1',files=files),indent=2)+'\n')
    partial=Path(str(output)+'.partial')
    with tarfile.open(partial,'w:gz') as archive:
        for p in sorted(stage.iterdir()):archive.add(p,arcname=p.name)
    partial.replace(output)
digest=hashlib.sha256(output.read_bytes()).hexdigest()
Path(str(output)+'.sha256').write_text(digest+'  '+output.name+'\n')
print('[PACKAGED] '+str(output))
print('[SHA256] '+digest)
PY
