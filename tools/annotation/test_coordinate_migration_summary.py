import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.annotation.summarize_coordinate_migration import summarize


class PublicationSummaryTest(unittest.TestCase):
    def fixture(self, root):
        source, backup = root / 'source.ecc', root / 'source.ecc.backup'
        source.write_bytes(b'indexed')
        backup.write_bytes(b'original')
        measure = dict(seconds=1, peakRssBytes=1024)
        row = dict(id='reference', source=str(source), resolvedSource=str(source), status='SUCCEEDED',
                   backup=str(backup), records=2, sourceBytes=8, indexedBytes=7,
                   originalSha256=hashlib.sha256(b'original').hexdigest(),
                   indexedSha256=hashlib.sha256(b'indexed').hexdigest(), build=measure,
                   verification=dict(**measure, result=dict(status='PASSED', coordinateIndexExact=True,
                                                            compressedPayloadIdentical=True, records=2)))
        status = dict(run=True, host='fixture', resources=[row])
        (root / 'selection.json').write_text(json.dumps([dict(id='reference', path=str(source))]))
        path = root / 'status.json'
        path.write_text(json.dumps(status))
        return path, status

    def test_valid_publication_and_backup_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, status = self.fixture(root)
            report = summarize(path, root / 'accepted')
            self.assertEqual(1, report['migrated'])
            self.assertEqual(-1, report['addedBytes'])
            Path(status['resources'][0]['backup']).write_bytes(b'corrupt!')
            with self.assertRaisesRegex(ValueError, 'Backup SHA-256 changed'):
                summarize(path, root / 'rejected')
            self.assertFalse((root / 'rejected').exists())

    def test_incomplete_batch_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, _ = self.fixture(root)
            selection = json.loads((root / 'selection.json').read_text())
            selection.append(dict(id='pending', path='/pending.ecc'))
            (root / 'selection.json').write_text(json.dumps(selection))
            with self.assertRaisesRegex(ValueError, 'complete selection'):
                summarize(path, root / 'rejected')
            self.assertFalse((root / 'rejected').exists())

    def test_dry_run_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, status = self.fixture(root)
            status['run'] = False
            path.write_text(json.dumps(status))
            with self.assertRaisesRegex(ValueError, 'dry-run'):
                summarize(path, root / 'rejected')


if __name__ == '__main__':
    unittest.main()
