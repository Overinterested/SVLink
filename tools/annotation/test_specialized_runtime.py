"""Real ECC fixtures exercise score and identifier resources through the annotation CLI."""
import csv
import gzip
import json
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
MAIN = 'edu.sysu.pmglab.sdfa.command.AnnotateEccProgram'


class SpecializedRuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.cp = str(cls.root) + ':' + str(ROOT / 'backend/libs/*')
        sources = list((ROOT / 'tools/annotation/runtime-src').glob('*.java'))
        sources += [ROOT / 'tools/annotation/ConservationEccBatch.java', ROOT / 'tools/annotation/ConservationEccBuilder.java']
        subprocess.run(['javac', '-cp', cls.cp, '-d', str(cls.root), *map(str, sources)], check=True, capture_output=True)
        fixture = cls.root / 'SpecialFixture.java'
        fixture.write_text('''import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.*;import edu.sysu.pmglab.ecc.type.*;
public class SpecialFixture {public static void main(String[] a)throws Exception{
 ECCOutputOption o=new ECCOutputOption(a[0]).addMeta("resource.assembly",a[1].equals("gene")?"GRCh38":"Independent").addMeta("resource.release","fixture");
 if(a[1].equals("gene"))o.addField("contig",FieldType.string).addField("contig_rank",FieldType.int32).addField("start",FieldType.int64).addField("end",FieldType.int64).addField("source_record_id",FieldType.string).addField("attributes",FieldType.string);
 else o.addMeta("resource.schema","lookup-source-json-v1").addField("Identity","key",FieldType.string).addField("Identity","source_row",FieldType.int64).addField("Source","attributes",FieldType.string);
 try(ECCWriter w=o.instance()){BoxRecord r=w.getRecord();if(a[1].equals("gene")){
  r.set(0,"chr1");r.set(1,1);r.set(2,100L);r.set(3,200L);r.set(4,"G1");r.set(5,a[2]);w.write(r);
 }else{r.set("Identity","key","source-key");r.set("Identity","source_row",1L);r.set("Source","attributes",a[2]);w.write(r);}
 }}}
''')
        subprocess.run(['javac', '-cp', cls.cp, '-d', str(cls.root), str(fixture)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def java(self, main, *args, **kwargs):
        return subprocess.run(['java', '-Xmx256m', '-cp', self.cp, main, *map(str, args)],
                              capture_output=True, text=True, check=True, **kwargs)

    def test_conservation_queries_each_breakend_independently(self):
        work = self.root / 'breakends'; work.mkdir()
        entries = []
        for resource, first_score, second_score in [('phylop', -0.2, 0.8), ('phastcons', 0.2, 0.8)]:
            track = work / (resource + '.ecc')
            self.java('ConservationEccBuilder', 'write', track, resource, 'fixture',
                      input=f'1\tchr1\t100\t149\t{first_score}\n2\tchr2\t30\t49\t{second_score}\n')
            self.java('ConservationEccBatch', '--validate-ranges', track, 'GRCh38')
            entries.append(dict(id=resource, label=resource, kind='score', category='conservation',
                                assembly='GRCh38', release='fixture', path=track.name,
                                rangesSha256=hashlib.sha256(Path(str(track)+'.ranges.tsv').read_bytes()).hexdigest()))
        (work/'catalog.json').write_text(json.dumps(entries))
        (work/'input.vcf').write_text(
            '##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
            'chr1\t100\tboth\tN\tN[chr2:30[\t.\tPASS\tSVTYPE=BND\n'
            'chr1\t101\tone\tN\tN[chr2:55[\t.\tPASS\tSVTYPE=BND\n'
            'chr1\t90\tneither\tN\tN[chr3:30[\t.\tPASS\tSVTYPE=BND\n'
            'chr1\t103\tcoincident\tN\tN[chr1:103[\t.\tPASS\tSVTYPE=BND\n')
        out = work/'out'
        self.java(MAIN, '--input', work/'input.vcf', '--output', out, '--catalog', work/'catalog.json',
                  '--resource-root', work, '--assembly', 'GRCh38', '--resources', 'phylop,phastcons')
        for run in json.loads((out/'resource-runs.json').read_text()):
            self.assertEqual('SUCCEEDED', run['status'], run)
            self.assertEqual((3, 1, 8, 5, 3), tuple(run['scoreSummary'][k] for k in
                ('scoredVariants', 'missingVariants', 'queries', 'scoredQueries', 'missingQueries')))
            raw = out/'raw'/run['id']
            with gzip.open(raw/'records.jsonl.gz', 'rt') as stream:
                records = {r['recordKey']: r for r in map(json.loads, stream)}
            with gzip.open(raw/'hits.tsv.gz', 'rt') as stream:
                hits = {(h['variant_key'], h['sub_event']): records[h['record_key']]
                        for h in csv.DictReader(stream, delimiter='\t')}
            expected = {(1, 'local'): ('1', 100), (1, 'remote'): ('2', 30), (2, 'local'): ('1', 101),
                        (4, 'local'): ('1', 103), (4, 'remote'): ('1', 103)}
            self.assertEqual({(f'v{ordinal:09d}', event) for ordinal, event in expected}, hits.keys())
            for (ordinal, event), (chrom, pos) in expected.items():
                record = hits[f'v{ordinal:09d}', event]
                coords = record['referenceCoordinates']
                self.assertEqual((chrom, pos, pos), (coords['chrom'].removeprefix('chr'), coords['start'], coords['end']))
                self.assertEqual('breakpoint_anchor', record['parsedAttributes']['queryRule'])
                self.assertAlmostEqual(0.8 if chrom == '2' else (-0.2 if run['id'] == 'phylop' else 0.2),
                                       record['parsedAttributes']['mean'])

    def test_score_and_lookups_preserve_semantics_and_exportable_attributes(self):
        work = self.root / 'mixed'; work.mkdir()
        self.java('SpecialFixture', work/'gene.ecc', 'gene', json.dumps(dict(feature='exon',gene_id='ENSG000001.2',gene_name='TEST',transcript_id='ENST000001.3',
            originalRecord='chr1\tfixture\texon\t100\t200\t.\t+\t.\tgene_id "ENSG000001.2"; gene_name "TEST"; transcript_id "ENST000001.3";')))
        rows = [
            ('hgnc', {'ensembl_gene_id': 'ENSG000001', 'hgnc_id': 'HGNC:1', 'symbol': 'TEST'}),
            ('gencc', {'gene_symbol': 'TEST', 'gene_curie': 'HGNC:1', 'classification_title': 'Definitive'}),
            ('gnomad_constraint', {'transcript': 'ENST000001.3', 'gene_id': 'ENSG000001', 'lof.oe': '0.2'}),
            ('mane', {'Ensembl_nuc': 'ENST000001.3', 'MANE_status': 'MANE Select', 'RefSeq_nuc': 'NM_001.2'}),
        ]
        entries = [dict(id='gene', label='GENCODE', category='gene', kind='gene', assembly='GRCh38', release='fixture', path='gene.ecc')]
        for rid, attrs in rows:
            self.java('SpecialFixture', work/(rid+'.ecc'), 'lookup', json.dumps(attrs))
            entries.append(dict(id=rid, label=rid, category='lookup', kind='lookup', lookupPolicy=rid,
                                assembly='Independent', release='fixture', path=rid+'.ecc'))
        self.java('ConservationEccBuilder', 'write', work/'score.ecc', 'score', 'fixture', input='1\tchr1\t100\t149\t0.2\n1\tchr1\t150\t199\t0.8\n')
        self.java('ConservationEccBatch','--validate-ranges',work/'score.ecc','GRCh38')
        entries.append(dict(id='phastcons', label='phastCons', category='conservation', kind='score', assembly='GRCh38', release='fixture', path='score.ecc',
                            rangesSha256=hashlib.sha256((work/'score.ecc.ranges.tsv').read_bytes()).hexdigest()))
        (work/'catalog.json').write_text(json.dumps(entries))
        (work/'input.bed').write_text('chr1\t99\t200\tpositive\tDEL\nchr9\t0\t1\tnegative\tINS\n')
        out=work/'out'
        self.java(MAIN, '--input',work/'input.bed','--output',out,'--catalog',work/'catalog.json',
                  '--resource-root',work,'--assembly','GRCh38','--threads','2','--resources',','.join(e['id'] for e in entries))
        runs = {r['id']:r for r in json.loads((out/'resource-runs.json').read_text())}
        self.assertTrue(all(r['status'].startswith('SUCCEEDED') for r in runs.values()), runs)
        for rid, _ in rows:
            with gzip.open(out/'raw'/rid/'records.jsonl.gz','rt') as stream: records=[json.loads(l) for l in stream]
            self.assertEqual(1,len(records),rid)
            self.assertIsNone(records[0]['referenceCoordinates'])
            self.assertEqual('identifier_join',records[0]['associationKind'])
            with gzip.open(out/'raw'/rid/'hits.tsv.gz','rt') as stream: hits=list(csv.DictReader(stream,delimiter='\t'))
            self.assertEqual('identifier_join',hits[0]['metric_status'])
            self.assertEqual('',hits[0]['overlap_bp'])
            self.assertEqual('v000000001',hits[0]['variant_key'])
        self.assertEqual(1,runs['phastcons']['scoreSummary']['scoredVariants'])
        self.assertEqual(1,runs['phastcons']['scoreSummary']['missingVariants'])
        self.assertEqual(2,runs['phastcons']['recordsScanned'])
        with gzip.open(out/'raw/phastcons/records.jsonl.gz','rt') as stream: record=json.loads(next(stream))
        self.assertAlmostEqual(.5,record['parsedAttributes']['mean'])
        self.assertEqual(100,record['parsedAttributes']['coveredBases'])
        self.assertNotIn('sourceEccRow', record)  # A query summary is not a physical reference row.
        import argparse, sqlite3
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        from svlink_report_export.export_results import export_table
        args=argparse.Namespace(task_id='special',vcf=work/'input.bed',annotation_dir=out,output=out/'export',
            assembly='GRCh38',resource_root=work,catalog=work/'catalog.json',gencode_gtf=None,refseq_gtf=None,profile='portable')
        with patch('svlink_report_export.plot_report.build_figures',return_value={}): build(args)
        manifest=json.loads((out/'export/data/manifest.json').read_text())
        self.assertEqual(1,manifest['conservationSummary']['phastcons']['scoredVariants'])
        self.assertIn('identifier_join',(out/'export/assets/variants/000000.js').read_text())
        with sqlite3.connect(out/'results.sqlite') as db:
            compact=json.loads(db.execute("SELECT json FROM reference_records WHERE resource_id='hgnc'").fetchone()[0])
            self.assertEqual('identifier_join',compact['associationKind'])
            self.assertEqual(0,db.execute("SELECT count(*) FROM hits WHERE metric_status='identifier_join' AND bp IS NOT NULL").fetchone()[0])
        path=export_table(out/'results.sqlite',work/'export','tsv.gz',dict(columns=['id'],annotationColumns=[
            dict(resourceId='hgnc',attribute='symbol'),dict(resourceId='phastcons',attribute='mean')]))
        with gzip.open(path,'rt') as stream: table=list(csv.reader(stream,delimiter='\t'))
        self.assertEqual(['SV ID','hgnc@symbol','phastCons@mean'],table[0])
        self.assertEqual(['positive','TEST','0.5'],table[1])
        ranges=work/'score.ecc.ranges.tsv'
        ranges.write_text(ranges.read_text().replace('chr1\t100\t199','chr1\t500\t599'))
        with self.assertRaises(subprocess.CalledProcessError):
            self.java('ConservationEccBatch','--validate-ranges',work/'score.ecc','GRCh38')
        self.java(MAIN,'--input',work/'input.bed','--output',work/'tampered','--catalog',work/'catalog.json',
                  '--resource-root',work,'--assembly','GRCh38','--resources','phastcons')
        failed=json.loads((work/'tampered/resource-runs.json').read_text())
        self.assertEqual('FAILED',next(r for r in failed if r['id']=='phastcons')['status'])


if __name__ == '__main__': unittest.main()
