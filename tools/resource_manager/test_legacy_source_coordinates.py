import json
import gzip
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from collection_normalize import normalize
from rebuild_legacy_coordinate_sources import build_plan, check_java, inspect_source, verify_source


class LegacySourceCoordinatesTest(unittest.TestCase):
    def adapt(self, adapter, data, **options):
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            source = stage/'source.txt'
            source.write_text(data)
            sizes = stage/'chrom.sizes'
            sizes.write_text('chr1\t248956422\n')
            row = dict(adapter=adapter, assembly='GRCh38', coordinates='1-based-inclusive', **options)
            metrics = normalize(row, source, stage, sizes)
            rows = [line.split('\t') for line in (stage/'normalized.tsv').read_text().splitlines()]
            return metrics, rows

    def test_hgsvc_inv_anchor_inclusive_span_includes_last_base(self):
        metrics, rows = self.adapt('vcf_sv',
            'chr1\t12857320\tchr1-12857321-INV-507789\tG\t<INV>\t.\t.\tSVTYPE=INV;SVLEN=507789\tGT\t1|1\n',
            vcfSpanPolicy='vcf-record-anchor-inclusive/v1')
        self.assertEqual(['12857320', '13365109'], rows[0][2:4])
        attrs = json.loads(rows[0][5])
        self.assertEqual(8, len(attrs['originalRecord'].split('\t')))
        self.assertEqual('POS+abs(SVLEN)', attrs['referenceSpanRule'])
        self.assertEqual(1, metrics['legacyCoordinateChanges'])

    def test_del_ref_span_ins_anchor_and_allele_specific_length(self):
        data = ('chr1\t10669\tdel\t'+'C'+'A'*232+'\tC\t.\t.\tSVTYPE=DEL;SVLEN=-232\n'
            'chr1\t100\tins\tC\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=500;END=600;AF=0\n'
            'chr1\t1000\tmulti\tN\t<DEL>,<INV>\t.\t.\tSVTYPE=DEL,INV;SVLEN=-100,200\n')
        metrics, rows = self.adapt('vcf_sv', data, vcfSpanPolicy='vcf-record-anchor-inclusive/v1')
        self.assertEqual([['10669','10901'], ['100','100'], ['1000','1100'], ['1000','1200']],
            [r[2:4] for r in rows])
        self.assertEqual('0', json.loads(rows[1][5])['AF'])
        self.assertEqual(4, metrics['legacyCoordinateChanges'])

    def test_ccre_bed9_plus_one_has_named_source_coordinates(self):
        metrics, rows = self.adapt('ccre',
            'chr1\t10033\t10250\tEH38E2776516\t0\t.\t10033\t10250\t255,167,0\tpELS\n')
        self.assertEqual(['10034','10250','EH38E2776516'], rows[0][2:5])
        attrs = json.loads(rows[0][5])
        self.assertEqual('pELS', attrs['ccreClass'])
        self.assertEqual(10033, attrs['sourceBedStart'])
        self.assertEqual(10033, attrs['sourceThickStart'])
        self.assertEqual(0, metrics['legacyCoordinateChanges'])
        with self.assertRaisesRegex(ValueError, 'ten columns'):
            self.adapt('ccre', 'chr1\t0\t20\tid\n')

    def test_scoped_policy_rejects_bad_end_or_ambiguous_allele_cardinality(self):
        for info in ['SVTYPE=INV;END=broken;SVLEN=100', 'SVTYPE=INV;SVLEN=10,20,30']:
            with self.assertRaises(ValueError):
                self.adapt('vcf_sv','chr1\t100\tx\tN\t<INV>,<INV>\t.\t.\t'+info+'\n',
                    vcfSpanPolicy='vcf-record-anchor-inclusive/v1')

    def test_download_path_is_not_sufficient_assembly_evidence(self):
        spec=dict(adapter='vcf_sv',assemblyEvidence='GRCh38 directory',url='https://example.org/GRCh38/a.vcf.gz')
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'source.vcf.gz'
            for reference,size in [('hg19.fa',249250621),('hg38.fa',249250621),('hg19.fa',248956422)]:
                with gzip.open(path,'wt') as stream:
                    stream.write('##reference='+reference+'\n##contig=<ID=chr1,length='+str(size)+'>\n'
                        '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t10\tx\tN\t<INV>\t.\t.\tSVLEN=100\n')
                with self.assertRaisesRegex(ValueError,'does not confirm GRCh38'):
                    inspect_source(path,spec)
            with self.assertRaisesRegex(ValueError,'historical checksums'):
                verify_source(path,dict(bytes=path.stat().st_size,md5='0'*32,sha256='0'*64))

    def test_only_separate_generations_no_dbnsfp_or_active_catalog(self):
        config=json.loads(Path(__file__).with_name('legacy-source-coordinates.json').read_text())
        plan=build_plan(config['resources'])
        self.assertEqual(4,len(plan['entries']))
        self.assertTrue(all(r['assemblies']==['GRCh38'] and r['release'].endswith('-coordinate-v2')
            and not r['activationAllowed'] and r['id']!='dbnsfp' for r in plan['entries']))
        self.assertEqual(3,sum('vcfSpanPolicy' in r for r in plan['entries']))

    def test_default_java8_and_mismatched_compiler_refused_early(self):
        with patch('rebuild_legacy_coordinate_sources.subprocess.run',return_value=SimpleNamespace(stdout=b'openjdk version "1.8.0_262"')):
            with self.assertRaisesRegex(ValueError,'Java 17'):
                check_java('java','javac')
        with patch('rebuild_legacy_coordinate_sources.subprocess.run',side_effect=[
                SimpleNamespace(stdout=b'openjdk version "17.0.13"'),SimpleNamespace(stdout=b'javac 21.0.1')]):
            with self.assertRaisesRegex(ValueError,'newer than java'):
                check_java('java','javac')


if __name__ == '__main__':
    unittest.main()
