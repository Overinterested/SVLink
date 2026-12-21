"""Loopback-only single-user management UI, with bounded fixed worker jobs."""
import concurrent.futures
import hmac
import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.parse
import uuid
from pathlib import Path
from .common import atomic_json,canonical,checked_name,contained,read_json
from .registry import Registry


class Manager:
    def __init__(self,registry,catalog_url=None,public_key=None,key_id=None,hosts=None,allow_loopback=False):
        self.registry=registry;self.catalog_url=catalog_url;self.public_key=public_key;self.key_id=key_id;self.hosts=hosts or [];self.allow_loopback=allow_loopback
        self.token=secrets.token_urlsafe(32);self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=1);self.slots=threading.BoundedSemaphore(16)
        self.processes={};self.lock=threading.Lock();self.upload_lock=threading.Lock();self.reserved_upload_bytes=0;self.uploads=registry.root/'uploads';self.uploads.mkdir(exist_ok=True,mode=0o700)
        for job in registry.jobs():
            if job['status'] in {'QUEUED','RUNNING','DOWNLOADING','NORMALIZING','INDEXING'}:
                registry.job(job['id'],job['kind'],'FAILED',error='Manager restarted; partial download can resume, submit again')
    def submit(self,action,parameters):
        if not self.slots.acquire(blocking=False):raise ValueError('Resource job queue is full')
        try:
            job=uuid.uuid4().hex;request={**parameters,'repo':str(self.registry.root),'jobId':job,'action':action,'result':str(self.registry.root/'staging'/(job+'.result.json'))}
            file=self.registry.root/'staging'/(job+'.request.json');atomic_json(file,request);self.registry.job(job,action,'QUEUED')
        except Exception:
            self.slots.release();raise
        def run():
            try:
                self.registry.job(job,action,'RUNNING')
                env={k:v for k,v in os.environ.items() if k not in {'PYTHONPATH','PYTHONSTARTUP','PYTHONINSPECT'}}
                env['PYTHONPATH']=str(Path(__file__).resolve().parents[1])
                log=self.registry.root/'staging'/(job+'.log')
                with log.open('wb') as output:
                    process=subprocess.Popen([sys.executable,'-m','svlink_local.worker',str(file)],env=env,stdout=output,stderr=subprocess.STDOUT)
                    with self.lock:self.processes[job]=process
                    try:code=process.wait(timeout=3600)
                    except subprocess.TimeoutExpired:process.kill();process.wait();raise ValueError('Resource job timed out')
                if code:raise ValueError('Resource job failed; see local job log')
                result=read_json(request['result'])['result'];self.registry.job(job,action,'READY' if action in {'import','install'} else 'COMPLETED',result=result)
            except Exception as error:self.registry.job(job,action,'FAILED',error=str(error))
            finally:
                with self.lock:self.processes.pop(job,None)
                self.slots.release();file.unlink(missing_ok=True);Path(request['result']).unlink(missing_ok=True)
        try:self.pool.submit(run)
        except Exception:self.slots.release();file.unlink(missing_ok=True);raise
        return {'jobId':job}
    def close(self):
        with self.lock:
            for process in self.processes.values():process.terminate()
        self.pool.shutdown(wait=True,cancel_futures=True)


class LocalServer(http.server.ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,manager):
        super().__init__(address,Handler);self.manager=manager;self.requests=threading.BoundedSemaphore(8)
        self.origin='http://127.0.0.1:'+str(self.server_address[1]);self.authority=urllib.parse.urlsplit(self.origin).netloc


class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(30)
    def log_message(self,*args):pass  # Never log authorization capabilities or local source paths.
    def reply(self,code,value):
        raw=canonical(value);self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(raw)
    def authorize(self):
        if self.headers.get('Host')!=self.server.authority:raise PermissionError('Invalid localhost Host')
        origin=self.headers.get('Origin')
        if origin is not None and origin!=self.server.origin:raise PermissionError('Cross-origin management request rejected')
        expected='Bearer '+self.server.manager.token
        if not hmac.compare_digest(self.headers.get('Authorization',''),expected):raise PermissionError('Valid local session token required')
    def body(self):
        size=int(self.headers.get('Content-Length','0'))
        if size<1 or size>4*1024*1024:raise ValueError('JSON request byte limit exceeded')
        return json.loads(self.rfile.read(size),parse_constant=lambda v:(_ for _ in ()).throw(ValueError('Non-finite JSON')))
    def do_GET(self):self.handle_request('GET')
    def do_POST(self):self.handle_request('POST')
    def do_OPTIONS(self):self.reply(403,{'error':'Cross-origin requests are disabled'})
    def handle_request(self,method):
        if not self.server.requests.acquire(blocking=False):self.reply(429,{'error':'Local read budget busy'});return
        try:
            if self.headers.get('Host')!=self.server.authority:raise PermissionError('Invalid localhost Host')
            path=urllib.parse.urlsplit(self.path).path;manager=self.server.manager;registry=manager.registry
            if method=='GET' and path=='/':
                raw=(Path(__file__).with_name('manager.html')).read_bytes()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'");self.end_headers();self.wfile.write(raw);return
            self.authorize()
            if method=='GET':
                if path=='/api/packages':value=registry.list()
                elif path=='/api/jobs':value=registry.jobs()
                elif path=='/api/catalog':value=read_json(registry.root/'catalog.json')['payload'] if (registry.root/'catalog.json').exists() else {'resources':[]}
                elif path=='/api/status':value={'repository':str(registry.root),'excluded':['FAM','PED','dbNSFP'],'catalogConfigured':bool(manager.catalog_url),'activePackages':len(registry.list(True))}
                elif path=='/api/tasks':value=[p.name for p in (registry.root/'tasks').iterdir() if (p/'results.sqlite').is_file()]
                elif path.startswith('/api/tasks/'):
                    from .local_results import read_result
                    parts=path.split('/');task=checked_name(parts[3]);task_root=contained(registry.root/'tasks',registry.root/'tasks'/task);value=read_result(task_root,parts[4:])
                else:self.reply(404,{'error':'Unknown route'});return
                self.reply(200,value);return
            if path=='/api/upload':
                name=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('name',[''])[0]
                extension=next((x for x in ['.vcf.gz','.bed.gz','.gtf.gz','.vcf','.bed','.gtf','.tsv'] if name.lower().endswith(x)),None)
                if extension is None:raise ValueError('Supported sources: VCF/BED/GTF/TSV; no FAM/PED/dbNSFP')
                size=int(self.headers.get('Content-Length','0'))
                if size<1 or size>500*1024**2 or size>shutil.disk_usage(manager.uploads).free-128*1024**2:raise ValueError('Upload byte/disk budget exceeded')
                with manager.upload_lock:
                    if manager.reserved_upload_bytes+size>shutil.disk_usage(manager.uploads).free-128*1024**2:raise ValueError('Upload reservation budget busy')
                    manager.reserved_upload_bytes+=size
                upload=uuid.uuid4().hex;target=manager.uploads/(upload+extension);remaining=size
                try:
                    with target.open('xb') as stream:
                        while remaining:
                            block=self.rfile.read(min(remaining,1024*1024))
                            if not block:raise ValueError('Incomplete upload')
                            stream.write(block);remaining-=len(block)
                    atomic_json(manager.uploads/(upload+'.json'),{'path':target.name,'name':name})
                except Exception:target.unlink(missing_ok=True);raise
                finally:
                    with manager.upload_lock:manager.reserved_upload_bytes-=size
                self.reply(201,{'uploadId':upload});return
            value=self.body()
            if path in {'/api/import','/api/annotate'}:
                upload=checked_name(value['uploadId']);metadata=read_json(manager.uploads/(upload+'.json'));source=contained(manager.uploads,manager.uploads/metadata['path'])
                if path=='/api/import':result=manager.submit('import',{'source':str(source),'schema':value['schema']})
                else:
                    refs=value['resources'];assembly=value['assembly']
                    if not isinstance(refs,list) or not 1<=len(refs)<=100:raise ValueError('Select installed resources')
                    result=manager.submit('annotate',{'source':str(source),'resources':refs,'assembly':assembly})
            elif path in {'/api/activate','/api/deactivate','/api/verify','/api/remove'}:
                result=manager.submit(path.rsplit('/',1)[1],{'reference':value['reference']})
            elif path=='/api/sync':
                if not manager.catalog_url or not manager.public_key:raise ValueError('Catalog trust is configured only by CLI operator')
                result=manager.submit('sync',{'url':manager.catalog_url,'publicKey':manager.public_key,'keyId':manager.key_id,'hosts':manager.hosts,'allowLoopback':manager.allow_loopback})
            elif path=='/api/install':result=manager.submit('install',{'digest':value['digest'],'publicKey':manager.public_key,'keyId':manager.key_id,'hosts':manager.hosts,'allowLoopback':manager.allow_loopback})
            elif path=='/api/repair':result=registry.finish_deletions()
            elif path in {'/api/replay/export','/api/replay/import'}:
                raise ValueError('Replay export/import is CLI-only until operator key and upload staging are configured')
            else:self.reply(404,{'error':'Unknown route'});return
            self.reply(202 if isinstance(result,dict) and 'jobId' in result else 200,{'result':result})
        except PermissionError as error:self.reply(403,{'error':str(error)})
        except (ValueError,KeyError,TypeError,FileNotFoundError) as error:self.reply(400,{'error':str(error)})
        except Exception:self.reply(500,{'error':'Local operation failed; check the managed job log'})
        finally:self.server.requests.release()


def serve(registry,port=8765,host='127.0.0.1',catalog_url=None,public_key=None,key_id=None,hosts=None,allow_loopback=False):
    manager=Manager(registry,catalog_url,public_key,key_id,hosts,allow_loopback)
    server=LocalServer((host,port),manager)
    print(server.origin+'/#token='+manager.token,flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close();manager.close()
