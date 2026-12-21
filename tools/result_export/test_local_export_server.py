import csv
import gzip
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from svlink_report_export.build_full_report import schema
from object_store import ObjectWriter, compact_record
from serve_report import ReportServer


class LocalExportServerTest(unittest.TestCase):
    def test_real_export_complete_matches_auth_and_precise_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); report=root/'export';report.mkdir()
            (report/'index.html').write_text('<html><head></head><body>Local report</body></html>')
            (report/'data').mkdir()
            (report/'data/manifest.json').write_text(json.dumps(dict(specializedResources=[dict(
                id='phylop',label='phyloP100way',kind='CONSERVATION_SCORE',status='SUCCEEDED')])) )
            with sqlite3.connect(root/'conservation.sqlite') as scores:
                scores.execute('CREATE TABLE scores(variant_key TEXT,track TEXT,json TEXT,PRIMARY KEY(variant_key,track))')
                scores.execute('INSERT INTO scores VALUES(?,?,?)',('v1','phylop',json.dumps(dict(mean=-.25,coverage=0,status='PARTIAL'))))
            database=root/'results.sqlite'
            with sqlite3.connect(database) as db, ObjectWriter(root) as writer:
                schema(db)
                db.execute('INSERT INTO resources VALUES(?,?)',('g',json.dumps(dict(label='gnomAD',exportAttributes=['AF']))))
                for i in (1,2):
                    v=dict(variantKey='v'+str(i),id='duplicate',chrom='1',start=i,end=i+10,type='DEL',length=11)
                    db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(v['variantKey'],i,i,v['id'],'1',i,i+10,'DEL',11,None,None,json.dumps(v)))
                for i in range(8):
                    r=dict(recordKey='r'+str(i),sourceEccRow=i,recordId='id'+str(i),resourceId='g',parsedAttributes=dict(AF='0.1' if i%2==0 else '0.3'))
                    compact=compact_record(r,writer.put(r))
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(r['recordKey'],'g','gnomAD',r['recordId'],json.dumps(compact)))
                    for sub in ('0','1'):
                        db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1',r['recordKey'],sub,1,1,1,1,'calculated',1,1,''))
            server=ReportServer(report,database,0)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base='http://127.0.0.1:'+str(server.server_port)
            headers={'X-SVLINK-Export-Token':server.token,'Content-Type':'application/json'}
            def request(path,data=None,extra=None):
                return urlopen(Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers={**headers,**(extra or {})}),timeout=10)
            try:
                with urlopen(base) as response:self.assertIn('__SVLINK_EXPORT_API__',response.read().decode())
                with self.assertRaises(HTTPError):urlopen(base+'/export-api/fields')
                with self.assertRaises(HTTPError):request('/export-api/fields',extra={'Origin':'https://other.example'})
                with request('/export-api/record?recordKey=r0') as response:
                    self.assertEqual(json.load(response)['parsedAttributes']['AF'],'0.1')
                with request('/export-api/record?variantKey=v1&resource=g&recordId=id0&recordKey=r0') as response:
                    self.assertEqual(json.load(response)['recordId'],'id0')
                with request('/export-api/records?variantKey=v1&resource=g&pageSize=3') as response:
                    matches=json.load(response)
                    self.assertEqual((matches['total'],len(matches['items']),matches['hasNext']),(8,3,True))
                with request('/export-api/records?variantKey=v1&resource=g&pageSize=3&page=3') as response:
                    matches=json.load(response)
                    self.assertEqual(([r['recordId'] for r in matches['items']],matches['hasNext']),(['id6','id7'],False))
                with request('/export-api/point-records?variantKey=v1&resource=g&pageSize=3') as response:
                    page=json.load(response)
                    self.assertEqual((page['total'],len(page['items'])),(8,3))
                    self.assertEqual(page['items'][0]['parsedAttributes']['AF'],'0.1')
                with self.assertRaises(HTTPError):urlopen(base+'/export-api/point-records?variantKey=v1&resource=g')
                with patch('serve_report.license_preflight') as policy:
                    server.check_reference_policy();server.check_reference_policy()
                    policy.assert_not_called()
                    database.touch()
                    server.check_reference_policy()
                    policy.assert_called_once()
                    with sqlite3.connect(database) as metadata:
                        metadata.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)',('manifest',json.dumps(dict(storageSchemaVersion=4))))
                    policy.reset_mock()
                    server.check_reference_policy();server.check_reference_policy()
                    self.assertEqual(policy.call_count,2,'Shared-resource policy must not reuse the legacy cache')
                    with sqlite3.connect(database) as metadata:
                        metadata.execute('DELETE FROM metadata WHERE key=?',('manifest',))
                with self.assertRaises(HTTPError):request('/export-api/record?variantKey=v2&resource=g&recordId=id0&recordKey=r0')
                for _ in range(8):self.assertTrue(server.read_slots.acquire(blocking=False))
                try:
                    with self.assertRaises(HTTPError) as busy:request('/export-api/fields')
                    self.assertEqual(busy.exception.code,429)
                finally:
                    for _ in range(8):server.read_slots.release()
                with request('/export-api/fields') as response:
                    fields=json.load(response);self.assertTrue(fields[0]['complete']);self.assertIn('AF',fields[0]['attributes'])
                    self.assertIn('mean',next(r for r in fields if r['resourceId']=='phylop')['attributes'])
                body=dict(columns=['variantKey','id'],variantKeys=['v1'],annotationColumns=[dict(resourceId='g',attribute='ID'),dict(resourceId='g',attribute='AF'),dict(resourceId='phylop',attribute='mean'),dict(resourceId='phylop',attribute='coverage')],separator='|')
                with request('/export-api/exports',body) as response:job=json.load(response)
                deadline=time.monotonic()+10
                while job['status'] in ('QUEUED','RUNNING') and time.monotonic()<deadline:
                    time.sleep(.02)
                    with request('/export-api/exports/'+job['id']) as response:job=json.load(response)
                self.assertEqual(job['status'],'COMPLETED',job)
                with request('/export-api/exports/'+job['id']+'/download') as response:raw=gzip.decompress(response.read()).decode()
                rows=list(csv.reader(io.StringIO(raw),delimiter='\t'))
                self.assertEqual(rows[0],['Input record key','SV ID','gnomAD@ID','gnomAD@AF','phyloP100way@mean','phyloP100way@coverage'])
                self.assertEqual(len(rows),2)
                self.assertEqual(rows[1][2],'|'.join('id'+str(i) for i in range(8)))
                self.assertEqual(rows[1][3],'0.1|0.3|0.1|0.3|0.1|0.3|0.1|0.3')
                self.assertEqual(rows[1][4:],['-0.25','0'])
                self.assertEqual(database.exists(),True)
            finally:
                server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
