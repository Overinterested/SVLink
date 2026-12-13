import json
import tempfile
import unittest
from pathlib import Path
from audit_resources import audit


class ResourceAuditTest(unittest.TestCase):
    def test_annotation_locus_only_and_unselected_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ecc = root / 'ecc'
            ecc.mkdir()
            report = root / 'report'
            (report / 'data').mkdir(parents=True)
            files = [ecc / (name + '.ecc') for name in ('gencode', 'refseq', 'gnomad')]
            for file in files:
                file.write_bytes(b'fixture')
                Path(str(file) + '.ranges.tsv').write_text('contig\trange_start\trange_end\trecord_start\trecord_end\nchr1\t1\t200\t0\t2\n')
            annot = root / 'unified.annot'
            annot.write_text('#FileIndex\tresource\n1\tGENCODE\n2\tGENCODE\n')
            (report / 'data/manifest.json').write_text(json.dumps({'sourceAnnotation': str(annot), 'resourceSnapshots': [{'name': 'GENCODE', 'path': str(files[0])}]}))
            result = audit(ecc, report, [files[1]])
            states = {entry['relativePath']: entry for entry in result['entries']}
            self.assertEqual(states['gencode.ecc']['status'], 'ANNOTATION_HITS_CONFIRMED')
            self.assertEqual(states['gencode.ecc']['annotationHits'], 2)
            self.assertEqual(states['refseq.ecc']['status'], 'LOCUS_ONLY')
            self.assertEqual(states['gnomad.ecc']['status'], 'NOT_SELECTED_FOR_THIS_PREVIEW')
            self.assertEqual(result['annotationEccCount'], 1)
            self.assertEqual(states['refseq.ecc']['indexedRecords'], 3)


if __name__ == '__main__':
    unittest.main()
