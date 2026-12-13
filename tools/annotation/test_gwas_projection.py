"""Real Java regression for 1-based projection, duplicates and exact source tokens."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]


class ProjectionTest(unittest.TestCase):
    def test_exact_roundtrip_source_coordinates_and_duplicate_associations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cp = str(root) + os.pathsep + str(REPO / 'backend/libs/ecc-alpha-5.1.jar')
            sources = [REPO / 'tools/annotation' / n for n in ('GwasCatalogEccBuilder.java', 'GwasCatalogProjection.java')]
            sources += [REPO / 'tools/resource_manager' / n for n in ('LiftIntervalEcc.java', 'AuditResourceEcc.java')]
            subprocess.run(['javac', '--release', '8', '-cp', cp, '-d', str(root), *map(str, sources)], check=True)
            schema = root / 'source.tsv'
            schema.write_text('SNPS\tReportedLocus\tsnps\tstring\t\nP-VALUE\tStatistics\tp_value\tstring\t\nCHR_POS\tReportedLocus\tchr_pos\tstring\t\n')
            rows = ''.join('1\t1\t{0}\t{0}\tGWAS-{1}\t{1}\tA{1}\t1\t1\trs{1}\t1E-400\t{0}\n'.format(p, i) for i, p in enumerate((1, 2, 2, 60), 1))
            source = root / 'source.ecc'
            subprocess.run(['java', '-cp', cp, 'GwasCatalogEccBuilder', str(source), '2026-10-22', str(schema)], input=rows, text=True, check=True)
            (root / 'forward.chain').write_text('chain 1 chr1 100 + 0 50 chr1 100 + 10 60 1\n50\n\n')
            (root / 'reverse.chain').write_text('chain 1 chr1 100 + 10 60 chr1 100 + 0 50 1\n50\n\n')
            outputs = [root / n for n in ('schema.tsv', 'rows.tsv', 'rejected.jsonl', 'stats.json')]
            subprocess.run(['java', '-Xmx512m', '-cp', cp, 'GwasCatalogProjection', str(source), str(root / 'forward.chain'), str(root / 'reverse.chain'), *map(str, outputs)], check=True)
            records = [r.split('\t') for r in outputs[1].read_text().splitlines()]
            self.assertEqual(['11', '12', '12'], [r[2] for r in records])
            self.assertEqual(['GWAS-1', 'GWAS-2', 'GWAS-3'], [r[4] for r in records])
            self.assertTrue(all(r[10] == '1E-400' for r in records))
            self.assertEqual(['1', '2', '2'], [r[11] for r in records])
            self.assertIn('SOURCE_GRCH38_CHR_POS\tReportedLocus\tchr_pos', outputs[0].read_text())
            self.assertEqual(3, json.loads(outputs[3].read_text())['records'])
            self.assertEqual(1, json.loads(outputs[3].read_text())['rejectedRecords'])
            # The target file must have target assembly metadata, never GRCh38 relabelled in catalog only.
            subprocess.run(['java', '-cp', cp, 'GwasCatalogEccBuilder', str(root / 'target.ecc'), '2026-10-22', str(outputs[0]), 'GRCh37'], input=outputs[1].read_text(), text=True, check=True)
            subprocess.run(['java', '-cp', cp, 'GwasCatalogProjection', 'verify', str(root / 'target.ecc'), str(outputs[1])], check=True)
            outputs[1].write_text(outputs[1].read_text().replace('1E-400', '2E-400', 1))
            mismatch = subprocess.run(['java', '-cp', cp, 'GwasCatalogProjection', 'verify', str(root / 'target.ecc'), str(outputs[1])], capture_output=True)
            self.assertNotEqual(0, mismatch.returncode)


if __name__ == '__main__': unittest.main()
