#!/usr/bin/env python3
"""Serve one local report with complete indexed exports, bound to loopback only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
from contextlib import closing
import shutil
import threading
from urllib.parse import urlsplit, parse_qs
import uuid

from svlink_report_export.annotation_export import export_fields
from svlink_report_export.export_results import export_table, license_preflight
from svlink_report_export.genome_locus import genome_locus, reference_record, reference_matches
from svlink_report_export.object_store import detail_record, reference_session


class ReportServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, report, database, port=8895, repository=None):
        self.report = Path(report).resolve()
        self.database = Path(database).resolve()
        if not (self.report/'index.html').is_file() or not self.database.is_file():
            raise ValueError('Report index.html and complete task results.sqlite are required')
        self.repository = repository
        self.policy_lock = threading.Lock()
        self.legacy_detail_fingerprint = None
        self.score_source = None
        manifest_file = self.report/'data/manifest.json'
        manifest = json.loads(manifest_file.read_text()) if manifest_file.is_file() else {}
        scores = [r for r in manifest.get('specializedResources', [])
                  if r.get('kind')=='CONSERVATION_SCORE' and r.get('status')=='SUCCEEDED']
        score_database = self.report.parent/'conservation.sqlite'
        if scores and score_database.is_file():
            self.score_source = dict(path=score_database, resources=scores)
        self.token = secrets.token_urlsafe(32)
        self.jobs, self.lock = {}, threading.Lock()
        self.slots = threading.BoundedSemaphore(8)
        self.read_slots = threading.BoundedSemaphore(8)
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.check_reference_policy()
        super().__init__(('127.0.0.1', port), Handler)

    def check_reference_policy(self):
        # Legacy snapshots have no installed policy dependency. Reuse their
        # full compatibility check only while the immutable SQLite is unchanged.
        with self.policy_lock:
            stat = self.database.stat()
            identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            if identity == self.legacy_detail_fingerprint:
                return
            license_preflight(self.database, 'detail', self.repository)
            with closing(sqlite3.connect(self.database.as_uri()+'?mode=ro', uri=True)) as db:
                tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                row=db.execute("SELECT json FROM metadata WHERE key='manifest'").fetchone() if 'metadata' in tables else None
                manifest=json.loads(row[0]) if row else {}
            after=self.database.stat()
            if (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=identity:
                raise ValueError('Task database changed during policy verification')
            if manifest.get('storageSchemaVersion') not in (4,5):
                self.legacy_detail_fingerprint=identity

    def create_export(self, request):
        if not self.slots.acquire(blocking=False):
            raise ValueError('Export queue is full; wait for the current export')
        job_id = uuid.uuid4().hex
        with self.lock:
            self.jobs[job_id] = dict(id=job_id, status='QUEUED')
        def work():
            try:
                with self.lock: self.jobs[job_id]['status'] = 'RUNNING'
                output = self.database.parent/'local-exports'/job_id
                artifact = export_table(self.database, output, 'tsv.gz', request, self.repository, self.score_source)
                with self.lock: self.jobs[job_id].update(status='COMPLETED', path=str(artifact), sizeBytes=artifact.stat().st_size)
            except Exception as error:
                with self.lock: self.jobs[job_id].update(status='FAILED', error=str(error))
            finally: self.slots.release()
        self.executor.submit(work)
        return dict(id=job_id, status='QUEUED')

    def server_close(self):
        super().server_close()
        self.executor.shutdown(wait=True)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(args[2].report), **kwargs)

    def log_message(self, *args):
        pass

    def json(self, value, status=200):
        raw = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store'); self.send_header('Content-Length', str(len(raw)))
        self.end_headers(); self.wfile.write(raw)

    def authorized(self):
        expected = 'http://127.0.0.1:' + str(self.server.server_port)
        if self.headers.get('Host') != expected.removeprefix('http://'):
            self.json(dict(error='Invalid local host'), 403); return False
        if self.headers.get('Origin') not in (None, expected):
            self.json(dict(error='Cross-origin export is not allowed'), 403); return False
        if self.headers.get('X-SVLINK-Export-Token') != self.server.token:
            self.json(dict(error='Local export token required'), 403); return False
        return True

    def do_GET(self):
        if not urlsplit(self.path).path.startswith('/export-api/'):
            return self.get_response()
        if not self.server.read_slots.acquire(blocking=False):
            return self.json(dict(error='Result readers are busy; retry shortly'),429)
        try:
            return self.get_response()
        finally:
            self.server.read_slots.release()

    def get_response(self):
        route = urlsplit(self.path).path
        if route.startswith('/export-api/'):
            if not self.authorized(): return
            try:
                if route in ('/export-api/records', '/export-api/point-records'):
                    if route == '/export-api/point-records': self.server.check_reference_policy()
                    args=parse_qs(urlsplit(self.path).query)
                    return self.json(reference_matches(self.server.database,args.get('variantKey',[''])[0],
                        args.get('resource',[''])[0],int(args.get('page',['1'])[0]),int(args.get('pageSize',['100'])[0]),
                        include_attributes=route == '/export-api/point-records',repository=self.server.repository))
                if route == '/export-api/record':
                    self.server.check_reference_policy()
                    args=parse_qs(urlsplit(self.path).query)
                    if args.get('variantKey'):
                        return self.json(reference_record(self.server.database,args['variantKey'][0],args.get('resource',[''])[0],
                            args.get('recordId',[''])[0],args.get('recordKey',[None])[0],args.get('sourceEccRow',[None])[0],
                            repository=self.server.repository,sub_event=args.get('subEvent',[None])[0]))
                    key=args.get('recordKey',[''])[0]
                    with closing(sqlite3.connect(self.server.database.as_uri()+'?mode=ro',uri=True)) as db:
                        row=db.execute('SELECT json FROM reference_records WHERE record_key=?',(key,)).fetchone()
                    if not row:return self.json(dict(error='Reference record not found'),404)
                    with reference_session(self.server.repository) as reader:
                        return self.json(detail_record(self.server.database.parent,json.loads(row[0]),reader))
                if route == '/export-api/genome-locus':
                    args=parse_qs(urlsplit(self.path).query)
                    return self.json(genome_locus(self.server.database,args.get('variantKey',[''])[0],
                        args.get('resource',[None])[0],int(args.get('page',['1'])[0]),int(args.get('pageSize',['100'])[0])))
                if route == '/export-api/fields':
                    return self.json(export_fields(self.server.database, self.server.repository, self.server.score_source))
                parts = route.strip('/').split('/')
                job_id = parts[2] if len(parts) in (3,4) and parts[1]=='exports' else ''
                with self.server.lock: job = dict(self.server.jobs.get(job_id, {}))
                if not job: return self.json(dict(error='Export not found'), 404)
                if len(parts)==3: return self.json({k:v for k,v in job.items() if k!='path'})
                if parts[3]!='download' or job['status']!='COMPLETED':
                    return self.json(dict(error='Export is not complete'), 409)
                path = Path(job['path'])
                self.send_response(200); self.send_header('Content-Type','application/gzip')
                self.send_header('Content-Length',str(path.stat().st_size))
                self.send_header('Content-Disposition','attachment; filename="variants.tsv.gz"')
                self.end_headers()
                with path.open('rb') as stream: shutil.copyfileobj(stream,self.wfile)
                return
            except (OSError, ValueError, sqlite3.Error) as error:
                return self.json(dict(error=str(error)),400)
        if route.startswith('/data/loci/') and self.server.repository:
            parts=route.strip('/').split('/')
            if len(parts)==4 and parts[2] in ('gencode','refseq') and parts[3].endswith('.json'):
                self.server.check_reference_policy()
                with closing(sqlite3.connect(self.server.database.as_uri()+'?mode=ro',uri=True)) as db:
                    row=db.execute("SELECT json FROM metadata WHERE key='manifest'").fetchone()
                digest=json.loads(row[0]).get('sharedLoci',{}).get(parts[2]) if row else None
                if digest:
                    try:
                        with reference_session(self.server.repository) as reader:return self.json(reader.locus(digest,parts[3][:-5]))
                    except ValueError:return self.send_error(404)
        path = Path(self.translate_path(route)).resolve()
        if not path.is_relative_to(self.server.report):
            return self.send_error(403)
        if route in ('/','/index.html'):
            config = dict(base='/export-api',token=self.server.token)
            html = (self.server.report/'index.html').read_text()
            html = html.replace('</head>','<script>window.__SVLINK_EXPORT_API__='+json.dumps(config)+';</script></head>')
            raw = html.encode()
            self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store')
            self.end_headers(); self.wfile.write(raw); return
        return super().do_GET()

    def do_POST(self):
        if not self.authorized(): return
        if urlsplit(self.path).path != '/export-api/exports':
            return self.json(dict(error='Not found'),404)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=2*1024*1024: raise ValueError('Invalid export request size')
            request=json.loads(self.rfile.read(size))
            if not isinstance(request,dict): raise ValueError('Expected an export object')
            if not isinstance(request.get('annotationColumns'),list) or not request['annotationColumns']:
                raise ValueError('Select annotation attributes')
            if not isinstance(request.get('variantKeys'),list): raise ValueError('Selected input record keys are required')
            self.json(self.server.create_export(request),202)
        except (ValueError, TypeError) as error:
            self.json(dict(error=str(error)),400)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--database',type=Path,required=True)
    p.add_argument('--repository',type=Path)
    p.add_argument('--port',type=int,default=8895)
    args=p.parse_args()
    try: server=ReportServer(args.report,args.database,args.port,args.repository)
    except OSError: server=ReportServer(args.report,args.database,0,args.repository)
    print('[REPORT] http://127.0.0.1:{}/'.format(server.server_port),flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__=='__main__': main()
