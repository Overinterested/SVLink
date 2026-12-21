"""Exercise the real caller parser and its report-facing JSON contract."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class NormalizedInputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.root = Path(cls.work.name)
        harness = cls.root / 'InputContractCheck.java'
        harness.write_text('''package edu.sysu.pmglab.sdfa.command;
import java.nio.file.*;
public class InputContractCheck {
 public static void main(String[] args) throws Exception {
  AnnotateEccProgram.Options o=new AnnotateEccProgram.Options();
  o.input=Paths.get(args[0]);o.assembly=args.length>2?args[2]:"GRCh38";
  AnnotateEccProgram.readInput(o,Paths.get(args[1]));
 }
}''')
        cls.cp = str(cls.root) + os.pathsep + str(ROOT / 'backend/libs/*')
        subprocess.run(['javac', '-cp', cls.cp, '-d', str(cls.root),
                        str(ROOT / 'tools/annotation/runtime-src/AnnotateEccProgram.java'), str(ROOT / 'tools/annotation/runtime-src/SpecializedEccProgram.java'), str(ROOT / 'tools/annotation/runtime-src/GeneFeatureEcc.java'), str(ROOT / 'tools/annotation/runtime-src/EccCoordinateIndex.java'), str(ROOT / 'tools/annotation/runtime-src/TypedAttributeJson.java'), str(harness)],
                       check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def test_parser_events_and_parent_fields_are_sufficient_for_report_without_vcf_reparse(self):
        vcf = self.root / 'input.vcf'
        vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                       '1\t100\tsame\tN\t<DEL>\t42\tPASS\tSVTYPE=DEL;SVLEN=-100;AF=0;SUPP_VEC=PRIVATE\n'
                       '1\t300\tsame\tN\t<INS>\t.\tLowQual\tSVTYPE=INS;SVLEN=900\n'
                       '1\t500\tcomplex\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL+INS;END=900;SVLEN=400;BKPS=INS:50-850-900,DEL:11-500-510\n')
        output = self.root / 'normalized.jsonl.gz'
        subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck', str(vcf), str(output)],
                       check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            values = [json.loads(line) for line in stream]
        first, ins, complex_sv = values
        self.assertEqual('GRCh38', first.get('assembly'))
        self.assertEqual('same', first['id'])
        self.assertEqual(100, first['start'])
        self.assertEqual(first['subEvents'][0]['end'], first['end'])
        self.assertEqual(100, first['length'])
        self.assertEqual('42', first['quality'])
        self.assertEqual(0, first['af'])
        self.assertIsNone(first['carrierCount'])
        self.assertIsNone(first['format'])
        self.assertIsNone(first['genotypes'])
        self.assertNotIn('PRIVATE', json.dumps(first))
        self.assertEqual(900, ins['length'])
        self.assertEqual(ins['start'], ins['end'])
        self.assertEqual('LowQual', ins['filter'])
        self.assertIsNone(ins['af'])
        self.assertEqual('DEL+INS', complex_sv['type'])
        self.assertEqual(2, len(complex_sv['subEvents']))
        self.assertEqual(850, complex_sv['subEvents'][1]['end'])
        self.assertEqual(3, len({v['variantKey'] for v in values}))

    def test_breakend_never_combines_coordinates_from_different_contigs(self):
        vcf=self.root/'breakend.vcf';output=self.root/'breakend.jsonl.gz'
        vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                       '1\t100\tbnd\tN\tN]2:2000000]\t.\tPASS\tSVTYPE=BND\n')
        subprocess.run(['java','-cp',self.cp,'edu.sysu.pmglab.sdfa.command.InputContractCheck',str(vcf),str(output)],check=True,capture_output=True)
        with gzip.open(output,'rt') as stream:variant=json.loads(stream.readline())
        self.assertEqual('1',variant['chrom'])
        self.assertEqual(100,variant['start'])
        self.assertEqual(100,variant['end'])
        self.assertEqual(1,variant['length'])
        self.assertTrue(all(v['start']==v['end'] for v in variant['subEvents']))

    def test_same_contig_breakends_keep_parent_anchor_and_distinct_endpoint_keys(self):
        vcf = self.root / 'same-contig.vcf'
        output = self.root / 'same-contig.jsonl.gz'
        vcf.write_text('##fileformat=VCFv4.2\n##source=CuteSV\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                       '1\t100\tbnd\tN\tN]1:200]\t.\tPASS\tSVTYPE=BND\n'
                       '1\t300\tsame\tN\tN]1:300]\t.\tPASS\tSVTYPE=BND\n')
        subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                        str(vcf), str(output)], check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            different, same = map(json.loads, stream)
        self.assertEqual((100, 100), (different['start'], different['end']))
        self.assertEqual({('local', 300), ('remote', 300)},
                         {(e['subEvent'], e['start']) for e in same['subEvents']})

    def test_bed_filter_is_unassessed_not_caller_pass(self):
        bed = self.root / 'input.bed'
        bed.write_text('1\t99\t200\tbed_record\n')
        output = self.root / 'bed.jsonl.gz'
        subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                        str(bed), str(output)], check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            self.assertEqual('.', json.loads(stream.readline())['filter'])

    def test_debreak_tra_uses_chr2_end_and_keeps_parent_at_local_breakpoint(self):
        path = self.root / 'debreak.vcf'
        output = self.root / 'debreak.jsonl.gz'
        path.write_text('##fileformat=VCFv4.2\n##source=DeBreak\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                        'chr1\t3477314\tDB179\tN\t<TRA>\t.\tPASS\t'
                        'END=79438908;CHR2=chr15;SVLEN=0;SVTYPE=TRA;END2=42\n'
                        'chr1\t100\tsame-contig\tN\t<TRA>\t.\tPASS\t'
                        'END=200;CHR2=1;SVLEN=0;SVTYPE=TRA;END2=42\n')
        subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                        str(path), str(output)], check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            row, same_contig = map(json.loads, stream)
        self.assertEqual((3477314, 3477314), (row['start'], row['end']))
        self.assertEqual([('chr1', 3477314), ('chr15', 79438908)],
                         [(event['chrom'], event['start']) for event in row['subEvents']])
        self.assertEqual((100, 100), (same_contig['start'], same_contig['end']))
        self.assertEqual([(100, 100), (200, 200)],
                         [(event['start'], event['end']) for event in same_contig['subEvents']])

    def test_fractional_estimated_length_is_rounded_but_original_info_is_retained(self):
        path = self.root / 'nanovar.vcf'
        output = self.root / 'nanovar.jsonl.gz'
        path.write_text('##fileformat=VCFv4.2\n##source=NanoVar-1.5.0\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                        'chr1\t10894\tins\tN\t<INS>\t.\tPASS\tSVTYPE=INS;END=10895;SVLEN=53.5\n')
        subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                        str(path), str(output)], check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            row = json.loads(stream.readline())
        self.assertEqual((54, '53.5'), (row['length'], row['info']['SVLEN']))

    def test_standard_bed_directives_and_scores_are_not_variant_data(self):
        path = self.root / 'standard.bed'
        output = self.root / 'standard.jsonl.gz'
        path.write_text('browser position chr1:99-200\ntrack name=svs\nchr1\t99\t200\tbed5\t1000\n'
                        'chr1\t99\t200\tbed6\t750\t+\n')
        subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                        str(path), str(output)], check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            rows = [json.loads(line) for line in stream]
        self.assertEqual([('UNKNOWN', 100, 200, 3), ('UNKNOWN', 100, 200, 4)],
                         [(r['type'],r['start'],r['end'],r['sourceLine']) for r in rows])

    def test_multi_alt_is_rejected_before_caller_parsing(self):
        path = self.root / 'multi.vcf'
        path.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                        '1\t100\tmulti\tN\t<DEL>,<DUP>\t.\tPASS\tSVTYPE=DEL;END=200;AF=0.1,0.7\n')
        result = subprocess.run(['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                                 str(path), str(self.root / 'multi.jsonl.gz')], capture_output=True, text=True)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('one ALT', result.stderr)

    def test_input_intervals_are_preserved_beyond_assembly_contig_end(self):
        path = self.root / 'coordinates.bed'
        output = self.root / 'coordinates.jsonl.gz'
        for assembly, end in [('GRCh38', 248956422), ('GRCh37', 249250621), ('T2T-CHM13v2.0', 248387328)]:
            command = ['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck',
                       str(path), str(output), assembly]
            with self.subTest(assembly=assembly):
                path.write_text(f'chr1\t{end-1}\t{end}\tboundary\n')
                subprocess.run(command, check=True, capture_output=True)
                path.write_text(f'1\t{end-1}\t{end+1}\tbeyond-end\n')
                subprocess.run(command, check=True, capture_output=True)
                with gzip.open(output, 'rt') as stream:
                    record = json.loads(stream.readline())
                    self.assertEqual((end, end+1), (record['start'], record['end']))

    def test_remote_breakend_requires_a_positive_coordinate_but_accepts_contig_end_overhang(self):
        path = self.root / 'remote.vcf'
        output = self.root / 'remote.jsonl.gz'
        header = '##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
        record = '1\t100\tbnd\tN\tN]2:{}]\t.\tPASS\tSVTYPE=BND\n'
        command = ['java', '-cp', self.cp, 'edu.sysu.pmglab.sdfa.command.InputContractCheck', str(path), str(output)]
        path.write_text(header + record.format(242193530))
        subprocess.run(command, check=True, capture_output=True)
        with gzip.open(output, 'rt') as stream:
            events = json.loads(stream.readline())['subEvents']
            self.assertIn(('2', 242193530), [(event['chrom'], event['start']) for event in events])
        path.write_text(header + record.format(0))
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('Invalid input interval', result.stderr)

    def test_real_java_snapshot_builds_report_with_parser_coordinates_and_no_genotypes(self):
        import argparse
        import sqlite3
        from svlink_report_export.build_full_report import build
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf'
            vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                           '1\t100\tdel\tN\t<DEL>\t42\tPASS\tSVTYPE=DEL;SVLEN=-100\n'
                           '1\t500\tins\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=900\n')
            output=root/'input-variants.jsonl.gz'
            subprocess.run(['java','-cp',self.cp,'edu.sysu.pmglab.sdfa.command.InputContractCheck',str(vcf),str(output)],check=True,capture_output=True)
            with gzip.open(output,'rt') as stream:expected=[json.loads(line) for line in stream]
            (root/'dbnsfp.json').write_text(json.dumps(dict(status='READY',generation='a'*64)))
            args=argparse.Namespace(task_id='contract',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'unused',gencode_gtf=None,refseq_gtf=None,reference_context_only=True,profile='server')
            with patch('svlink_report_export.plot_report.build_figures',return_value={}):build(args)
            with sqlite3.connect(root/'results.sqlite') as db:
                actual=[json.loads(row[0]) for row in db.execute('SELECT json FROM variants ORDER BY ordinal')]
                self.assertEqual(expected,actual)
                self.assertEqual(900,actual[1]['length'])
            overview=json.loads((root/'export/data/overview.json').read_text())
            self.assertEqual(0,overview['sampleCount'])
            self.assertEqual({'DEL':1,'INS':1},overview['svTypeCounts'])


if __name__ == '__main__':
    unittest.main()
