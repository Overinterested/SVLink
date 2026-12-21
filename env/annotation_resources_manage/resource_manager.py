#!/usr/bin/env python3
"""Local resource administration adapter; one existing SVLink registry, no new DB."""
import argparse
import base64
import concurrent.futures
import csv
from decimal import Decimal, InvalidOperation
import json
import math
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / 'tools/local'))
from svlink_local.common import atomic_json, canonical, contained, read_json, sha256, text_lines, checked_name
from svlink_local.registry import Registry
from svlink_local.server import Manager, LocalServer, Handler

CATEGORIES = ('reference_genome', 'gene', 'interval', 'regulatory', 'conservation', 'known_sv', 'gwas', 'clinical', 'other')
SUFFIXES = ('.ecc', '.tsv', '.bed', '.gtf', '.gff', '.vcf', '.tsv.gz', '.bed.gz', '.gtf.gz', '.vcf.gz')


def validate_recipe(recipe):
    checked_name(recipe['id'])
    if recipe.get('model') not in ('point', 'interval'):
        raise ValueError('The generic converter supports point and interval records only. Use a validated dedicated converter for gene hierarchy, VCF, and other structured formats.')
    if recipe.get('category', 'interval') not in CATEGORIES:
        raise ValueError('Unknown resource category.')
    parts = recipe['coordinate'].split(':')
    if len(parts) != 3:
        raise ValueError('Version coordinates must use namespace:name:version format.')
    for part in parts:
        checked_name(part)
    if not recipe.get('assembly') or not recipe.get('contigs'):
        raise ValueError('Declare the exact reference assembly and provide its contig length map. The assembly is never inferred from the file name.')
    for name, size in recipe['contigs'].items():
        if not isinstance(name, str) or not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 2147483647:
            raise ValueError('Contig lengths must be integers from 1 to 2147483647.')
    if recipe.get('coordinateSystem', '1-based-inclusive') not in ('1-based-inclusive', '0-based-half-open'):
        raise ValueError('Unknown coordinate system.')
    if recipe.get('license', {}).get('redistribution') not in ('local-only', 'allowed', 'recipe-only'):
        raise ValueError('Declare the redistribution license explicitly.')
    if recipe.get('delimiter', '\t') not in ('\t', ',', ';', '|'):
        raise ValueError('Supported delimiters are tab, comma, semicolon, and pipe.')
    prefix = recipe.get('commentPrefix', '#')
    if not isinstance(prefix, str) or '\n' in prefix or '\r' in prefix:
        raise ValueError('Invalid comment prefix.')
    for kind in recipe.get('fieldTypes', {}).values():
        if kind not in ('string', 'int32', 'int64', 'float64'):
            raise ValueError('Field types must be string, int32, int64, or float64. Use string for very small P values.')


def source_rows(source, recipe):
    validate_recipe(recipe)
    prefix = recipe.get('commentPrefix', '#')
    header = None
    delimiter = recipe.get('delimiter', '\t')
    with text_lines(source, int(recipe.get('maxDecodedBytes', 20 * 1024**3))) as lines:
        for physical, line in enumerate(lines, 1):
            if not line.strip() or prefix and line.startswith(prefix):
                continue
            fields = next(csv.reader([line], delimiter=delimiter, strict=True))
            if header is None:
                header = fields if recipe.get('header', True) else recipe.get('columnNames')
                if not header or len(set(header)) != len(header) or any(not c for c in header):
                    raise ValueError('Column names must be non-empty and unique. Provide columnNames when the source has no header.')
                if not set(recipe.get('fieldTypes', {})).issubset(header):
                    raise ValueError('A field type refers to a column that does not exist.')
                if recipe.get('header', True):
                    continue
            if len(fields) != len(header):
                raise ValueError(f'Column count mismatch on physical line {physical}. Quoted fields spanning multiple physical lines are not supported.')
            defaults = {'contig':0, 'start':1, 'end':2, 'id':2 if recipe['model']=='point' else 3}
            mapping = {**defaults, **recipe.get('columns', {})}
            def get(key):
                idx = mapping[key]
                if isinstance(idx, str):
                    idx = header.index(idx)
                if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(fields):
                    raise ValueError('Column mapping is out of range: ' + key)
                return fields[idx]
            chrom = recipe.get('aliases', {}).get(get('contig'), get('contig'))
            if chrom not in recipe['contigs']:
                raise ValueError(f'Contig on physical line {physical} is not in the reference map: {chrom}')
            start = int(get('start'))
            end = start if recipe['model']=='point' else int(get('end'))
            if recipe.get('coordinateSystem') == '0-based-half-open':
                start += 1
                if recipe['model']=='point':
                    end = start
            if not 1 <= start <= end <= recipe['contigs'][chrom]:
                raise ValueError(f'Coordinates are out of range or the interval is empty on physical line {physical}.')
            if not get('id') or get('id') == '.':
                raise ValueError(f'ID is empty on physical line {physical}. IDs are display labels and may repeat.')
            attrs = dict(zip(header, fields))
            for name, kind in recipe.get('fieldTypes', {}).items():
                value = attrs[name]
                if kind in ('int32', 'int64'):
                    n = int(value)
                    bits = 32 if kind=='int32' else 64
                    if not -(2**(bits-1)) <= n < 2**(bits-1):
                        raise ValueError('Integer overflow in field: ' + name)
                elif kind=='float64':
                    try:
                        n = float(value)
                        if not math.isfinite(n) or n == 0 and Decimal(value) != 0:
                            raise ValueError('float64 overflow or underflow. Use string for field: ' + name)
                    except InvalidOperation as error:
                        raise ValueError('Invalid numeric value in field: ' + name) from error
            yield header, fields, dict(chrom=chrom, start=start, end=end, id=get('id'), sourceLine=physical)
    if header is None:
        raise ValueError('No header or data rows were found.')


def preview(source, recipe):
    rows, coords, header = [], [], []
    bounded={**recipe,'maxDecodedBytes':min(int(recipe.get('maxDecodedBytes',8*1024**2)),8*1024**2)}
    for header, fields, coord in source_rows(source, bounded):
        rows.append(fields); coords.append(coord)
        if len(rows) == 20:
            break
    if not rows:
        raise ValueError('No data rows were found.')
    return dict(columns=header, rows=rows, coordinates=coords, sampled=True,
                fieldTypes={h:recipe.get('fieldTypes', {}).get(h, 'string') for h in header},
                warning='Preview shows the first 20 rows only. The full build validates every row. IDs are not deduplicated, and raw numeric text is preserved.')


def java_tools():
    java_home = os.environ.get('JAVA_HOME')
    def find(name):
        result = str(Path(java_home)/'bin'/name) if java_home else shutil.which(name)
        if not result:
            raise ValueError('A JDK with java and javac is required.')
        return result
    return find('java'), find('javac')


def build(registry, source, recipe):
    """Disk-sort once; Java ECC + existing immutable query package, no task copies."""
    validate_recipe(recipe)
    source = Path(source).resolve()
    before = sha256(source)
    started = time.monotonic()
    area = registry.root / 'manager'
    (area/'ecc').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='resource-', dir=registry.root/'staging') as temporary:
        stage = Path(temporary)
        sort = sqlite3.connect(stage/'sort.sqlite')
        sort.executescript('PRAGMA cache_size=-16384; PRAGMA temp_store=FILE; CREATE TABLE rows(rank INTEGER,start INTEGER,end INTEGER,line INTEGER,payload TEXT, cells TEXT);')
        ranks = {name:i for i, name in enumerate(recipe['contigs'])}
        count = 0
        try:
            for header, cells, coord in source_rows(source, recipe):
                sort.execute('INSERT INTO rows VALUES(?,?,?,?,?,?)', (ranks[coord['chrom']], coord['start'], coord['end'], coord['sourceLine'], canonical(coord).decode(), canonical(cells).decode()))
                count += 1
                if count % 10000 == 0:
                    sort.commit()
                    if shutil.disk_usage(stage).free < 256*1024**2:
                        raise ValueError('Less than 256 MiB of free disk space remains. Build stopped.')
            if not count:
                raise ValueError('No data rows were found.')
            sort.commit()
            if sha256(source) != before:
                raise ValueError('The input file changed during conversion.')
            encode = lambda s:base64.b64encode(str(s).encode()).decode()
            types = recipe.get('fieldTypes', {})
            (stage/'fields.tsv').write_text(''.join(encode(h)+'\t'+types.get(h,'string')+'\n' for h in header))
            with (stage/'sorted.tsv').open('w') as stream, (stage/'records.jsonl').open('wb') as details:
                for ecc_row, (rank, start, end, line, coord, values) in enumerate(sort.execute('SELECT * FROM rows ORDER BY rank,start,end,line'),1):
                    coord=json.loads(coord); values=json.loads(values); attrs=dict(zip(header,values))
                    stream.write('\t'.join([str(rank),encode(coord['chrom']),str(start),str(end),encode(coord['id']),str(line),*[encode(v) for v in values]])+'\n')
                    reserved={'contig','start','end','source_record_id','source_line','sourceFields','sourceEccRow','sourceEccSha256','attributes','feature_type','svtype','gene_id','transcript_id','strand'}
                    item={k:v for k,v in attrs.items() if k not in reserved}
                    item.update(contig=coord['chrom'],start=start,end=end,source_record_id=coord['id'],source_line=line,sourceFields=attrs,sourceEccRow=ecc_row)
                    details.write(canonical(item)+b'\n')
        finally:
            sort.close()
        java, javac = java_tools()
        jar = Path(os.environ.get('ECC_JAR', str(PROJECT/'backend/libs/ecc-alpha-5.1.jar'))).resolve()
        subprocess.run([javac,'-cp',str(jar),'-d',str(stage),str(HERE/'ResourceEccBuilder.java')], check=True, capture_output=True, text=True, timeout=120)
        cp = os.pathsep.join([str(stage), str(jar)])
        ecc = stage/'resource.ecc'
        subprocess.run([java,'-Xmx512m','-cp',cp,'ResourceEccBuilder',str(stage/'sorted.tsv'),str(stage/'fields.tsv'),str(ecc),recipe['id'],recipe['coordinate'].split(':')[-1],recipe['assembly'],recipe['model']], check=True, capture_output=True, text=True, timeout=3600)
        inspected = subprocess.run([java,'-Xmx256m','-cp',cp,'ResourceEccBuilder','inspect',str(ecc)], check=True,capture_output=True,text=True,timeout=120).stdout.splitlines()
        if not inspected or inspected[0] != 'records='+str(count):
            raise ValueError('ECC record count verification failed.')
        ranges = dict(line.split('\t',1) for line in inspected[1:])
        ecc_hash = sha256(ecc)
        target = area/'ecc'/(ecc_hash+'.ecc')
        if target.exists():
            if sha256(target) != ecc_hash:
                raise ValueError('An existing ECC archive is corrupted.')
        else:
            os.replace(ecc,target)
        schema = dict(id=recipe['id'],coordinate=recipe['coordinate'],label=recipe.get('label',recipe['id']),assembly=recipe['assembly'],
                      model='interval',format='ecc',coordinateSystem='1-based-inclusive',contigs=recipe['contigs'],
                      domain=recipe.get('category','interval'),license=recipe['license'],managerRecipe=recipe,
                      sourceEccSha256=ecc_hash,sourceOriginalSha256=before)
        digest = registry.import_resource(stage/'records.jsonl',schema)
        report = dict(digest=digest,eccPath=str(target),eccSha256=ecc_hash,records=count,ranges=ranges,
                      elapsedSeconds=round(time.monotonic()-started,3),sourceSha256=before,
                      temporaryBytes=sum(p.stat().st_size for p in stage.iterdir() if p.is_file()),
                      note='ECC is a conversion archive. Runtime queries reuse shared index.sqlite and details.bin files. This is not a peak storage or RSS benchmark.')
        atomic_json(area/'builds'/(digest+'.json'),report)
        return report


def discover(roots, cache, exclude=(), limit=10000):
    """Metadata-only bounded discovery. No header audit or silent activation."""
    cache=Path(cache)
    previous={i['path']:i for i in read_json(cache,64*1024**2).get('files',[])} if cache.exists() else {}
    entries={};changed=0;visited=0;errors=[];truncated=False
    excluded=[Path(p).resolve() for p in exclude]
    for root in roots:
        root=Path(root).resolve()
        if not root.is_dir():
            errors.append(str(root) + ': directory does not exist');continue
        def onerror(error):errors.append(str(error))
        for folder, dirs, files in os.walk(root,followlinks=False,onerror=onerror):
            dirs[:]=[d for d in dirs if not (Path(folder)/d).is_symlink() and not d.startswith('.') and not any((Path(folder)/d).resolve().is_relative_to(e) for e in excluded)]
            visited += 1+len(files)
            if visited > limit:
                truncated=True;break
            for name in files:
                p=Path(folder)/name
                if p.is_symlink() or not name.lower().endswith(SUFFIXES) or any(p.resolve().is_relative_to(e) for e in excluded):
                    continue
                try:
                    stat=p.stat();key=str(p.resolve());fingerprint=[stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns]
                    old=previous.get(key)
                    if old is None or old['fingerprint']!=fingerprint:
                        changed+=1
                    entries[key]=dict(path=key,bytes=stat.st_size,fingerprint=fingerprint,status='DISCOVERED',assembly=None,
                                      note='File metadata only. Format, assembly, and license are unverified; resource is inactive.')
                except OSError as error:errors.append(str(error))
            if truncated:break
        if truncated:break
    result=dict(files=sorted(entries.values(),key=lambda i:i['path']),changed=changed,visited=visited,truncated=truncated,errors=errors)
    atomic_json(cache,result)
    return result


def linkage(registry, assembly):
    # Explicit operator-reviewed allowlist. No changes to a running backend.
    digests=[];dictionaries=set()
    for package in registry.list(True):
        if package['assembly']==assembly:
            registry.verify(package['digest'])
            digests.append(package['digest'])
            dictionaries.add(package['referenceContigsDigest'])
    if len(dictionaries)>1:
        raise ValueError('Active resources for this assembly have different contig maps. Rebuild them with the same complete reference map or deactivate incompatible versions before integration.')
    return dict(repository=str(registry.root),assembly=assembly,digests=digests,
                springArguments=['--sdfa.local-repository='+str(registry.root),'--sdfa.public-resource-packages='+','.join(digests)],
                warning='Configuration only; SVLink is not restarted. The public submission page is currently validated for GRCh38 only. Other assemblies require local_custom and separate display validation.')


class ResourceManager(Manager):
    def __init__(self, registry, roots=(), **kwargs):
        super().__init__(registry, **kwargs)
        self.roots=list(roots);self.closing=False
        for job in registry.jobs():
            if job['status']=='VERIFIED':registry.job(job['id'],job['kind'],'FAILED',error='The manager restarted. Check the installed version state and submit the job again.')

    def submit(self, action, parameters):
        if not self.slots.acquire(blocking=False):
            raise ValueError('The resource job queue is full. Up to 16 jobs can be queued and run serially.')
        job=uuid.uuid4().hex
        request=self.registry.root/'staging'/(job+'.manager-request.json')
        try:
            atomic_json(request,dict(repo=str(self.registry.root),action=action,parameters=parameters,jobId=job))
            self.registry.job(job,action,'QUEUED')
        except Exception:
            request.unlink(missing_ok=True);self.slots.release();raise
        def run():
            try:
                self.registry.job(job,action,'RUNNING')
                with (self.registry.root/'staging'/(job+'.log')).open('wb') as log:
                    with self.lock:
                        if self.closing:raise ValueError('The manager is shutting down.')
                        child=subprocess.Popen([sys.executable,str(HERE/'resource_manager.py'),'worker',str(request)],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                        self.processes[job]=child
                    try: code=child.wait(timeout=3700)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid,signal.SIGKILL);child.wait();raise ValueError('The resource job timed out.')
                if code:
                    failed=next((j for j in self.registry.jobs() if j['id']==job),{})
                    raise ValueError(failed.get('error') or 'The job failed. See repository staging/' + job + '.log for details.')
            except Exception as error:
                self.registry.job(job,action,'FAILED',error=str(error))
            finally:
                with self.lock:self.processes.pop(job,None)
                request.unlink(missing_ok=True);self.slots.release()
        try:self.pool.submit(run)
        except Exception:
            request.unlink(missing_ok=True);self.slots.release();raise
        return {'jobId':job}

    def close(self):
        with self.lock:
            self.closing=True
            for child in self.processes.values():
                try:os.killpg(child.pid,signal.SIGTERM)
                except ProcessLookupError:pass
        self.pool.shutdown(wait=True,cancel_futures=True)


class ResourceHandler(Handler):
    def handle_request(self, method):
        path=urllib.parse.urlsplit(self.path).path
        custom={'/','/api/preview','/api/build','/api/discover','/api/discovery','/api/linkage','/api/status'}
        if path not in custom:
            return super().handle_request(method)
        if not self.server.requests.acquire(blocking=False):
            self.reply(429,{'error':'The manager is busy.'});return
        try:
            manager=self.server.manager;registry=manager.registry
            if method=='GET' and path=='/':
                if self.headers.get('Host')!=self.server.authority:
                    raise PermissionError('Invalid Host')
                raw=(HERE/'manager.html').read_bytes()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(raw)))
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
                self.end_headers();self.wfile.write(raw);return
            self.authorize()
            if method=='GET' and path=='/api/status':
                result=dict(repository=str(registry.root),catalogConfigured=bool(manager.catalog_url),discoveryRoots=manager.roots,
                            deployment='local-admin',publicWebIntegration=False,conversionModels=['point','interval'])
            elif method=='GET' and path=='/api/discovery':
                file=registry.root/'manager/discovery.json';result=read_json(file,64*1024**2) if file.exists() else {'files':[]}
            elif method=='POST' and path in ('/api/preview','/api/build'):
                value=self.body();upload=checked_name(value['uploadId'])
                metadata=read_json(manager.uploads/(upload+'.json'));source=contained(manager.uploads,manager.uploads/metadata['path'])
                if path=='/api/preview':result=preview(source,value['recipe'])
                else:result=manager.submit('build',dict(source=str(source),recipe=value['recipe']))
            elif method=='POST' and path=='/api/discover':
                self.body();result=manager.submit('discover',dict(roots=manager.roots))
            elif method=='POST' and path=='/api/linkage':
                value=self.body();result=manager.submit('linkage',dict(assembly=value.get('assembly','GRCh38')))
            else:
                self.reply(404,{'error':'Unknown route'});return
            self.reply(202 if isinstance(result,dict) and 'jobId' in result else 200, result)
        except PermissionError as error:self.reply(403,{'error':str(error)})
        except (ValueError,KeyError,TypeError,OSError,csv.Error) as error:self.reply(400,{'error':str(error)})
        finally:self.server.requests.release()


def worker(request):
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(3600,3600))
    resource.setrlimit(resource.RLIMIT_FSIZE,(20*1024**3,20*1024**3))
    resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
    value=read_json(request);registry=Registry(value['repo']);action=value['action'];p=value['parameters'];job=value['jobId']
    try:
        if action=='build':result=build(registry,p['source'],p['recipe'])
        elif action=='import':result=registry.import_resource(p['source'],p['schema'],job)
        elif action=='discover':result=discover(p['roots'],registry.root/'manager/discovery.json',exclude=[registry.root])
        elif action=='linkage':result=linkage(registry,p['assembly'])
        elif action in ('activate','deactivate','verify','remove'):result=getattr(registry,action)(p['reference'])
        elif action=='sync':
            from svlink_local.catalog import sync
            result=sync(registry,p['url'],p['publicKey'],p['keyId'],p['hosts'],p.get('allowLoopback',False))
        elif action=='install':
            from svlink_local.catalog import install
            result=install(registry,p['digest'],p['publicKey'],p['keyId'],p['hosts'],job,p.get('allowLoopback',False))
        else:raise ValueError('This operation is not available in the manager. Use the corresponding svlink-local command.')
        registry.job(job,action,'COMPLETED',result=result)
    except Exception as error:
        registry.job(job,action,'FAILED',error=str(error));raise


def main():
    if len(sys.argv)>1 and sys.argv[1]=='worker':
        return worker(sys.argv[2])
    p=argparse.ArgumentParser(description='SVLink annotation resource manager using the shared registry')
    p.add_argument('--repo',default=os.environ.get('SVLINK_LOCAL_REPOSITORY',str(Path.home()/'.local/share/svlink')))
    sub=p.add_subparsers(dest='action',required=True)
    for name in ('preview','import'):
        cmd=sub.add_parser(name);cmd.add_argument('source',type=Path);cmd.add_argument('--recipe',required=True,type=Path)
    for name in ('list','jobs'):sub.add_parser(name)
    for name in ('activate','deactivate','verify','remove'):
        cmd=sub.add_parser(name);cmd.add_argument('reference')
    cmd=sub.add_parser('discover');cmd.add_argument('roots',nargs='+')
    cmd=sub.add_parser('linkage');cmd.add_argument('--assembly',default='GRCh38')
    cmd=sub.add_parser('serve');cmd.add_argument('--port',type=int,default=8766);cmd.add_argument('--root',action='append',default=[])
    cmd.add_argument('--catalog-url');cmd.add_argument('--public-key');cmd.add_argument('--key-id');cmd.add_argument('--allow-host',action='append',default=[])
    args=p.parse_args();registry=Registry(args.repo)
    if args.action=='serve':
        manager=ResourceManager(registry,args.root,catalog_url=args.catalog_url,public_key=args.public_key,key_id=args.key_id,hosts=args.allow_host)
        server=LocalServer(('127.0.0.1',args.port),manager);server.RequestHandlerClass=ResourceHandler
        signal.signal(signal.SIGTERM,lambda signum,frame:(_ for _ in ()).throw(KeyboardInterrupt()))
        print(server.origin+'/#token='+manager.token,flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
        finally:server.server_close();manager.close()
        return
    if args.action=='preview':result=preview(args.source,read_json(args.recipe))
    elif args.action=='import':result=build(registry,args.source,read_json(args.recipe))
    elif args.action=='discover':result=discover(args.roots,registry.root/'manager/discovery.json',exclude=[registry.root])
    elif args.action=='linkage':result=linkage(registry,args.assembly)
    elif args.action in ('list','jobs'):result=getattr(registry,args.action)()
    else:result=getattr(registry,args.action)(args.reference)
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))


if __name__=='__main__':
    try:main()
    except Exception as error:
        print(str(error),file=sys.stderr)
        if isinstance(error,subprocess.CalledProcessError):print(error.stderr,file=sys.stderr)
        sys.exit(2)
