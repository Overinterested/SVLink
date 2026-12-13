import contextlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path
from .common import atomic_json, canonical, checked_digest, contained, digest_value, fsync_directory, fsync_tree, read_json, sha256
from .convert import validate_schema
from .download import download
from .signing import sign,verify


def publish(registry,refs,output,base_url,private,key_id):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);entries=[]
    for ref in refs:
        digest=registry.verify(ref);_,folder,m=registry.resolve(ref)
        if m['license']['redistribution']!='allowed':raise ValueError('License forbids public binary redistribution')
        archive=output/(digest+'.zip')
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_STORED) as z:
            for name in ['manifest.json',*m['files']]:
                info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.external_attr=0o100644<<16
                with z.open(info,'w',force_zip64=True) as dest,(folder/name).open('rb') as src:shutil.copyfileobj(src,dest,1024*1024)
        entries.append(dict(packageDigest=digest,coordinate=m['coordinate'],id=m['id'],label=m['label'],assembly=m['assembly'],recordModel=m['recordModel'],release=m['release'],license=m['license'],url=base_url.rstrip('/')+'/'+archive.name,size=archive.stat().st_size,sha256=sha256(archive)))
    envelope=sign(dict(schema='svevi-catalog/v1',generatedAt=int(time.time()),expiresAt=int(time.time())+30*86400,resources=entries),private,key_id)
    atomic_json(output/'catalog.json',envelope)
    html=Path(__file__).with_name('catalog.html')
    shutil.copyfile(html,output/'index.html')
    return entries


def sync(registry,url,public,key_id,hosts,allow_loopback=False):
    from .download import validate_url,opener_for
    import urllib.request
    validate_url(url,hosts,allow_loopback)
    with opener_for(url,hosts,allow_loopback).open(url,timeout=30) as response:
        data=response.read(4*1024*1024+1)
    if len(data)>4*1024*1024:raise ValueError('Catalog too large')
    envelope=json.loads(data);payload=verify(envelope,public,key_id)
    if payload['schema']!='svevi-catalog/v1' or payload['expiresAt']<time.time():raise ValueError('Expired or incompatible catalog')
    ids=set()
    for entry in payload['resources']:
        checked_digest(entry['packageDigest']);checked_digest(entry['sha256'])
        if entry['packageDigest'] in ids:raise ValueError('Duplicate catalog package')
        ids.add(entry['packageDigest'])
        from .common import checked_name
        checked_name(entry['id']);validate_url(entry['url'],hosts,allow_loopback)
    atomic_json(registry.root/'catalog.json',envelope)
    return payload


def install(registry,package_digest,public,key_id,hosts,job_id=None,allow_loopback=False):
    import uuid
    checked_digest(package_digest)
    catalog=verify(read_json(registry.root/'catalog.json'),public,key_id)
    if catalog['expiresAt']<time.time():raise ValueError('Catalog expired; synchronize first')
    entry=next((e for e in catalog['resources'] if e['packageDigest']==package_digest),None)
    if not entry:raise ValueError('Resource not in trusted catalog')
    try:registry.verify(package_digest);return package_digest
    except ValueError:pass
    job_id=job_id or uuid.uuid4().hex
    from .common import checked_name
    checked_name(job_id)
    archive=registry.root/'downloads'/(package_digest+'.zip')
    registry.job(job_id,'install','DOWNLOADING',packageDigest=package_digest)
    def progress(done,total):registry.job(job_id,'install','DOWNLOADING',downloadedBytes=done,totalBytes=total,packageDigest=package_digest)
    try:
        download(entry['url'],archive,entry['sha256'],entry['size'],hosts,progress,allow_loopback)
        with tempfile.TemporaryDirectory(dir=registry.root/'staging') as temporary:
            stage=Path(temporary)
            with zipfile.ZipFile(archive) as z:
                names=z.namelist();allowed={'manifest.json','schema.json','index.sqlite','details.bin','build-report.json'}
                if set(names)!=allowed or len(names)!=len(allowed):raise ValueError('Unsupported archive members')
                total=0
                for member in z.infolist():
                    if member.file_size>100*1024**3 or member.compress_size and member.file_size/member.compress_size>200 or (member.external_attr>>16)&0o170000==0o120000:
                        raise ValueError('Archive size/link violation')
                    total+=member.file_size
                    if total>100*1024**3 or total>shutil.disk_usage(stage).free-128*1024**2:raise ValueError('Insufficient disk/archive budget')
                    target=contained(stage,stage/member.filename)
                    with z.open(member) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst,1024*1024)
            m=read_json(stage/'manifest.json')
            if digest_value(m)!=package_digest or m['coordinate']!=entry['coordinate'] or m['id']!=entry['id']:raise ValueError('Signed package identity mismatch')
            validate_schema(read_json(stage/'schema.json'))
            if m['license']['redistribution']!='allowed':raise ValueError('Binary redistribution forbidden')
            if set(m['files'])!=allowed-{'manifest.json'}:raise ValueError('Incomplete package payload manifest')
            if m['schemaDigest']!=digest_value(read_json(stage/'schema.json')) or m['indexDigest']!=m['files']['index.sqlite']['sha256']:raise ValueError('Package schema/index identity mismatch')
            for name,data in m['files'].items():
                if name not in allowed-{'manifest.json'} or sha256(stage/name)!=data['sha256'] or (stage/name).stat().st_size!=data['bytes']:raise ValueError('Package checksum mismatch')
            with contextlib.closing(sqlite3.connect((stage/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('SELECT count(*) FROM records').fetchone()[0]!=m['recordCount']:raise ValueError('Package index audit failed')
            fsync_tree(stage);target=registry.root/'packages'/package_digest
            with registry.db() as db:
                db.execute('BEGIN IMMEDIATE')
                old=db.execute('SELECT digest FROM packages WHERE coordinate=?',(m['coordinate'],)).fetchone()
                if old and old[0]!=package_digest:raise ValueError('Coordinate conflict')
                if target.exists():
                    if read_json(target/'manifest.json')!=m:raise ValueError('Existing installed manifest corrupted')
                    for name,data in m['files'].items():
                        if sha256(contained(target,target/name))!=data['sha256']:raise ValueError('Existing installed payload corrupted; quarantine manually')
                else:os.replace(stage,target);fsync_directory(target.parent)
                db.execute('INSERT OR IGNORE INTO packages(digest,id,coordinate,assembly,manifest) VALUES(?,?,?,?,?)',(package_digest,m['id'],m['coordinate'],m['assembly'],canonical(m).decode()))
        registry.job(job_id,'install','READY',packageDigest=package_digest);return package_digest
    except Exception as error:registry.job(job_id,'install','FAILED',error=str(error));raise
