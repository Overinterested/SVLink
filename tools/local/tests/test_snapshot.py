"""Migration checks on actual task objects, including duplicate rsIDs and loci."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from svlink_local.registry import Registry
from svlink_local.snapshot import install_observed
from svlink_report_export.build_full_report import schema
from svlink_report_export.object_store import ObjectWriter, compact_record


class SnapshotTests(unittest.TestCase):
    def test_lossless_reinstall_changed_locus_identity_and_no_annotation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);task=root/'task';task.mkdir();registry=Registry(root/'repo')
            resource=dict(id='gene',label='GENCODE',assembly='GRCh38',release='v1',resourceSha256='a'*64,license={'redistribution':'allowed'})
            expected={}
            with sqlite3.connect(task/'results.sqlite') as db, ObjectWriter(task) as objects:
                schema(db);db.execute('INSERT INTO resources VALUES(?,?)',('gene',json.dumps(resource)))
                db.execute("INSERT INTO variants(variant_key,ordinal,id,chrom,start,end,type,length,json) VALUES('v1',1,'SV1','chr1',1,2,'DEL',2,?)",(json.dumps(dict(id='SV1',variantKey='v1',chrom='chr1',start=1,end=2,type='DEL',length=2)),))
                for i in range(2):
                    value=dict(recordKey='gene:'+str(i),resourceId='gene',resource='GENCODE',recordId='rs1',referenceCoordinates=dict(chrom='chr1',start=i+1,end=i+1),fields=[dict(field='study',value='P'+str(i)),dict(field='score',value=None)],sourceEccRow=i+1)
                    expected[value['recordKey']]=value
                    db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1',value['recordKey'],'01',1,.5,1,.5,'calculated',None,1,''))
                    compact=compact_record(value,objects.put(value));db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(value['recordKey'],'gene','GENCODE','rs1',json.dumps(compact)))
            loci=task/'export/data/loci/gencode';loci.mkdir(parents=True);model={'geneId':'g','transcripts':[{'id':'t','exons':[[1,5]]}]};(loci/'g.json').write_text(json.dumps(model))
            digest=install_observed(registry,task,resource);self.assertEqual(digest,registry.verify(digest))
            with registry.detail_session() as session:
                self.assertEqual(expected,{k:session.detail(digest,k) for k in expected})
                self.assertEqual(model,session.locus(digest,'g'))
            with sqlite3.connect(task/'results.sqlite') as db:
                db.execute("UPDATE reference_records SET json=json_set(json_remove(json,'$.objectRef'),'$.sharedRef',json_object('packageDigest',?,'recordKey',record_key))",(digest,))
                resource['packageDigest']=digest;db.execute('UPDATE resources SET json=?',(json.dumps(resource),))
                db.execute('INSERT INTO metadata VALUES(?,?)',('manifest',json.dumps(dict(storageSchemaVersion=5))))
            from svlink_report_export.genome_locus import reference_record,reference_matches
            self.assertEqual('P1',reference_record(task/'results.sqlite','v1','gene','rs1',record_key='gene:1',repository=registry.root)['fields'][0]['value'])
            self.assertEqual(2,reference_matches(task/'results.sqlite','v1','gene',include_attributes=True,repository=registry.root)['total'])
            from svlink_report_export.export_results import export_table
            import gzip
            artifact=export_table(task/'results.sqlite',root/'export','tsv.gz',dict(columns=['variantKey'],annotationColumns=[dict(resourceId='gene',attribute='study')]),registry.root)
            with gzip.open(artifact,'rt') as stream:self.assertIn('P0,P1',stream.read())
            # Offline export must reconstruct shared attributes and the exact source locus model.
            import shutil,zipfile
            from svlink_report_export.export_results import export_html
            resource.update(category='gene',label='GENCODE')
            with sqlite3.connect(task/'results.sqlite') as db:
                db.execute("UPDATE reference_records SET json=json_set(json,'$.geneId','g','$.geneSymbol','G')")
                db.execute('UPDATE resources SET json=?',(json.dumps(resource),))
                db.execute("UPDATE metadata SET json=? WHERE key='manifest'",(json.dumps(dict(storageSchemaVersion=5,sharedLoci={'gencode':digest},assembly={'value':'GRCh38'})),))
            (task/'export/data/loci-index.json').write_text(json.dumps({'paths':{'GENCODE|g':'loci/gencode/g.json'}}));shutil.rmtree(loci)
            archive=export_html(task/'results.sqlite',root/'portable',dict(filters={}),registry.root)
            with zipfile.ZipFile(archive) as package:
                wrapper=package.read(next(name for name in package.namelist() if name.endswith('assets/loci/gencode/g.js'))).decode()
                self.assertIn(json.dumps(model,separators=(',',':')),wrapper)
                details=[package.read(name).decode() for name in package.namelist() if '/annotation-details/' in name]
                self.assertTrue(any('P1' in text for text in details))
            loci.mkdir();(loci/'g.json').write_text(json.dumps(model))
            # Restore the frozen source fixture before testing installation identity.
            with sqlite3.connect(task/'results.sqlite') as db, ObjectWriter(task) as objects:
                for key,value in expected.items():db.execute('UPDATE reference_records SET json=? WHERE record_key=?',(json.dumps(compact_record(value,objects.put(value))),key))
            resource.pop('packageDigest');resource.pop('category')
            self.assertEqual(digest,install_observed(registry,task,resource))
            (loci/'g.json').write_text(json.dumps(dict(model,sourceVersion=2)))
            changed=install_observed(registry,task,resource);self.assertNotEqual(digest,changed)
            source=root/'input.vcf';source.write_text('unused')
            from svlink_local.engine import annotate
            with self.assertRaisesRegex(ValueError,'Observed snapshots'):annotate(registry,source,root/'output',[digest])
            with registry.db() as db:self.assertEqual(0,db.execute('SELECT count(*) FROM pins').fetchone()[0])

if __name__=='__main__':unittest.main()
