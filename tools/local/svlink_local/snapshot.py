"""Storage replay packages, never full annotation resources.

Preserves the existing trusted task's normalized source records and export contract.
No source parsing or scientific matching is performed here.
"""
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from collections import OrderedDict
from .common import atomic_json,canonical,digest_value,sha256,fsync_tree,fsync_directory,checked_name,contained


def install_observed(registry,task,resource):
    task=Path(task).resolve();rid=checked_name(resource['id'])
    source_identity=resource.get('resourceSha256')
    if not source_identity:raise ValueError('Snapshot requires frozen source ECC SHA256')
    with tempfile.TemporaryDirectory(dir=registry.root/'staging') as temporary:
        stage=Path(temporary);handles=OrderedDict();data_hash=hashlib.sha256();count=0
        with contextlib.closing(sqlite3.connect((task/'results.sqlite').as_uri()+'?mode=ro',uri=True)) as source,contextlib.closing(sqlite3.connect(stage/'index.sqlite')) as db,(stage/'details.bin').open('wb') as output:
            db.executescript('PRAGMA cache_size=-8192; CREATE TABLE records(row INTEGER PRIMARY KEY,key TEXT UNIQUE,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,gene_id TEXT,compact TEXT);')
            try:
                for key,text in source.execute('SELECT record_key,json FROM reference_records WHERE resource_id=? ORDER BY record_key',(rid,)):
                    compact=json.loads(text);loc=compact['objectRef'];path=contained(task/'objects',task/loc['path'])
                    if loc['offset']<0 or not 0<loc['size']<=1024*1024:raise ValueError('Invalid source object bounds')
                    if path not in handles:
                        if len(handles)>=8:handles.popitem(last=False)[1].close()
                        handles[path]=path.open('rb')
                    handles.move_to_end(path);stream=handles[path];stream.seek(loc['offset']);member=stream.read(loc['size'])
                    if len(member)!=loc['size']:raise ValueError('Truncated source object')
                    with gzip.GzipFile(fileobj=io.BytesIO(member)) as decoded:raw=decoded.read(1024*1024+1)
                    if len(raw)>1024*1024 or hashlib.sha256(raw).hexdigest()!=loc['sha256']:raise ValueError('Snapshot detail integrity/size violation')
                    detail=json.loads(raw)
                    if detail['recordKey']!=key:raise ValueError('Snapshot record identity mismatch')
                    data_hash.update(raw+b'\n');offset=output.tell();output.write(member)
                    compact['objectRef']={k:loc[k] for k in ('size','sha256')};compact['objectRef']['offset']=offset
                    coord=compact['referenceCoordinates'];count+=1
                    db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?)',(count,key,compact['recordId'],coord['chrom'],coord['start'],coord['end'],compact.get('referenceType'),compact.get('geneId'),canonical(compact).decode()))
                    if count%10000==0:db.commit()
                db.execute('CREATE INDEX genes ON records(gene_id,row)');db.commit()
            finally:
                for stream in handles.values():stream.close()
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Invalid snapshot index')
        names=['index.sqlite','details.bin','schema.json','build-report.json']
        locus_source={'gene':'gencode','refseq':'refseq'}.get(rid)
        locus_dir=task/'export/data/loci'/str(locus_source)
        if locus_source and locus_dir.is_dir():
            with contextlib.closing(sqlite3.connect(stage/'loci.sqlite')) as models:
                models.execute('CREATE TABLE loci(key TEXT PRIMARY KEY,model BLOB,sha256 TEXT)')
                for path in sorted(locus_dir.glob('*.json')):
                    raw=path.read_bytes();value=json.loads(raw)
                    if 'selectedSv' in value:raise ValueError('Task-specific selection in shared gene model')
                    models.execute('INSERT INTO loci VALUES(?,?,?)',(path.stem,gzip.compress(raw,compresslevel=1,mtime=0),hashlib.sha256(raw).hexdigest()))
                models.commit()
            names.append('loci.sqlite')
        schema=dict(schema='svevi-observed-records/v1',id=rid,sourceEccSha256=source_identity,coverage='observed_records_only',exportAttributes=resource.get('exportAttributes',[]))
        atomic_json(stage/'schema.json',schema)
        atomic_json(stage/'build-report.json',dict(accepted=count,attributeAudit='all source objects checksum-verified',matchingPerformed=False))
        files={name:dict(sha256=sha256(stage/name),bytes=(stage/name).stat().st_size) for name in names}
        data_digest=data_hash.hexdigest();coordinate='observed:'+rid+':'+digest_value(dict(files=files,source=source_identity,resource=resource))[:32]
        manifest=dict(packageSchema='svevi-local-package/v1',coordinate=coordinate,id=rid,label=resource.get('label',rid),release=resource.get('release'),assembly=resource.get('assembly'),category=resource.get('category'),recordModel='observed_snapshot',coverage='observed_records_only',queryCapabilities=['detail_lookup'],source=dict(sha256=source_identity),dataDigest=data_digest,schemaDigest=digest_value(schema),indexDigest=files['index.sqlite']['sha256'],files=files,recordCount=count,license=resource.get('license') or dict(redistribution='allowed',policyOrigin='unchanged legacy task export contract'),builder='svlink-storage-replay/1')
        package_digest=digest_value(manifest);atomic_json(stage/'manifest.json',manifest);fsync_tree(stage)
        target=registry.root/'packages'/package_digest
        with registry.db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing=db.execute('SELECT digest FROM packages WHERE coordinate=?',(coordinate,)).fetchone()
            if existing and existing[0]!=package_digest:raise ValueError('Snapshot coordinate content changed')
            if target.exists():registry.verify(package_digest)
            else:os.replace(stage,target);fsync_directory(registry.root/'packages')
            db.execute('INSERT OR IGNORE INTO packages(digest,id,coordinate,assembly,manifest) VALUES(?,?,?,?,?)',(package_digest,rid,coordinate,resource.get('assembly'),canonical(manifest).decode()))
        return package_digest
