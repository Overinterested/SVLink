import gzip
import tempfile
import unittest
from pathlib import Path

from build_annotation_example import build


class ExampleTest(unittest.TestCase):
    def test_fixed_sample_is_reproducible_and_removes_cohort_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'cohort.vcf.gz'
            with gzip.open(source, 'wt') as stream:
                stream.write('##fileformat=VCFv4.2\n##SAMPLE=<ID=private>\n')
                stream.write('##contig=<ID=1,length=248956422>\n')
                stream.write('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tprivate\n')
                for i in range(1, 101):
                    stream.write('1\t{}\tDEL{}\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END={};SUPP_VEC=100;AF=0.5\tGT\t0/1\n'.format(i, i, i + 50))
            one, two = root / 'one.vcf', root / 'two.vcf'
            stats = build(source, one, count=10, seed=42)
            build(source, two, count=10, seed=42)
            self.assertEqual(one.read_bytes(), two.read_bytes())
            rows = [line.split('\t') for line in one.read_text().splitlines() if not line.startswith('#')]
            self.assertEqual(10, len(rows))
            self.assertTrue(all(len(row) == 8 for row in rows))
            self.assertEqual(100, stats['sourceRecords'])
            self.assertEqual(sorted(int(row[1]) for row in rows), [int(row[1]) for row in rows])
            self.assertGreater(max(int(row[1]) for row in rows), 50)
            self.assertTrue(all(row[7].startswith('SVTYPE=DEL;END=') for row in rows))
            for private in ('private', 'SUPP_VEC', 'AF=', '\tGT\t', '0/1'):
                self.assertNotIn(private, one.read_text())


if __name__ == '__main__':
    unittest.main()
