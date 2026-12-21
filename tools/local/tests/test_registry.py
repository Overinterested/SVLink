import json
import tempfile
import unittest
from pathlib import Path
from svlink_local.registry import Registry


def schema(model='interval',fmt='bed',resource='custom',version='1'):
    return dict(id=resource,coordinate='local:'+resource+':'+version,model=model,format=fmt,assembly='GRCh38',coordinateSystem='0-based-half-open' if fmt=='bed' else '1-based-inclusive',contigs={'chr1':1000000,'chr2':1000000},aliases={'1':'chr1'},license={'redistribution':'allowed'})

class RegistryTests(unittest.TestCase):
 def test_managed_reader_live_siblings_and_killed_process_recovery(self):
    import subprocess,sys,os
    ref=self.resource();key=next(self.registry.query(ref,'1',501,501))['recordKey']
    script="from svlink_local.registry import Registry\nimport sys,time\nr=Registry(sys.argv[1]);s=r.detail_session();s.detail(sys.argv[2],sys.argv[3]);print(s.owner,flush=True);time.sleep(60)"
    process=subprocess.Popen([sys.executable,'-c',script,str(self.registry.root),ref,key],stdout=subprocess.PIPE,text=True)
    try:
        owner=process.stdout.readline().strip();self.assertTrue(owner.startswith('read-v2-'))
        self.registry.reap_read_pins()
        with self.registry.detail_session() as first,self.registry.detail_session() as second:
            first.detail(ref,key);second.detail(ref,key);self.registry.reap_read_pins()
            with self.registry.db() as db:self.assertEqual(3,db.execute('SELECT count(*) FROM pins').fetchone()[0])
        process.kill();process.wait(timeout=5);self.registry.reap_read_pins()
        with self.registry.db() as db:self.assertEqual(0,db.execute('SELECT count(*) FROM pins').fetchone()[0])
        self.registry.remove(ref)
    finally:
        if process.poll() is None:process.kill();process.wait(timeout=5)
        process.stdout.close()
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.registry=Registry(self.root/'repo')
 def tearDown(self): self.tmp.cleanup()
 def resource(self):
    path=self.root/'intervals.bed';path.write_text('chr1\t0\t100000\tlong\nchr1\t500\t501\tsame\nchr1\t500\t501\tsame\nchr2\t5\t10\tother\n')
    return self.registry.import_resource(path,schema())
 def test_index_matches_scan_for_long_crossing_and_duplicate_occurrences(self):
    ref=self.resource();rows=list(self.registry.query(ref,'1',501,501));truth=list(self.registry.query(ref,'1',501,501,'scan'))
    self.assertEqual(rows,truth);self.assertEqual(3,len(rows));self.assertEqual(3,len({r['recordKey'] for r in rows}))
    self.assertEqual('long',self.registry.detail(ref,rows[0]['recordKey'])['recordId']);self.assertEqual(ref,self.registry.verify(ref))
 def test_versions_pins_activation_and_conflicting_coordinate(self):
    ref=self.resource();self.registry.pin('task1',[ref]);self.assertRaises(ValueError,self.registry.remove,ref)
    self.registry.release('task1');self.registry.activate(ref);self.assertRaises(ValueError,self.registry.remove,ref)
    path=self.root/'changed.bed';path.write_text('chr1\t0\t2\tchanged\n')
    self.assertRaises(ValueError,self.registry.import_resource,path,schema())
    new=self.registry.import_resource(path,schema(version='2'));self.registry.activate(new)
    self.registry.remove(ref);self.assertRaises(ValueError,self.registry.resolve,ref)
 def test_empty_bad_contig_out_of_bounds_and_excluded_models_fail(self):
    for data in ('','chrX\t0\t1\tid\n','chr1\t0\t1000001\tid\n'):
        p=self.root/'bad.bed';p.write_text(data);self.assertRaises(ValueError,self.registry.import_resource,p,schema())
    p=self.root/'bad.bed';p.write_text('chr1\t0\t1\tid\n')
    self.assertRaises(ValueError,self.registry.import_resource,p,schema(resource='dbNSFP'))
    self.assertRaises(ValueError,self.registry.import_resource,p,schema(model='allele'))
    self.assertEqual([],self.registry.list())
 def test_complete_gene_features_stay_in_resource(self):
    p=self.root/'genes.gtf';p.write_text('chr1\tt\tgene\t10\t100\t.\t+\t.\tgene_id "g.1";\nchr1\tt\ttranscript\t10\t100\t.\t+\t.\tgene_id "g.1"; transcript_id "t.2";\nchr1\tt\texon\t10\t20\t.\t+\t.\tgene_id "g.1"; transcript_id "t.2";\nchr1\tt\texon\t80\t100\t.\t+\t.\tgene_id "g.1"; transcript_id "t.2";\n')
    ref=self.registry.import_resource(p,schema(model='gene_feature',fmt='gtf'))
    self.assertEqual(2,len(list(self.registry.query(ref,'chr1',50,50))))
    self.assertEqual(4,self.registry.resolve(ref)[2]['recordCount'])
 def test_unknown_contig_policy_is_explicit_and_excluding(self):
    p=self.root/'bad.bed';p.write_text('chrNotInDictionary\t0\t2\ta\n');bad=schema();bad['unknownContigPolicy']='invalid'
    self.assertRaises(ValueError,self.registry.import_resource,p,bad)
    p.write_text('chrNotInDictionary\t0\t2\ta\nchr1\t0\t2\tb\n');skipping=schema();skipping['unknownContigPolicy']='exclude'
    package=self.registry.import_resource(p,skipping)
    record=next(self.registry.query(package,'chr1',2,2))
    self.assertEqual('b',record['recordId']);self.assertEqual(2,record['sourceLine'])
 def test_tampered_payload_and_digest_paths_rejected(self):
    ref=self.resource();_,folder,_=self.registry.resolve(ref)
    with (folder/'details.bin').open('ab') as stream: stream.write(b'corrupt')
    self.assertRaises(ValueError,self.registry.verify,ref)
    self.assertRaises(ValueError,self.registry.resolve,'../../secret')

class EngineTests(RegistryTests):
 def test_index_and_scan_reports_equal_hits_without_local_details(self):
    from svlink_local.engine import annotate
    ref=self.resource();p=self.root/'sites.vcf';p.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t501\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=501\n1\t900000\tzero\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=900001\n')
    import sqlite3
    for plan in ('indexed','scan'):annotate(self.registry,p,self.root/plan,[ref],plan=plan)
    with sqlite3.connect(self.root/'indexed/results.sqlite') as a,sqlite3.connect(self.root/'scan/results.sqlite') as b:
        self.assertEqual(a.execute('SELECT * FROM hits ORDER BY record_key').fetchall(),b.execute('SELECT * FROM hits ORDER BY record_key').fetchall())
        self.assertEqual(2,a.execute('SELECT count(*) FROM variants').fetchone()[0])
        self.assertEqual(3,a.execute('SELECT count(*) FROM hits').fetchone()[0])
        for row in a.execute('SELECT json FROM reference_records'):
            self.assertIn('sharedRef',json.loads(row[0]));self.assertNotIn('objectRef',json.loads(row[0]))
    self.assertFalse((self.root/'indexed/objects').exists());self.assertFalse((self.root/'indexed/raw').exists())

class RegistrySafetyTests(RegistryTests):
 def test_read_iterator_pin_and_traversal_job(self):
    ref=self.resource();iterator=self.registry.query(ref,'chr1',1,1000);next(iterator)
    self.assertRaises(ValueError,self.registry.remove,ref);iterator.close();self.registry.remove(ref)
    p=self.root/'test.bed';p.write_text('chr1\t0\t2\ta\n')
    self.assertRaises(ValueError,self.registry.import_resource,p,schema(),job_id='../escaped')
    self.assertFalse((self.registry.root/'escaped').exists())
 def test_coordinate_declaration_large_record_and_orphan_gene_rejected(self):
    p=self.root/'test.bed';p.write_text('chr1\t0\t2\ta\n');bad=schema();bad['coordinateSystem']='1-based-inclusive'
    self.assertRaises(ValueError,self.registry.import_resource,p,bad)
    p.write_text('chr1\t0\t2\t'+'x'*550000+'\n');self.assertRaises(ValueError,self.registry.import_resource,p,schema())
    p=self.root/'bad.gtf';p.write_text('chr1\tt\texon\t10\t20\t.\t+\t.\tgene_id "g"; transcript_id "t";\n')
    self.assertRaises(ValueError,self.registry.import_resource,p,schema(model='gene_feature',fmt='gtf'))

class GeneContractTests(RegistryTests):
 def test_missing_feature_ecc_and_opposite_strand_are_rejected(self):
    p=self.root/'bad.jsonl';p.write_text('{"contig":"chr1","start":1,"end":2}\n')
    self.assertRaises(ValueError,self.registry.import_resource,p,schema('gene_feature','ecc'))
    p=self.root/'strand.gtf';p.write_text('chr1\tt\tgene\t1\t100\t.\t+\t.\tgene_id "g";\nchr1\tt\ttranscript\t1\t100\t.\t-\t.\tgene_id "g"; transcript_id "t";\nchr1\tt\texon\t1\t10\t.\t+\t.\tgene_id "g"; transcript_id "t";\n')
    self.assertRaises(ValueError,self.registry.import_resource,p,schema('gene_feature','gtf'))
 def test_deletion_tombstone_blocks_pin_and_recovers(self):
    ref=self.resource()
    with self.registry.db() as db:db.execute('INSERT INTO deletions VALUES(?)',(ref,))
    self.assertRaises(ValueError,self.registry.pin,'task',[ref])
    self.registry.finish_deletions();self.assertRaises(ValueError,self.registry.resolve,ref)

class DetailSessionTests(unittest.TestCase):
 def test_ecc_json_attributes_survive_import_and_export_projection(self):
    from svlink_report_export.annotation_export import attributes
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);registry=Registry(root/'repo');source=root/'source.jsonl'
        raw=json.dumps({'AF':'0.125','SVTYPE':'DEL','DESC':'source description','custom':[1,2]})
        source.write_text(json.dumps(dict(contig='chr1',start=10,end=20,source_record_id='ref1',attributes=raw))+'\n')
        digest=registry.import_resource(source,schema('sv_event','ecc'))
        record=next(registry.query(digest,'chr1',15,15))
        detail=registry.detail(digest,record['recordKey'])
        self.assertEqual('DEL',detail['referenceType'])
        self.assertEqual(raw,detail['rawAttributes'])
        self.assertEqual('0.125',attributes(detail)['AF'])
        self.assertEqual([1,2],attributes(detail)['custom'])

 def test_shared_session_preserves_details_and_pins_until_exception_exit(self):
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);registry=Registry(root/'repo');source=root/'a.bed';source.write_text('chr1\t0\t10\ta\nchr1\t10\t20\tb\n')
        digest=registry.import_resource(source,schema());keys=[r['recordKey'] for r in registry.query(digest,'chr1',1,20)]
        with self.assertRaisesRegex(RuntimeError,'cancelled'):
            with registry.detail_session() as session:
                self.assertEqual(['a','b'],[session.detail(digest,k)['recordId'] for k in keys])
                with registry.db() as db:self.assertEqual(1,db.execute('SELECT count(*) FROM pins').fetchone()[0])
                with self.assertRaisesRegex(ValueError,'pinned'):registry.remove(digest)
                raise RuntimeError('cancelled')
        with registry.db() as db:self.assertEqual(0,db.execute('SELECT count(*) FROM pins').fetchone()[0])
        registry.remove(digest)
