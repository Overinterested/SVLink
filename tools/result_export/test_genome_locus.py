import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from svlink_report_export.build_full_report import schema
from genome_locus import genome_locus, reference_record, reference_matches


class GenomeLocusTest(unittest.TestCase):
    def test_bounded_coordinates_retained_duplicate_subevents_and_zero_hit_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'results.sqlite'
            with sqlite3.connect(path) as db:
                schema(db)
                v=dict(variantKey='v1',id='SV1',chrom='1',start=10,end=50,type='DEL',length=41)
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('v1',1,1,'SV1','1',10,50,'DEL',41,None,None,json.dumps(v)))
                for rid in ('g','empty'):
                    db.execute('INSERT INTO resources VALUES(?,?)',(rid,json.dumps(dict(label=rid,category='known_sv',assembly='GRCh38'))))
                for i in range(105):
                    r=dict(recordKey='r'+str(i),referenceCoordinates=dict(chrom='1',start=i+1,end=i+30),sourceEccRow=i,
                           objectRef=dict(path='missing-object-must-not-be-read'))
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',('r'+str(i),'g','g','ID'+str(i),json.dumps(r)))
                    for sub in ('1','2'):
                        db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1','r'+str(i),sub,1,1,1,1,'calculated',1,int(i<104),''))
            first=genome_locus(path,'v1','g',page_size=10000)
            self.assertEqual((first['total'],len(first['items']),first['hasNext']),(104,100,True))
            self.assertEqual(first['items'][0]['recordId'],'ID0')
            second=genome_locus(path,'v1','g',2)
            self.assertEqual((len(second['items']),second['hasNext']),(4,False))
            matches=reference_matches(path,'v1','g',page_size=1000)
            self.assertEqual((matches['total'],len(matches['items']),matches['hasNext']),(104,100,True))
            self.assertEqual(matches['items'][0]['recordKey'],'r0')
            self.assertEqual(matches['items'][0]['referenceCoordinates']['start'],1)
            self.assertEqual(len(reference_matches(path,'v1','g',2)['items']),4)
            self.assertEqual(reference_matches(path,'v1','empty')['total'],0)
            self.assertEqual(genome_locus(path,'v1','empty')['items'],[])
            with self.assertRaises(ValueError):genome_locus(path,'v1','nonexistent')
            with self.assertRaises(ValueError):genome_locus(path,'missing')

    def test_clicked_record_is_scoped_to_input_and_preserves_duplicate_record_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'results.sqlite'
            with sqlite3.connect(path) as db:
                schema(db)
                for index in (1,2):
                    row=dict(recordKey='key'+str(index),sourceEccRow=index,recordId='same-ID',parsedAttributes={'feature':str(index)})
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(row['recordKey'],'g','gnomAD','same-ID',json.dumps(row)))
                    db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1',row['recordKey'],'1',51,.5,.25,.25,'calculated',1,1,''))
            result=reference_record(path,'v1','g','same-ID',record_key='key2')
            db=sqlite3.connect(path)
            db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('v1',1,1,'sv1','1',1,100,'DEL',100,None,None,'{}'))
            db.commit();db.close()
            self.assertEqual([r['recordKey'] for r in reference_matches(path,'v1','g')['items']],['key1','key2'])
            self.assertEqual(result['parsedAttributes']['feature'],'2')
            self.assertEqual(result['overlap']['bp'],51)
            self.assertEqual(reference_record(path,'v1','g','same-ID',source_row=1)['recordKey'],'key1')
            for args in [('v2','g','same-ID'),('v1','other','same-ID'),('v1','g','missing-ID')]:
                with self.assertRaises(ValueError):reference_record(path,*args)

    def test_same_source_record_has_independently_addressable_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'results.sqlite'
            local = dict(subEvent='local',chrom='1',start=25,end=25,type='BND')
            remote = dict(subEvent='remote',chrom='2',start=150,end=150,type='BND')
            variant = dict(subEvents=[local, remote])
            with sqlite3.connect(path) as db:
                schema(db)
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                           ('v1',1,1,'bnd','1',25,25,'BND',1,None,None,json.dumps(variant)))
                for key in ('ref1','ref2'):
                    record = dict(recordKey=key,recordId='rs1',referenceCoordinates=dict(chrom='2',start=150,end=150))
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',
                               (key,'gwas','GWAS','rs1',json.dumps(record)))
                for key, event, bp, retained in [('ref1','local',1,1),('ref1','remote',2,1),
                                                  ('ref2','local',3,1),('ref2','remote',4,0)]:
                    db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                               ('v1',key,event,bp,1,1,1,'calculated',1,retained,''))
            result = reference_matches(path,'v1','gwas')
            self.assertEqual(result['total'], 2)
            self.assertEqual([[m['subEvent'] for m in r['matches']] for r in result['items']],
                             [['local','remote'],['local']])
            record = reference_record(path,'v1','gwas','rs1',record_key='ref1',sub_event='remote')
            self.assertEqual(record['inputCoordinates'], remote)
            self.assertEqual(record['overlap']['bp'], 2)
            with self.assertRaises(ValueError):
                reference_record(path,'v1','gwas','rs1',record_key='ref2',sub_event='remote')


if __name__=='__main__':unittest.main()
