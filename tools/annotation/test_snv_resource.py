import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from snv_resource import SnvResource

class NormalizationHeaderTest(unittest.TestCase):
    def test_hash_prefixed_first_column_is_resolved(self):
        import contextlib
        import io
        from snv_resource import normalize
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'dbnsfp.tsv'
            source.write_text('#chr\tpos(1-based)\tref\talt\tSIFT\n1\t10\tA\tC\t0.1\n')
            output = io.StringIO()
            args = type('Args', (), {'input': source, 'assembly': 'GRCh38',
                                     'chrom_column': 'chr', 'pos_column': 'pos(1-based)',
                                     'ref_column': 'ref', 'alt_column': 'alt'})()
            with contextlib.redirect_stdout(output):
                normalize(args)
            self.assertIn('#chrom\tpos\tref\talt\tSIFT', output.getvalue())
            self.assertIn('1\t10\tA\tC\t0.1', output.getvalue())


@unittest.skipUnless(shutil.which('bgzip') and shutil.which('tabix'), 'HTSlib tools required')
class SnvLookupTest(unittest.TestCase):
    def test_assembly_position_and_both_alleles_are_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = root / 'snv.tsv'
            text.write_text('#chrom\tpos\tref\talt\tSIFT\n1\t100\tA\tC\t0.02\n1\t100\tA\tG\t0.99\n1\t200\tC\tT\t0.1\n')
            subprocess.run(['bgzip', str(text)], check=True)
            subprocess.run(['tabix', '-C', '-s', '1', '-b', '2', '-e', '2', str(text) + '.gz'], check=True)
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'assembly': 'GRCh38', 'release': 'fixture',
                'sourceUrl': 'https://example.org/fixture', 'licenseStatus': 'test_only',
                'file': 'snv.tsv.gz', 'columns': ['chrom', 'pos', 'ref', 'alt', 'SIFT']}))
            index = SnvResource(manifest)
            self.assertEqual(index.query('GRCh38', 'chr1', 100, 'A', 'C')['records'][0]['SIFT'], '0.02')
            self.assertEqual(len(index.query('GRCh38', '1', 100, 'A', 'C')['records']), 1)
            self.assertEqual(index.query('GRCh38', '1', 100, 'T', 'C')['status'], 'NO_EXACT_ALLELE_MATCH')
            with self.assertRaises(ValueError):
                index.query('GRCh37', '1', 100, 'A', 'C')
            with self.assertRaises(ValueError):
                index.query('GRCh38', '1', 100, 'A', '<DEL>')


if __name__ == '__main__':
    unittest.main()
