import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from svlink_local.registry import Registry
from svlink_local.engine import annotate
from test_registry import schema

class EngineContractTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.registry=Registry(self.root/'repo')
 def tearDown(self):self.tmp.cleanup()
 def test_gene_complete_locus_and_failure_pin_cleanup(self):
    p=self.root/'g.gtf';p.write_text('chr1\tx\tgene\t1\t100\t.\t+\t.\tgene_id "g.1"; gene_name "G";\nchr1\tx\ttranscript\t1\t100\t.\t+\t.\tgene_id "g.1"; transcript_id "t.2";\nchr1\tx\texon\t1\t10\t.\t+\t.\tgene_id "g.1"; transcript_id "t.2";\nchr1\tx\texon\t80\t100\t.\t+\t.\tgene_id "g.1"; transcript_id "t.2";\n')
    cfg=schema('gene_feature','gtf','gene');cfg['label']='GENCODE';ref=self.registry.import_resource(p,cfg)
    sites=self.root/'sites.vcf';sites.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t50\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=51\n')
    out=self.root/'ok';annotate(self.registry,sites,out,[ref],owner='ok')
    locus=json.loads((out/'export/data/loci/gencode/g.json').read_text())
    self.assertEqual(2,len([s for s in locus['transcripts'][0]['segments'] if s['kind']=='EXON']))
    bad=self.root/'bad.vcf';bad.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchrX\t1\tx\tN\t<DEL>\t.\tPASS\tEND=2;SVTYPE=DEL\n')
    self.assertRaises(ValueError,annotate,self.registry,bad,self.root/'bad',[ref],owner='bad')
    with self.registry.db() as db:self.assertEqual(0,db.execute("SELECT count(*) FROM pins WHERE owner='bad'").fetchone()[0])
 def test_nan_and_dictionary_mismatch_and_multi_alt_rejected(self):
    p=self.root/'x.bed';p.write_text('chr1\t0\t2\tx\n');ref=self.registry.import_resource(p,schema())
    sites=self.root/'sites.vcf';sites.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t1\tx\tN\t<DEL>,<DUP>\t.\tPASS\tEND=2\n')
    self.assertRaises(ValueError,annotate,self.registry,sites,self.root/'a',[ref],filters={'min_input_fraction':float('nan')})
    self.assertRaises(ValueError,annotate,self.registry,sites,self.root/'b',[ref])
    other=schema(resource='different');other['contigs']['chr1']=100
    second=self.registry.import_resource(p,other)
    self.assertRaises(ValueError,annotate,self.registry,sites,self.root/'c',[ref,second])
 def test_failed_retry_never_releases_completed_task_pin(self):
    p=self.root/'x.bed';p.write_text('chr1\t0\t2\tx\n');ref=self.registry.import_resource(p,schema())
    sites=self.root/'sites.bed';sites.write_text('chr1\t0\t1\tx\t100\t+\n')
    out=self.root/'result';annotate(self.registry,sites,out,[ref],owner='saved')
    self.assertRaises(ValueError,annotate,self.registry,sites,out,[ref],owner='saved')
    self.assertRaises(ValueError,self.registry.remove,ref)
    with sqlite3.connect(out/'results.sqlite') as db:
        event=json.loads(db.execute('SELECT json FROM variants').fetchone()[0]);self.assertEqual('UNKNOWN',event['type']);self.assertEqual('chr1',event['subEvents'][0]['chrom'])
