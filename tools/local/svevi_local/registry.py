"""Single-user local immutable resource registry; SQLite serializes publication and pins."""
import contextlib
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from .common import VERSION, atomic_json, canonical, checked_digest, checked_name, contained, digest_value, read_json, sha256, fsync_tree, fsync_directory
from .convert import records, validate_schema
import threading
_READ_OWNER_GUARD=threading.RLock()
_READ_OWNERS=set()  # POSIX locks are process-scoped; protect sibling Python sessions too.


class Registry:
    def __init__(self, root):
        self.root=Path(root).expanduser().resolve()
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        for name in ('packages','staging','downloads','tasks'): (self.root/name).mkdir(exist_ok=True,mode=0o700)
        with self.db() as db:
            db.executescript('''PRAGMA journal_mode=WAL;
              CREATE TABLE IF NOT EXISTS packages(digest TEXT PRIMARY KEY,id TEXT,coordinate TEXT UNIQUE,assembly TEXT,manifest TEXT,active INTEGER DEFAULT 0);
              CREATE TABLE IF NOT EXISTS pins(owner TEXT,digest TEXT REFERENCES packages(digest),PRIMARY KEY(owner,digest));
              CREATE TABLE IF NOT EXISTS deletions(digest TEXT PRIMARY KEY);
              CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT,status TEXT,json TEXT);
            ''')

    @contextlib.contextmanager
    def db(self):
        connection=sqlite3.connect(self.root/'registry.sqlite',timeout=30)
        connection.row_factory=sqlite3.Row;connection.execute('PRAGMA foreign_keys=ON')
        try:
            with connection: yield connection
        finally: connection.close()

    def list(self, active=False):
        with self.db() as db:
            return [{**json.loads(r['manifest']),'digest':r['digest'],'active':bool(r['active'])} for r in db.execute('SELECT * FROM packages'+(' WHERE active=1' if active else '')+' ORDER BY coordinate')]

    def resolve(self, ref):
        with self.db() as db:
            row=db.execute('SELECT * FROM packages WHERE digest=? OR coordinate=?',(ref,ref)).fetchone()
        if not row: raise ValueError('Resource version not installed: '+ref)
        with self.db() as db:
            if db.execute('SELECT 1 FROM deletions WHERE digest=?',(row['digest'],)).fetchone():raise ValueError('Resource deletion in progress')
        folder=contained(self.root/'packages',self.root/'packages'/checked_digest(row['digest']))
        manifest=json.loads(row['manifest'])
        if manifest.get('id')!=row['id'] or manifest.get('coordinate')!=row['coordinate'] or manifest.get('assembly')!=row['assembly']:
            raise ValueError('Registry metadata does not match package manifest')
        if digest_value(manifest)!=row['digest']: raise ValueError('Registry identity mismatch')
        if read_json(folder/'manifest.json')!=manifest: raise ValueError('Resource manifest changed')
        return row['digest'],folder,manifest

    def verify(self, ref):
        digest,folder,manifest=self.resolve(ref)
        for name,value in manifest['files'].items():
            if name not in {'index.sqlite','details.bin','schema.json','build-report.json','loci.sqlite'}: raise ValueError('Unapproved package payload')
            path=contained(folder,folder/name)
            if sha256(path)!=value['sha256'] or path.stat().st_size!=value['bytes']: raise ValueError('Resource checksum mismatch: '+name)
        return digest

    def activate(self,ref):
        digest=self.verify(ref)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT id,assembly FROM packages WHERE digest=?',(digest,)).fetchone()
            if not row: raise ValueError('Resource removed before activation')
            db.execute('UPDATE packages SET active=0 WHERE id=? AND assembly=?',tuple(row))
            db.execute('UPDATE packages SET active=1 WHERE digest=?',(digest,))
        return digest

    def pin(self,owner,refs):
        checked_name(owner)
        resolved=[self.resolve(ref)[0] for ref in refs]
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for d in resolved:
                if db.execute('SELECT 1 FROM deletions WHERE digest=?',(d,)).fetchone():raise ValueError('Resource deletion in progress')
            db.executemany('INSERT OR IGNORE INTO pins VALUES(?,?)',[(owner,d) for d in resolved])
        return resolved

    def release(self,owner):
        with self.db() as db: db.execute('DELETE FROM pins WHERE owner=?',(owner,))

    def reap_read_pins(self):
        """Reap only managed pins whose cross-runtime POSIX owner lock is free.

        Keep legacy read-UUID pins: they have no verifiable process identity.
        Use lockf, not flock, to interoperate with Java FileChannel locks.
        """
        import fcntl
        import re
        directory=self.root/'read-leases'
        if not directory.is_dir():return
        for path in directory.glob('read-v2-*.lock'):
            owner=path.name[:-5]
            if not re.fullmatch(r'read-v2-[a-f0-9-]{36}',owner) or path.is_symlink():continue
            with _READ_OWNER_GUARD:
                if owner in _READ_OWNERS:continue
                try:
                    with path.open('r+b') as stream:
                        try:fcntl.lockf(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        except BlockingIOError:continue
                        self.release(owner)
                        path.unlink(missing_ok=True)
                except FileNotFoundError:pass

    def remove(self,ref):
        self.reap_read_pins()
        digest,folder,_=self.resolve(ref)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT active FROM packages WHERE digest=?',(digest,)).fetchone()
            if row is None:return
            if row['active'] or db.execute('SELECT 1 FROM pins WHERE digest=?',(digest,)).fetchone():
                raise ValueError('Active or pinned resource cannot be removed; deactivate/release first')
            db.execute('INSERT INTO deletions VALUES(?)',(digest,))
        self.finish_deletions()

    def finish_deletions(self):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute('SELECT digest FROM deletions').fetchall():
                digest=checked_digest(row[0]);folder=contained(self.root/'packages',self.root/'packages'/digest)
                if folder.exists():shutil.rmtree(folder)
                db.execute('DELETE FROM packages WHERE digest=?',(digest,));db.execute('DELETE FROM deletions WHERE digest=?',(digest,))
            fsync_directory(self.root/'packages')

    def deactivate(self,ref):
        digest=self.resolve(ref)[0]
        with self.db() as db: db.execute('UPDATE packages SET active=0 WHERE digest=?',(digest,))

    def job(self,job_id,kind,status,**info):
        checked_name(job_id)
        value=dict(id=job_id,kind=kind,status=status,updatedAt=time.time(),**info)
        with self.db() as db: db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?,?,?)',(job_id,kind,status,canonical(value).decode()))
        return value

    def jobs(self):
        with self.db() as db: return [json.loads(r[0]) for r in db.execute('SELECT json FROM jobs ORDER BY rowid DESC LIMIT 100')]

    def import_resource(self,source,schema,job_id=None):
        schema=validate_schema(schema);source=Path(source).resolve()
        if source.suffix.lower() in {'.ped','.fam'}: raise ValueError('FAM/PED excluded')
        job_id=checked_name(job_id or uuid.uuid4().hex);stage=self.root/'staging'/job_id
        stage.mkdir(mode=0o700);self.job(job_id,'import','NORMALIZING',sourceName=source.name)
        try:
            source_digest=sha256(source)
            atomic_json(stage/'schema.json',schema)
            count=0;data_hash=hashlib.sha256();gene_count=0
            db=sqlite3.connect(stage/'index.sqlite');db.row_factory=sqlite3.Row
            try:
                db.executescript('''PRAGMA journal_mode=DELETE; PRAGMA cache_size=-32768; PRAGMA temp_store=FILE;
                  CREATE TABLE records(row INTEGER PRIMARY KEY,key TEXT UNIQUE,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,gene_id TEXT,compact TEXT);
                  CREATE TABLE contigs(id INTEGER PRIMARY KEY,name TEXT UNIQUE,length INTEGER);
                  CREATE VIRTUAL TABLE intervals USING rtree_i32(row,contigMin,contigMax,start,end);
                ''')
                names=sorted(schema['contigs']);contigs={name:i+1 for i,name in enumerate(names)}
                db.executemany('INSERT INTO contigs VALUES(?,?,?)',[(i,name,schema['contigs'][name]) for name,i in contigs.items()])
                with (stage/'details.bin').open('wb') as objects:
                    for detail in records(source,schema):
                        count+=1;coord=detail['referenceCoordinates'];raw=canonical(detail)
                        if len(raw)>1024*1024: raise ValueError('Reference detail exceeds 1 MiB')
                        data_hash.update(raw+b'\n')
                        member=gzip.compress(raw,compresslevel=1,mtime=0);offset=objects.tell();objects.write(member)
                        compact={k:detail.get(k) for k in ('recordKey','recordId','sourceLine','occurrence','sourceEccRow','sourceEccSha256','referenceCoordinates','referenceType','geneId','transcriptId','geneSymbol','feature','strand')}
                        compact['objectRef']=dict(offset=offset,size=len(member),sha256=hashlib.sha256(raw).hexdigest())
                        db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?)',(count,detail['recordKey'],detail['recordId'],coord['chrom'],coord['start'],coord['end'],detail['referenceType'],detail['geneId'],canonical(compact).decode()))
                        c=contigs[coord['chrom']];db.execute('INSERT INTO intervals VALUES(?,?,?,?,?)',(count,c,c,coord['start'],coord['end']))
                        gene_count+=int(bool(detail['geneId']))
                        if count%10000==0:
                            db.commit();self.job(job_id,'import','INDEXING',records=count)
                            if shutil.disk_usage(stage).free<128*1024**2: raise ValueError('Insufficient disk headroom during conversion')
                if not count: raise ValueError('Empty resource')
                if sha256(source)!=source_digest: raise ValueError('Source changed during conversion')
                db.executescript("CREATE INDEX gene_hierarchy ON records(gene_id,json_extract(compact,'$.feature'),json_extract(compact,'$.transcriptId')); CREATE INDEX genes ON records(gene_id,row);")
                if schema['model']=='gene_feature':
                    invalid=db.execute("SELECT count(*) FROM records r WHERE json_extract(r.compact,'$.feature')!='gene' AND NOT EXISTS(SELECT 1 FROM records g WHERE g.gene_id=r.gene_id AND json_extract(g.compact,'$.feature')='gene' AND json_extract(g.compact,'$.strand')=json_extract(r.compact,'$.strand') AND g.chrom=r.chrom AND g.start<=r.start AND g.end>=r.end)").fetchone()[0]
                    missing_transcripts=db.execute("SELECT count(*) FROM records r WHERE json_extract(r.compact,'$.feature') NOT IN ('gene','transcript') AND NOT EXISTS(SELECT 1 FROM records t WHERE json_extract(t.compact,'$.feature')='transcript' AND t.gene_id=r.gene_id AND json_extract(t.compact,'$.transcriptId')=json_extract(r.compact,'$.transcriptId') AND json_extract(t.compact,'$.strand')=json_extract(r.compact,'$.strand') AND t.chrom=r.chrom AND t.start<=r.start AND t.end>=r.end)").fetchone()[0]
                    if invalid or missing_transcripts: raise ValueError('Incomplete or inconsistent gene/transcript hierarchy')
                db.executescript('CREATE INDEX record_ids ON records(id);')
                db.commit()
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('Invalid resource index')
                # Full index membership and conservative overlap audit, preserving occurrence.
                if db.execute('SELECT count(*) FROM records r LEFT JOIN intervals i ON r.row=i.row WHERE i.row IS NULL OR i.start!=r.start OR i.end!=r.end').fetchone()[0]:
                    raise ValueError('Interval index coverage mismatch')
                for r in db.execute('SELECT * FROM records WHERE row IN (1,?,?)',(max(1,count//2),count)):
                    c=contigs[r['chrom']]
                    indexed={x[0] for x in db.execute('SELECT row FROM intervals WHERE contigMin<=? AND contigMax>=? AND start<=? AND end>=?',(c,c,r['end'],r['start']))}
                    truth={x[0] for x in db.execute('SELECT row FROM records WHERE chrom=? AND start<=? AND end>=?',(r['chrom'],r['end'],r['start']))}
                    if indexed!=truth: raise ValueError('Spatial query differs from scan')
            finally: db.close()
            atomic_json(stage/'build-report.json',dict(accepted=count,invalid=0,skipped=0,unmapped=0,geneFeatures=gene_count,indexAudit='passed',semanticStatus='user-declared',builder=VERSION))
            files={name:dict(sha256=sha256(stage/name),bytes=(stage/name).stat().st_size) for name in ('index.sqlite','details.bin','schema.json','build-report.json')}
            manifest=dict(packageSchema='svevi-local-package/v1',coordinate=schema['coordinate'],id=schema['id'],label=schema.get('label',schema['id']),release=schema['coordinate'].split(':')[-1],assembly=schema['assembly'],
                          recordModel=schema['model'],category='gene' if schema['model']=='gene_feature' else 'known_sv' if schema['model']=='sv_event' else schema.get('domain','interval'),
                          queryCapabilities=['gene_locus','interval_overlap'] if schema['model']=='gene_feature' else ['interval_overlap','sv_event_match'] if schema['model']=='sv_event' else ['interval_overlap'],
                          referenceContigsDigest=digest_value(schema['contigs']),dataDigest=data_hash.hexdigest(),schemaDigest=digest_value(schema),indexDigest=files['index.sqlite']['sha256'],
                          buildDigest=digest_value(dict(builder=VERSION,source=source_digest,schema=schema)),source=dict(name=source.name,sha256=source_digest),license=schema['license'],files=files,recordCount=count,builder=VERSION,
                          unknownContigPolicy=schema.get('unknownContigPolicy','strict'))
            coordinate=manifest['coordinate']
            if not isinstance(coordinate,str) or len(coordinate.split(':'))!=3 or any(not part or len(part)>100 or not all(x.isalnum() or x in '_.-' for x in part) for part in coordinate.split(':')):
                raise ValueError('Coordinate must be namespace:name:version')
            package_digest=digest_value(manifest);atomic_json(stage/'manifest.json',manifest)
            fsync_tree(stage)
            target=self.root/'packages'/package_digest
            self.job(job_id,'import','VERIFIED',records=count,digest=package_digest)
            with self.db() as registry:
                registry.execute('BEGIN IMMEDIATE')
                old=registry.execute('SELECT digest FROM packages WHERE coordinate=?',(coordinate,)).fetchone()
                if old and old['digest']!=package_digest: raise ValueError('Immutable coordinate already points to different content; use a new version')
                if target.exists():
                    if read_json(target/'manifest.json')!=manifest: raise ValueError('Existing package identity mismatch')
                    for name,value in files.items():
                        if sha256(contained(target,target/name))!=value['sha256']: raise ValueError('Existing package payload corrupted')
                else:
                    os.replace(stage,target);fsync_directory(self.root/'packages')
                registry.execute('INSERT OR IGNORE INTO packages(digest,id,coordinate,assembly,manifest) VALUES(?,?,?,?,?)',(package_digest,schema['id'],coordinate,schema['assembly'],canonical(manifest).decode()))
            self.job(job_id,'import','READY',records=count,digest=package_digest)
            return package_digest
        except Exception as error:
            self.job(job_id,'import','FAILED',error=str(error));raise
        finally:
            if stage.exists(): shutil.rmtree(stage)

    def _query(self,ref,chrom,start,end,mode='indexed'):
        digest,folder,manifest=self.resolve(ref)
        schema=read_json(folder/'schema.json')
        from .convert import contig_name
        chrom=contig_name(chrom,schema)
        with contextlib.closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            if mode=='scan':
                cursor=db.execute('SELECT * FROM records WHERE chrom=? AND start<=? AND end>=? ORDER BY row',(chrom,end,start))
            elif mode=='indexed':
                c=db.execute('SELECT id FROM contigs WHERE name=?',(chrom,)).fetchone()[0]
                cursor=db.execute('SELECT r.* FROM intervals i JOIN records r ON r.row=i.row WHERE i.contigMin<=? AND i.contigMax>=? AND i.start<=? AND i.end>=? ORDER BY r.row',(c,c,end,start))
            else: raise ValueError('Invalid query plan')
            for row in cursor: yield json.loads(row['compact'])

    def _detail(self,ref,key,max_bytes=1024*1024):
        _,folder,_=self.resolve(ref)
        with contextlib.closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
            row=db.execute('SELECT compact FROM records WHERE key=?',(key,)).fetchone()
        if not row: raise ValueError('Record identity not found')
        locator=json.loads(row[0])['objectRef'];offset=locator['offset'];size=locator['size']
        path=contained(folder,folder/'details.bin')
        if offset<0 or size<1 or size>max_bytes or offset>path.stat().st_size-size: raise ValueError('Invalid record bounds')
        with path.open('rb') as stream: stream.seek(offset);member=stream.read(size)
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(member)) as decoded: raw=decoded.read(max_bytes+1)
        if len(raw)>max_bytes or hashlib.sha256(raw).hexdigest()!=locator['sha256']: raise ValueError('Reference checksum/size failed')
        return json.loads(raw)


    @contextlib.contextmanager
    def read_pin(self,ref):
        with self.detail_session() as session:
            session.leased.update(self.pin(session.owner,[ref]))
            yield

    def query(self,ref,chrom,start,end,mode='indexed'):
        if not isinstance(start,int) or not isinstance(end,int) or start<1 or end<start or end>2147483647:
            raise ValueError('Invalid query coordinates')
        with self.read_pin(ref): yield from self._query(ref,chrom,start,end,mode)

    def detail(self,ref,key,max_bytes=1024*1024):
        with self.read_pin(ref): return self._detail(ref,key,max_bytes)

    def detail_session(self):
        """One bounded read lease per version, reused for an entire request/export."""
        return DetailSession(self)


class DetailSession:
    def __init__(self,registry,max_open=4):
        from collections import OrderedDict
        self.registry=registry;self.owner='read-v2-'+str(uuid.uuid4())
        self.handles=OrderedDict();self.leased=set();self.max_open=max_open;self.closed=False
        registry.reap_read_pins()
        directory=registry.root/'read-leases';directory.mkdir(exist_ok=True,mode=0o700)
        self.owner_file=directory/(self.owner+'.lock')
        with _READ_OWNER_GUARD:
            staging=directory/(self.owner+'.partial')
            self.owner_stream=staging.open('xb')
            import fcntl
            try:
                fcntl.lockf(self.owner_stream,fcntl.LOCK_EX)
                staging.rename(self.owner_file)  # Publish only after the owner lock is held.
            except BaseException:self.owner_stream.close();raise
            _READ_OWNERS.add(self.owner)

    def __enter__(self):return self

    def _handle(self,ref,locus=False):
        if self.closed:raise ValueError('Detail session is closed')
        checked_digest(ref)
        if ref not in self.leased:
            if len(self.leased)>=64:raise ValueError('Too many resource versions in one request')
            self.registry.pin(self.owner,[ref]);self.leased.add(ref)
        identity=(ref,locus)
        if identity not in self.handles:
            _,folder,manifest=self.registry.resolve(ref)
            name='loci.sqlite' if locus else 'index.sqlite'
            if name not in manifest['files']:raise ValueError('Package has no '+name)
            if len(self.handles)>=self.max_open:
                _,(db,stream)=self.handles.popitem(last=False);db.close()
                if stream:stream.close()
            db=sqlite3.connect(contained(folder,folder/name).as_uri()+'?mode=ro',uri=True)
            db.execute('PRAGMA cache_size=-1024')
            try:stream=None if locus else contained(folder,folder/'details.bin').open('rb')
            except BaseException:db.close();raise
            self.handles[identity]=(db,stream)
        self.handles.move_to_end(identity)
        return self.handles[identity]

    def compressed_size(self,ref,key):
        db,_=self._handle(ref)
        row=db.execute("SELECT json_extract(compact,'$.objectRef.size') FROM records WHERE key=?",(key,)).fetchone()
        if not row or not isinstance(row[0],int) or not 0<row[0]<=1024*1024:raise ValueError('Invalid shared record size')
        return row[0]

    def locus(self,ref,key,max_bytes=16*1024*1024):
        if not isinstance(key,str) or len(key)>256:raise ValueError('Invalid locus identity')
        db,_=self._handle(ref,True)
        row=db.execute('SELECT model,sha256 FROM loci WHERE key=?',(key,)).fetchone()
        if not row:raise ValueError('Locus model not found')
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(row[0])) as decoded:raw=decoded.read(max_bytes+1)
        if len(raw)>max_bytes or hashlib.sha256(raw).hexdigest()!=row[1]:raise ValueError('Locus checksum/size failed')
        return json.loads(raw)

    def detail(self,ref,key,max_bytes=1024*1024):
        if not isinstance(key,str) or len(key)>256:raise ValueError('Invalid logical record identity')
        db,stream=self._handle(ref)
        row=db.execute('SELECT compact FROM records WHERE key=?',(key,)).fetchone()
        if not row:raise ValueError('Record identity not found')
        loc=json.loads(row[0])['objectRef'];offset,size=loc['offset'],loc['size']
        if offset<0 or size<1 or size>max_bytes or offset>os.fstat(stream.fileno()).st_size-size:raise ValueError('Invalid record bounds')
        stream.seek(offset);member=stream.read(size)
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(member)) as decoded:raw=decoded.read(max_bytes+1)
        if len(raw)>max_bytes or hashlib.sha256(raw).hexdigest()!=loc['sha256']:raise ValueError('Reference checksum/size failed')
        return json.loads(raw)

    def close(self):
        if self.closed:return
        self.closed=True
        try:
            for db,stream in self.handles.values():
                db.close()
                if stream:stream.close()
            self.handles.clear()
        finally:
            try:
                if self.leased:self.registry.release(self.owner)
                self.owner_file.unlink(missing_ok=True)
            finally:
                with _READ_OWNER_GUARD:
                    self.owner_stream.close();_READ_OWNERS.discard(self.owner)

    def __exit__(self,*args):self.close()
