import json
import sqlite3
import unittest
from svlink_report_export.build_full_report import schema


class CompactStorageTest(unittest.TestCase):
    def test_reference_payloads_are_deduplicated_and_view_is_lossless(self):
        from svlink_report_export.compact_storage import compact_index, INDEX_SCHEMA
        db=sqlite3.connect(':memory:');schema(db)
        db.execute("INSERT INTO variants(variant_key,ordinal,json) VALUES('v1',1,'{}')")
        db.execute("INSERT INTO resources VALUES('gwas',?)", (json.dumps(dict(id='gwas',label='GWAS')),))
        payload=dict(recordKey='r1',resourceId='gwas',resource='GWAS',recordId='rs1',parsedAttributes={'P': '1E-9'})
        for key in ('r1','r2'):
            value=dict(payload);value['recordKey']=key
            db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(key,'gwas','GWAS','rs1',json.dumps(value,separators=(',',':'))))
        value=dict(payload);value['recordKey']='r3';value['recordId']='rs2';value['parsedAttributes']={'P':'2E-9'}
        db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',('r3','gwas','GWAS','rs2',json.dumps(value,separators=(',',':'))))
        db.executemany('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',[('v1','r1','main',1,.1,.1,.1,'calculated',1,1,''),('v1','r2','main',1,.1,.1,.1,'calculated',1,1,''),('v1','r3','main',1,.1,.1,.1,'calculated',1,1,'')])
        compact_index(db)
        self.assertEqual(2,db.execute('SELECT count(*) FROM _record_payloads').fetchone()[0])
        self.assertEqual(INDEX_SCHEMA, json.loads(db.execute("SELECT json FROM metadata WHERE key='indexSchema'").fetchone()[0]))
        self.assertEqual(3,db.execute('SELECT count(*) FROM reference_records').fetchone()[0])
        self.assertEqual({'r1','r2','r3'},{row[0] for row in db.execute('SELECT record_key FROM reference_records')})

    def test_legacy_queries_keep_duplicate_relations_nulls_and_exact_metrics(self):
        from svlink_report_export.compact_storage import compact_index
        db = sqlite3.connect(':memory:'); schema(db)
        db.execute("INSERT INTO variants(variant_key,ordinal,json) VALUES('v1',1,'{}')")
        db.execute("INSERT INTO resources VALUES('gwas',?)", (json.dumps(dict(id='gwas',label='GWAS',release='r1',assembly='GRCh38')),))
        for key, study in [('b','PMID2'),('a','PMID1')]:
            detail=dict(recordKey=key,resourceId='gwas',resource='GWAS',recordId='rs1',release='r1',assembly='GRCh38',geneId=None,sourceEccRow=3 if key=='a' else 4,sharedRef=dict(packageDigest='a'*64,recordKey=key))
            db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(key,'gwas','GWAS','rs1',json.dumps(detail)))
        rows=[('v1','a','01',3,.5,.25,.25,'calculated',None,1,''),('v1','a','01',3,.5,.25,.25,'calculated',None,1,''),('v1','b','2',None,None,None,None,'point',0,0,'type_mismatch')]
        db.executemany('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',rows)
        expected=db.execute('SELECT * FROM hits ORDER BY rowid').fetchall()
        refs={r[0]:json.loads(r[1]) for r in db.execute('SELECT record_key,json FROM reference_records')}
        compact_index(db)
        self.assertEqual(expected,db.execute('SELECT * FROM hits').fetchall())
        self.assertEqual(refs,{r[0]:json.loads(r[1]) for r in db.execute('SELECT record_key,json FROM reference_records')})
        self.assertEqual([('rs1',2)],db.execute("SELECT r.record_id,count(*) FROM hits h JOIN reference_records r ON h.record_key=r.record_key WHERE h.variant_key='v1' AND h.retained=1 GROUP BY r.record_id").fetchall())
        self.assertEqual(1,db.execute("SELECT count(*) FROM hits WHERE retained=0 AND bp IS NULL AND sub_event='2'").fetchone()[0])
        plan=' '.join(str(r) for r in db.execute("EXPLAIN QUERY PLAN SELECT * FROM hits WHERE variant_key='v1' AND retained=1"))
        self.assertIn('hits_variant',plan)
        self.assertNotIn('SCAN h',plan)

    def test_dangling_relation_fails_without_replacing_legacy_tables(self):
        from svlink_report_export.compact_storage import compact_index
        db=sqlite3.connect(':memory:');schema(db)
        db.execute("INSERT INTO hits(variant_key,record_key) VALUES('missing','missing')")
        with self.assertRaisesRegex(ValueError,'closure'):compact_index(db)
        self.assertEqual(1,db.execute('SELECT count(*) FROM hits').fetchone()[0])

    def test_integrity_failure_rolls_back_before_compact_index_can_be_published(self):
        from unittest.mock import patch
        from svlink_report_export import compact_storage
        db=sqlite3.connect(':memory:');schema(db)
        db.execute("INSERT INTO variants(variant_key,ordinal,json) VALUES('v1',1,'{}')")
        db.execute("INSERT INTO resources VALUES('gwas',?)", (json.dumps(dict(id='gwas',label='GWAS')),))
        db.execute("INSERT INTO reference_records VALUES(?,?,?,?,?)",('r1','gwas','GWAS','rs1',json.dumps(dict(recordKey='r1',recordId='rs1',resourceId='gwas',resource='GWAS'))))
        db.execute("INSERT INTO hits(variant_key,record_key) VALUES('v1','r1')")
        with patch.object(compact_storage,'_require_integrity',side_effect=ValueError('integrity check failed')):
            with self.assertRaisesRegex(ValueError,'integrity'):
                compact_storage.compact_index(db)
        self.assertEqual(1,db.execute('SELECT count(*) FROM hits').fetchone()[0])
        self.assertEqual(1,db.execute('SELECT count(*) FROM reference_records').fetchone()[0])
        self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='_hits'").fetchone())


if __name__=='__main__':unittest.main()
