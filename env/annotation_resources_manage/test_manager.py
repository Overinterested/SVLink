"""Run: python -m unittest discover -s env/annotation_resources_manage -v."""
import json
import sqlite3
from pathlib import Path
import tempfile
import threading
import time
import urllib.request
import urllib.error
import unittest
from resource_manager import preview, build, discover, linkage, Registry, ResourceManager, ResourceHandler, LocalServer


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / 'point.tsv'
        self.source.write_text('# test\ncontig\tstartPos\tID\tPValue\tn\nchr2\t20\trs1\t1e-400\t3\nchr1\t12\trs1\t0.1\t2\nchr1\t12\trs1\t0.2\t1\n')
        self.recipe = dict(id='demo', coordinate='local:demo:v1', label='Demo', assembly='GRCh38',
                           model='point', category='gwas', contigs={'chr1':100, 'chr2':100},
                           license={'redistribution':'local-only'}, fieldTypes={'n':'int32'})
        self.reg = Registry(self.root / 'repo')

    def tearDown(self):
        self.tmp.cleanup()

    def test_preview_and_java_ecc_registry_roundtrip(self):
        sample = preview(self.source, self.recipe)
        self.assertEqual('1e-400', sample['rows'][0][3])
        result = build(self.reg, self.source, self.recipe)
        digest = result['digest']
        self.assertEqual(digest, self.reg.verify(digest))
        rows = list(self.reg.query(digest, 'chr1', 12, 12))
        self.assertEqual(2, len(rows))
        self.assertEqual(2, len({r['recordKey'] for r in rows}))
        point = list(self.reg.query(digest, 'chr2', 20, 20))[0]
        detail = self.reg.detail(digest, point['recordKey'])
        self.assertEqual(3,detail['sourceEccRow'])
        self.assertEqual(result['eccSha256'],detail['sourceEccSha256'])
        self.assertEqual('1e-400', detail['parsedAttributes']['PValue'])
        self.assertEqual('3', detail['parsedAttributes']['n'])
        self.assertTrue(Path(result['eccPath']).is_file())
        self.assertEqual({'chr1':'0-1', 'chr2':'2-2'}, result['ranges'])
        self.reg.activate(digest)
        self.assertIn(digest, linkage(self.reg, 'GRCh38')['digests'])
        self.assertEqual([], linkage(self.reg, 'GRCh37')['digests'])
        self.reg.pin('test-task', [digest])
        self.assertRaises(ValueError, self.reg.remove, digest)

    def test_bad_input_and_incremental_discovery(self):
        bad = {**self.recipe, 'contigs':{'chr1':100}}
        self.assertRaises(ValueError, preview, self.source, bad)
        bad = {**self.recipe, 'model':'gene_feature'}
        self.assertRaises(ValueError, preview, self.source, bad)
        cache = self.root / 'discovery.json'
        one = discover([self.root], cache, exclude=[self.reg.root])
        two = discover([self.root], cache, exclude=[self.reg.root])
        self.assertEqual(1, one['changed'])
        self.assertEqual(0, two['changed'])
        self.assertEqual('DISCOVERED', two['files'][0]['status'])
        self.assertNotIn('sha256', two['files'][0])

    def test_coordinate_conversion_and_precision_guard(self):
        self.source.write_text('contig\tstartPos\tendPosition\tID\tPValue\nchr1\t0\t5\tx\t1e-400\n')
        recipe = {**self.recipe, 'model':'interval', 'coordinateSystem':'0-based-half-open', 'fieldTypes':{}}
        self.assertEqual(1, preview(self.source, recipe)['coordinates'][0]['start'])
        recipe['fieldTypes']={'PValue':'float64'}
        self.assertRaises(ValueError, preview, self.source, recipe)

    def test_source_collision_attributes_preserved(self):
        self.source.write_text('contig\tstartPos\tID\tstart\tend\nchr1\t5\tx\ttext-start\ttext-end\n')
        recipe = {**self.recipe, 'fieldTypes':{}}
        result = build(self.reg, self.source, recipe)
        row = next(self.reg.query(result['digest'], 'chr1', 5, 5))
        detail = self.reg.detail(result['digest'], row['recordKey'])
        self.assertEqual('text-start', detail['parsedAttributes']['sourceFields']['start'])

    def test_web_upload_preview_async_build_and_auth(self):
        manager = ResourceManager(self.reg, [str(self.root)])
        server = LocalServer(('127.0.0.1', 0), manager)
        server.RequestHandlerClass = ResourceHandler
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            def api(path, value=None, authorized=True, origin=None):
                headers={'Authorization':'Bearer '+manager.token} if authorized else {}
                if origin:headers['Origin']=origin
                if isinstance(value, bytes):raw=value
                elif value is None:raw=None
                else:raw=json.dumps(value).encode();headers['Content-Type']='application/json'
                with urllib.request.urlopen(urllib.request.Request(server.origin+path,data=raw,headers=headers),timeout=60) as response:
                    return json.load(response)
            for authorized, origin in [(False,None),(True,'https://invalid.example')]:
                try:api('/api/status',None,authorized,origin)
                except urllib.error.HTTPError as error:
                    self.assertEqual(403,error.code);error.close()
                else:self.fail('Expected management authorization failure')
            upload=api('/api/upload?name=point.tsv',self.source.read_bytes())['uploadId']
            sample=api('/api/preview',dict(uploadId=upload,recipe=self.recipe))
            self.assertEqual('1e-400',sample['rows'][0][3])
            response=api('/api/build',dict(uploadId=upload,recipe=self.recipe))
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                job=next(j for j in api('/api/jobs') if j['id']==response['jobId'])
                if job['status'] in ('COMPLETED','FAILED'):break
                time.sleep(.05)
            self.assertEqual('COMPLETED',job['status'],job)
            self.assertEqual(1,len(api('/api/packages')))
            with urllib.request.urlopen(server.origin+'/') as page:
                self.assertIn('Annotation resources',page.read().decode())
                self.assertIn('https://cdnjs.cloudflare.com',page.headers['Content-Security-Policy'])
        finally:
            server.shutdown();server.server_close();manager.close()

    def test_discovery_missing_root_does_not_activate(self):
        result=discover([self.root/'missing'],self.root/'scan.json')
        self.assertTrue(result['errors'])
        self.assertEqual([],self.reg.list(True))

    def test_local_annotation_uses_shared_package_and_equal_query_plans(self):
        from svlink_local.engine import annotate
        ref=build(self.reg,self.source,self.recipe)['digest']
        vcf=self.root/'sv.vcf'
        vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t12\tsv1\tN\t<DEL>\t.\tPASS\tEND=20;SVTYPE=DEL\n')
        results=[]
        for plan in ('indexed','scan'):
            out=self.root/plan
            annotate(self.reg,vcf,out,[ref],plan=plan)
            with sqlite3.connect(out/'results.sqlite') as db:
                results.append(db.execute('SELECT * FROM hits ORDER BY record_key').fetchall())
                self.assertEqual(2,len(results[-1]))
                for (raw,) in db.execute('SELECT json FROM reference_records'):
                    self.assertIn('sharedRef',json.loads(raw))
            self.assertFalse((out/'objects').exists())
        self.assertEqual(*results)

    def test_preview_does_not_replace_full_validation(self):
        self.source.write_text('contig\tstartPos\tID\n'+''.join('chr1\t10\tx\n' for _ in range(20))+'chr1\t101\tbad\n')
        recipe={**self.recipe,'fieldTypes':{}}
        self.assertEqual(20,len(preview(self.source,recipe)['rows']))
        self.assertRaises(ValueError,build,self.reg,self.source,recipe)
        self.assertEqual([],self.reg.list())

    def test_linkage_rejects_inconsistent_reference_dictionaries(self):
        schema=dict(id='one',coordinate='local:one:v1',assembly='GRCh38',model='interval',format='bed',
                    coordinateSystem='0-based-half-open',contigs={'chr1':100},license={'redistribution':'local-only'})
        bed=self.root/'source.bed';bed.write_text('chr1\t0\t10\tx\n')
        first=self.reg.import_resource(bed,schema);self.reg.activate(first)
        second=self.reg.import_resource(bed,{**schema,'id':'two','coordinate':'local:two:v1','contigs':{'chr1':101}})
        self.reg.activate(second)
        self.assertRaises(ValueError,linkage,self.reg,'GRCh38')


if __name__ == '__main__':
    unittest.main()
