import base64
import hashlib
import http.server
import json
import socket
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from svlink_local.common import atomic_json
from svlink_local.registry import Registry
from svlink_local.signing import keygen,sign,verify
from svlink_local.catalog import publish,sync,install
from svlink_local.download import download
from svlink_local.server import Manager,LocalServer
from test_registry import schema

class CatalogTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.reg=Registry(self.root/'repo')
    self.private=self.root/'private.pem';self.public=self.root/'public.pem';keygen(self.private,self.public)
 def tearDown(self):self.tmp.cleanup()
 def test_signature_tamper_and_catalog_install_roundtrip(self):
    p=self.root/'x.bed';p.write_text('chr1\t0\t2\tx\n');ref=self.reg.import_resource(p,schema())
    target=self.root/'site'
    class Files(http.server.SimpleHTTPRequestHandler):
        def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(target),**kwargs)
        def log_message(self,*args):pass
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Files);threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}'
    try:
        publish(self.reg,[ref],target,url,self.private,'test')
        another=Registry(self.root/'another');sync(another,url+'/catalog.json',self.public,'test',['127.0.0.1'],True)
        self.assertEqual(ref,install(another,ref,self.public,'test',['127.0.0.1'],allow_loopback=True));self.assertEqual(ref,another.verify(ref))
        envelope=json.loads((target/'catalog.json').read_text());envelope['payload']['resources'][0]['id']='tamper'
        self.assertRaises(ValueError,verify,envelope,self.public,'test')
    finally:server.shutdown();server.server_close()
 def test_resume_strong_etag(self):
    data=b'abcde'*10000;sha=hashlib.sha256(data).hexdigest();ranges=[]
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            start=int(self.headers.get('Range','bytes=0-').split('=')[1].split('-')[0]);ranges.append(start)
            self.send_response(206 if start else 200);self.send_header('ETag','"v1"');self.send_header('Content-Length',str(len(data)-start))
            if start:self.send_header('Content-Range',f'bytes {start}-{len(data)-1}/{len(data)}')
            self.end_headers();self.wfile.write(data[start:])
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}/resource'
    target=self.root/'download.zip';target.with_suffix('.zip.part').write_bytes(data[:1000]);atomic_json(target.with_suffix('.zip.resume.json'),dict(url=url,sha256=sha,size=len(data),etag='"v1"'))
    try:
        download(url,target,sha,len(data),['127.0.0.1'],allow_loopback=True);self.assertEqual([1000],ranges);self.assertEqual(data,target.read_bytes())
    finally:server.shutdown();server.server_close()
 def test_local_api_requires_token_host_and_origin(self):
    manager=Manager(self.reg);server=LocalServer(('127.0.0.1',0),manager);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        def request(headers):return urllib.request.urlopen(urllib.request.Request(server.origin+'/api/packages',headers=headers))
        self.assertRaises(urllib.error.HTTPError,request,{})
        self.assertRaises(urllib.error.HTTPError,request,{'Authorization':'Bearer '+manager.token,'Origin':'https://evil.example'})
        self.assertRaises(urllib.error.HTTPError,request,{'Authorization':'Bearer '+manager.token,'Host':'evil.example'})
        with request({'Authorization':'Bearer '+manager.token}) as response:self.assertEqual([],json.load(response))
        with urllib.request.urlopen(server.origin+'/') as response:self.assertIn('SVLINK Resource Manager',response.read().decode())
    finally:server.shutdown();server.server_close();manager.close()
 def test_job_submission_failure_releases_slot(self):
    from unittest.mock import patch
    manager=Manager(self.reg)
    try:
        with patch('svlink_local.server.atomic_json',side_effect=OSError('disk full')):
            for _ in range(20):self.assertRaises(OSError,manager.submit,'verify',{'reference':'missing'})
        acquired=0
        while manager.slots.acquire(blocking=False):acquired+=1
        self.assertEqual(16,acquired)
        for _ in range(acquired):manager.slots.release()
    finally:manager.close()
