import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from svlink_report_export.build_full_report import dump, offline_summary_assets, schema
from object_store import ObjectWriter, compact_record


def assignment(path):
    return json.loads(path.read_text().split('=',1)[1].rstrip(';'))


def details(path):
    text=path.read_text()
    return json.loads(text.split('||{},',1)[1][:-2])


class SummaryStreamingTest(unittest.TestCase):
    def test_chunks_preserve_counts_distinct_ids_primary_details_and_input_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);output=root/'export';db=sqlite3.connect(':memory:');schema(db)
            for i in range(1,254):
                # The stable key order deliberately differs from ordinal order.
                key='key-{:04d}'.format(300-i)
                variant=dict(variantKey=key,id='same-display-id',ordinal=i,chrom='chr1',start=i,end=i+1,type='DEL')
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                           (key,i,i,variant['id'],'chr1',i,i+1,'DEL',2,None,None,dump(variant)))
                if i!=3:
                    db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',(key,'r0','main',1,1,1,1,'calculated',1,1,''))
            with ObjectWriter(root) as writer:
                for i in range(8):
                    record=dict(recordKey='r'+str(i),recordId='ID'+str(max(0,i-1)),resourceId='resource',resource='Reference',
                                referenceCoordinates=dict(chrom='chr1',start=i+1,end=i+2),parsedAttributes=dict(AF=0,NOTE='exact-'+str(i)))
                    compact=compact_record(record,writer.put(record))
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(record['recordKey'],'resource','Reference',record['recordId'],dump(compact)))
            first_key='key-0299'
            for i in range(1,8):
                db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',(first_key,'r'+str(i),'main',1,1,1,1,'calculated',1,1,''))
            db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',(first_key,'r0','second',1,1,1,1,'calculated',1,1,''))
            db.execute('INSERT INTO genes VALUES(?,?)',('G1',dump(dict(id='G1',symbol='GENE'))))
            db.execute('INSERT INTO variant_genes VALUES(?,?,?)',(first_key,'G1','Reference'))
            db.execute('INSERT INTO variant_genes VALUES(?,?,?)',(first_key,'G1','Other'))
            db.execute('CREATE INDEX hits_variant ON hits(variant_key,retained)')
            offline_summary_assets(db,output)
            db.close()
            index=assignment(output/'assets/variant-index.js')
            self.assertEqual(253,len(index));self.assertEqual(list(range(1,254)),[row[1] for row in index])
            self.assertEqual(first_key,index[0][0]);self.assertEqual([{'id':'G1','symbol':'GENE'}],index[0][11])
            summary=index[0][12]['Reference']
            self.assertEqual(9,summary['count'])
            self.assertEqual(['ID0','ID1','ID2','ID3','ID4'],[r['recordId'] for r in summary['records']])
            self.assertEqual(['r0','r2','r3','r4','r5'],[r['recordKey'] for r in summary['records']])
            self.assertEqual({},index[2][12]);self.assertEqual([],index[2][10])
            first=details(output/'assets/resource-details/000000.js')
            second=details(output/'assets/resource-details/000001.js')
            primary=first[first_key+'|Reference|ID0']
            self.assertEqual({'AF':0,'NOTE':'exact-0'},primary['parsedAttributes'])
            self.assertNotIn('parsedAttributes',first[first_key+'|Reference|ID1'])
            self.assertTrue(all(key.startswith(('key-0049|','key-0048|','key-0047|')) for key in second))
            self.assertEqual(assignment(output/'assets/entities-data.js'),{'genes':[]})
            self.assertNotIn('<script', (output/'assets/variant-index.js').read_text())

    def test_empty_task_produces_valid_empty_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            db=sqlite3.connect(':memory:');schema(db);root=Path(temp)/'export'
            offline_summary_assets(db,root)
            db.close()
            self.assertEqual([],assignment(root/'assets/variant-index.js'))
            self.assertEqual([],list((root/'assets/resource-details').glob('*.js')))


if __name__=='__main__':unittest.main()
