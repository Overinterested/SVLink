import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from svlink_report_export.build_full_report import schema
from svlink_report_export.genome_locus import reference_matches
from svlink_report_export import point_annotations as points


class PointAnnotationsTest(unittest.TestCase):
    def test_resource_semantics_and_source_values(self):
        self.assertTrue(points.is_point_resource({'id': 'gwas_catalog'}))
        self.assertTrue(points.is_point_resource({'id': 'custom', 'annotationKind': 'point'}))
        self.assertFalse(points.is_point_resource({'id': 'GENCODE', 'start': 10, 'end': 10}))
        row = points.project(dict(recordKey='one', recordId='assoc1', referenceCoordinates=dict(chrom='1', start=10, end=10),
            parsedAttributes={'SNPS': 'rs1', 'P-VALUE': '1E-400', 'OR or BETA': '0', 'DISEASE/TRAIT': '<trait>'}), {'id': 'gwas_catalog'})
        self.assertEqual(row['parsedAttributes']['P-VALUE'], '1E-400')
        self.assertEqual(row['parsedAttributes']['OR or BETA'], '0')
        self.assertEqual(row['recordKey'], 'one')

    def test_page_is_scoped_and_deduplicates_subevents_not_associations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'results.sqlite'
            with sqlite3.connect(path) as db:
                schema(db)
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', ('v1',1,1,'SV1','1',1,100,'DEL',100,None,None,'{}'))
                db.execute('INSERT INTO resources VALUES(?,?)', ('gwas_catalog', json.dumps({'id':'gwas_catalog'})))
                for i in range(27):
                    record=dict(recordKey=f'k{i:02}', recordId='same-rs', sourceEccRow=i, referenceCoordinates=dict(chrom='1',start=10,end=10), parsedAttributes={'SNPS':'rs1','P-VALUE':'1E-400','STUDY ACCESSION':f'GCST{i}'})
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)', (record['recordKey'],'gwas_catalog','GWAS Catalog','same-rs',json.dumps(record)))
                    for sub in ('1','2'):
                        db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)', ('v1',record['recordKey'],sub,1,None,None,None,'anchor',None,1,''))
                bad=dict(recordKey='outside',objectRef={'path':'must-not-be-opened'})
                db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)', ('outside','other','Other','outside',json.dumps(bad)))
                db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)', ('v1','outside','1',1,None,None,None,'anchor',None,1,''))
            page=reference_matches(path,'v1','gwas_catalog',page_size=25,include_attributes=True)
            self.assertEqual((page['total'],len(page['items']),page['hasNext']),(27,25,True))
            self.assertEqual(page['items'][0]['parsedAttributes']['P-VALUE'],'1E-400')
            self.assertEqual(len({r['recordKey'] for r in page['items']}),25)
            tail=reference_matches(path,'v1','gwas_catalog',page=2,page_size=25,include_attributes=True)
            self.assertEqual((len(tail['items']),tail['hasNext']),(2,False))
            output=Path(tmp)/'export';(output/'assets').mkdir(parents=True)
            with sqlite3.connect(path) as db:
                registry=[{'id':'gwas_catalog'}]
                points.write_assets(db,output,registry,Path(tmp))
            self.assertTrue(registry[0]['pointTableAvailable'])
            assets=list((output/'assets/point-records/gwas_catalog').glob('*.js'))
            self.assertEqual(sum(p.read_text().count('"P-VALUE":"1E-400"') for p in assets),27)


if __name__ == '__main__': unittest.main()
