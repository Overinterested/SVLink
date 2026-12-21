#!/usr/bin/env bash
# Build locally; transfer the resulting archive. Does not connect to a server.
set -euo pipefail
if [[ $# != 1 || "$1" == --help ]]; then
  echo 'Usage: bash package_gene_ecc_migration.sh /absolute/path/migration.tar.gz'
  exit 0
fi
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
export GENE_MIGRATION_TOOLS="$HERE"
"${PYTHON_BIN:-python3}" - "$1" <<'PY'
import hashlib, json, os, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path
tools=Path(os.environ['GENE_MIGRATION_TOOLS']);target=Path(sys.argv[1]).expanduser().absolute()
if target.exists() or Path(str(target)+'.sha256').exists():
    raise SystemExit('Refusing to overwrite an existing archive/checksum: '+str(target)+
                     '\nUse a new archive filename for the updated bundle. No existing files were changed.')
target.parent.mkdir(parents=True,exist_ok=True)
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda:stream.read(1024*1024),b''):h.update(data)
    return h.hexdigest()
with tempfile.TemporaryDirectory(prefix='.gene-migration-package-',dir=target.parent) as temp:
    stage=Path(temp);bundle=stage/'svlink-gene-rna-v2';bundle.mkdir()
    subprocess.run(['bash',str(tools/'build_svlink_annotation_runtime.sh'),str(bundle/'runtime')],check=True)
    classes=stage/'preflight-classes';classes.mkdir()
    subprocess.run([os.environ.get('JAVAC_BIN','javac'),'-source','8','-target','8','-cp',str(bundle/'runtime/*'),'-d',str(classes),str(tools/'GeneEccPreflight.java')],check=True)
    subprocess.run([os.environ.get('JAR_BIN','jar'),'cf',str(bundle/'runtime/gene-ecc-preflight.jar'),'-C',str(classes),'.'],check=True)
    for name in ['migrate_genome_annotation_resources.sh','convert_gene_feature_ecc.sh']:
        shutil.copy2(tools/name,bundle/name)
    shutil.copy2(tools/'GeneEccPreflight.java',bundle/'GeneEccPreflight.java')
    shutil.copy2(tools.parents[1]/'docs/gene-ecc-server-migration-20261027.md',bundle/'README.md')
    files={str(p.relative_to(bundle)):sha(p)for p in sorted(bundle.rglob('*'))if p.is_file()}
    (bundle/'bundle-manifest.json').write_text(json.dumps(dict(schema='svlink-gene-migration-bundle/v1',modelSchema='svevi-gene-rna/v2',files=files),indent=2)+'\n')
    archive=stage/'bundle.tar.gz'
    with tarfile.open(archive,'w:gz') as stream:stream.add(bundle,arcname=bundle.name)
    # A concurrent packager must not replace an already published archive.
    os.link(archive,target)
    with Path(str(target)+'.sha256').open('x') as checksum:checksum.write(sha(target)+'  '+target.name+'\n')
print('Archive: '+str(target));print('SHA256: '+str(target)+'.sha256')
PY
