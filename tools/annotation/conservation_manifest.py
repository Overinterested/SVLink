#!/usr/bin/env python3
"""Capture source provenance and output hashes for conservation score ECCs."""
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys


def digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):value.update(block)
    return value.hexdigest()


def snapshot(path,target):
    path=path.resolve();before=path.stat();checksum=digest(path);after=path.stat()
    if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):
        raise ValueError('Source changed during hashing')
    target.write_text(json.dumps(dict(path=str(path),bytes=after.st_size,mtimeNs=after.st_mtime_ns,
        inode=after.st_ino,sha256=checksum,officialChecksumVerified=False),indent=2)+'\n')


def finalize(stage,name,release):
    source=json.loads((stage/'source.json').read_text());stat=Path(source['path']).stat()
    if (stat.st_ino,stat.st_size,stat.st_mtime_ns)!=(source['inode'],source['bytes'],source['mtimeNs']):
        raise ValueError('Source changed during conversion')
    stats=json.loads((stage/(name+'.ecc.stats.json')).read_text())
    info=(stage/'bigWigInfo.txt').read_text()
    # UCSC full header summary reports covered bases independently of the
    # bedGraph record lengths. Missing positions must not become score zero.
    match=re.search(r'^basesCovered:\s*([\d,]+)',info,re.MULTILINE)
    if not match:raise ValueError('bigWigInfo basesCovered missing; cannot reconcile source coverage')
    if int(match.group(1).replace(',',''))!=stats['coveredBases']:
        raise ValueError('Source bigWig / ECC covered-base count mismatch')
    files={}
    for filename in (name+'.ecc',name+'.ecc.ranges.tsv',name+'.ecc.stats.json','source.json','bigWigInfo.txt'):
        path=stage/filename;files[filename]=dict(bytes=path.stat().st_size,sha256=digest(path))
    manifest=dict(resource=name,assembly='GRCh38',release='snapshot-'+release,schema='conservation-score-v1',
        source=source,sourceUrl='https://hgdownload.soe.ucsc.edu/goldenpath/hg38/'+name+'/hg38.'+name+'.bw',
        records=stats['records'],coveredBases=stats['coveredBases'],minimum=stats['minimum'],maximum=stats['maximum'],
        coordinateSystem='1-based-inclusive',recordIndexConvention='0-based-inclusive',scoreType='float64',
        missingRule='No source interval means missing; do not insert zero or synthesize scores',
        annotationSemantics='Length-weighted score summaries over covered reference bases; not independent variant evidence',
        webAvailable=False,files=files,generatedAt=datetime.datetime.now(datetime.timezone.utc).isoformat())
    (stage/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    with (stage/'checksums.sha256').open('w') as out:
        for filename,value in files.items():out.write(value['sha256']+'  '+filename+'\n')


if __name__=='__main__':
    if len(sys.argv)==4 and sys.argv[1]=='snapshot':snapshot(Path(sys.argv[2]),Path(sys.argv[3]))
    elif len(sys.argv)==5 and sys.argv[1]=='finalize':finalize(Path(sys.argv[2]),sys.argv[3],sys.argv[4])
    else:raise SystemExit('Usage: conservation_manifest.py snapshot INPUT OUTPUT | finalize STAGE NAME RELEASE')
