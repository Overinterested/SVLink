#!/usr/bin/env bash
# Download the complete ontology-annotated curated association table (not summary statistics).
set -Eeuo pipefail
if [[ $# -gt 0 ]]; then
  cat <<'HELP'
Usage: bash download_gwas_catalog.sh
  RESOURCE_ROOT=/srv/svlink/resources
  GWAS_RELEASE=2026-10-22          fixed official daily archive, YYYY-MM-DD
  PYTHON_BIN=python3
Output: $RESOURCE_ROOT/releases/$GWAS_RELEASE/GRCh38/raw/gwas_catalog/
Requires Python 3.9+ and curl. Existing verified downloads are reused.
HELP
  [[ "$1" == --help || "$1" == -h ]]; exit
fi
exec "${PYTHON_BIN:-python3}" - <<'PY'
import datetime, fcntl, hashlib, io, json, os, re, shutil, subprocess, zipfile
from pathlib import Path

release = os.environ.get('GWAS_RELEASE', '2026-10-22')
if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', release):
    raise SystemExit('GWAS_RELEASE must be YYYY-MM-DD')
datetime.date.fromisoformat(release)
root = Path(os.environ.get('RESOURCE_ROOT', '/srv/svlink/resources')).expanduser().resolve()
out = root/'releases'/release/'GRCh38/raw/gwas_catalog'
out.mkdir(parents=True, exist_ok=True)
lock = (out/'.download.lock').open('a')
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit('Another GWAS download is running')
name = 'gwas-catalog-associations_ontology-annotated-full.zip'
# Override is for mirrors/offline tests; production defaults to official HTTPS dated archive.
base = os.environ.get('GWAS_BASE_URL', 'https://ftp.ebi.ac.uk/pub/databases/gwas/releases').rstrip('/')
url = base+'/'+release.replace('-', '/')+'/'+name
archive, part, manifest = out/name, out/(name+'.part'), out/'manifest.json'
max_zip, max_tsv = 1024**3, 2*1024**3
required = {'CHR_ID','CHR_POS','SNPS','P-VALUE','DISEASE/TRAIT','MAPPED_TRAIT_URI','STUDY ACCESSION'}

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''):
            h.update(b)
    return h.hexdigest()

def inspect(path):
    if path.stat().st_size > max_zip:
        raise ValueError('ZIP exceeds 1 GiB safety bound')
    with zipfile.ZipFile(path) as z:
        entries = [e for e in z.infolist() if not e.is_dir()]
        if len(entries) != 1 or not entries[0].filename.endswith('.tsv'):
            raise ValueError('Expected exactly one TSV in the official ZIP')
        entry = entries[0]
        if entry.file_size > max_tsv:
            raise ValueError('Expanded TSV exceeds 2 GiB safety bound')
        with z.open(entry) as stream:
            text = io.TextIOWrapper(stream, encoding='utf-8-sig', newline='')
            header = text.readline(2*1024*1024).rstrip('\r\n').split('\t')
            if not required.issubset(header) or len(set(header)) != len(header):
                raise ValueError('Unexpected GWAS ontology TSV header')
            rows = 0
            # Catalog is unquoted TSV: preserve quotes in study and trait strings.
            for line in text:
                if len(line.encode('utf-8')) > 2*1024*1024:
                    raise ValueError('Source row exceeds 2 MiB')
                if len(line.rstrip('\r\n').split('\t')) != len(header):
                    raise ValueError('Malformed TSV at source row '+str(rows+1))
                rows += 1
            # Reading to EOF verifies ZIP CRC, including every excluded/unmapped row.
            if not rows:
                raise ValueError('Empty association table')
        return dict(sourceEntry=entry.filename, sourceTsvBytes=entry.file_size,
                    sourceRows=rows, fields=header, zipCrc32=format(entry.CRC, '08x'))

if manifest.exists():
    saved = json.loads(manifest.read_text())
    if saved['release'] != release or saved['sourceUrl'] != url or not archive.is_file():
        raise SystemExit('Existing manifest/source identity mismatch; use a new release directory')
    if digest(archive) != saved['sha256']:
        raise SystemExit('Existing ZIP changed: refusing to replace its SHA-256 baseline')
    checked = inspect(archive)
    if any(saved.get(k) != v for k,v in checked.items()):
        raise SystemExit('Existing ZIP content differs from manifest')
    print('[VERIFIED_EXISTING]', archive)
else:
    # Recover a fully downloaded ZIP after interruption before manifest publication.
    identity = out/'download-source.json'
    intended = dict(release=release, sourceUrl=url)
    if identity.exists() and json.loads(identity.read_text()) != intended:
        raise SystemExit('Unpublished download belongs to another source')
    if not archive.exists():
        identity.write_text(json.dumps(intended, indent=2)+'\n')
        if shutil.disk_usage(out).free < 2*1024**3:
            raise SystemExit('Need at least 2 GiB free disk for download/validation')
        print('[DOWNLOAD]', url, flush=True)
        subprocess.run(['curl','--fail','--location','--retry','5','--retry-delay','5',
                        '--connect-timeout','30','--speed-limit','1024','--speed-time','180',
                        '--max-filesize',str(max_zip),'--continue-at','-',
                        '--output',str(part),url], check=True)
        checked = inspect(part)
        part.rename(archive)
    else:
        checked = inspect(archive)
    saved = dict(resource='GWAS_Catalog', scope='all curated ontology-annotated associations; no study summary statistics',
                 release=release, assembly='GRCh38', coordinateSystem='1-based-inclusive',
                 assemblyDocumentation='https://www.ebi.ac.uk/gwas/docs/faq',
                 sourceUrl=url, sourceFile=name, sha256=digest(archive), zipBytes=archive.stat().st_size,
                 verification='HTTPS download, full ZIP CRC and TSV structure; SHA-256 is local baseline, not publisher checksum',
                 downloadedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(), **checked)
    pending = out/'manifest.json.part'
    pending.write_text(json.dumps(saved, ensure_ascii=False, indent=2)+'\n')
    pending.replace(manifest)
    print('[DOWNLOADED_AND_VERIFIED]', archive)
print('Source associations:', saved['sourceRows'])
print('Manifest:', manifest)
print('Next: run convert_gwas_catalog_ecc.sh with the same RESOURCE_ROOT and GWAS_RELEASE')
PY
