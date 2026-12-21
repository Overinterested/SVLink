import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from local_web_resources import check_resource, prepare_resources


class LocalWebResourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'original.ecc'
        self.target = self.root / 'staged.ecc'
        self.source.write_bytes(b'original ECC payload')

    def indexed(self):
        backup = Path(str(self.target) + '.backup')
        backup.hardlink_to(self.source)
        self.target.write_bytes(b'original ECC payload plus verified coordinate options')
        self.manifest = Path(str(self.target) + '.coordinate-index.json')
        self.metadata = {
            'id': 'clinvar', 'status': 'SUCCEEDED',
            'resolvedSource': str(self.target), 'backup': str(backup),
            'sourceBytes': self.source.stat().st_size,
            'indexedBytes': self.target.stat().st_size,
            'originalSha256': hashlib.sha256(self.source.read_bytes()).hexdigest(),
            'indexedSha256': hashlib.sha256(self.target.read_bytes()).hexdigest(),
            'records': 3,
            'build': {'result': {'status': 'BUILT', 'records': 3}},
            'verification': {'result': {'status': 'PASSED', 'records': 3,
                                       'coordinateIndexExact': True,
                                       'compressedPayloadIdentical': True}},
        }
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps(self.metadata))

    def test_verified_indexed_resource_is_reused_without_overwrite(self):
        self.indexed()
        before = self.target.read_bytes()
        self.assertEqual('REUSE_INDEXED', check_resource(self.source, self.target, 'clinvar'))
        self.assertEqual(before, self.target.read_bytes())

    def test_same_hardlink_and_identical_copy_are_reused(self):
        self.target.hardlink_to(self.source)
        self.assertEqual('REUSE', check_resource(self.source, self.target, 'clinvar'))
        self.target.unlink()
        self.target.write_bytes(self.source.read_bytes())
        self.assertEqual('REUSE_IDENTICAL', check_resource(self.source, self.target, 'clinvar'))

    def test_unknown_difference_is_rejected(self):
        self.target.write_bytes(b'unrecognized data')
        with self.assertRaisesRegex(ValueError, '拒绝覆盖'):
            check_resource(self.source, self.target, 'clinvar')

    def test_changed_source_and_changed_index_are_rejected(self):
        self.indexed()
        self.target.write_bytes(b'damaged indexed ECC')
        with self.assertRaises(ValueError):
            check_resource(self.source, self.target, 'clinvar')
        self.target.write_bytes(b'original ECC payload plus verified coordinate options')
        self.source.write_bytes(b'changed source')
        with self.assertRaises(ValueError):
            check_resource(self.source, self.target, 'clinvar')

    def test_wrong_identity_and_incomplete_verification_are_rejected(self):
        self.indexed()
        for field, value in [('id', 'other'), ('status', 'BUILDING'), ('records', 4)]:
            saved = self.metadata[field]
            self.metadata[field] = value
            self.save()
            with self.assertRaises(ValueError):
                check_resource(self.source, self.target, 'clinvar')
            self.metadata[field] = saved
        self.metadata['verification']['result']['compressedPayloadIdentical'] = False
        self.save()
        with self.assertRaises(ValueError):
            check_resource(self.source, self.target, 'clinvar')

    def test_unrelated_backup_is_rejected(self):
        self.indexed()
        backup = Path(str(self.target) + '.backup')
        backup.unlink()
        backup.write_bytes(b'wrong backup')
        with self.assertRaises(ValueError):
            check_resource(self.source, self.target, 'clinvar')

    def test_missing_file_is_only_planned(self):
        self.assertEqual('LINK', check_resource(self.source, self.target, 'clinvar'))
        self.assertFalse(self.target.exists())

    def test_catalog_conflict_does_not_create_links_or_replace_catalog(self):
        catalog = self.root / 'data/perf/all-resources-cn405-20261023/catalog.json'
        catalog.parent.mkdir(parents=True)
        rows = [dict(id=f'resource-{i}', assembly='GRCh38', path=str(self.source))
                for i in range(19)]
        catalog.write_text(json.dumps(rows))
        run = self.root / 'run'
        run.mkdir()
        (run / 'catalog.json').write_text('previous catalog')
        conflict = run / 'resources/resource-18' / self.source.name
        conflict.parent.mkdir(parents=True)
        conflict.write_bytes(b'unrecognized resource')
        with patch.dict(os.environ, {'SVLINK_TEST_GENE_MODELS': ''}):
            with self.assertRaises(ValueError):
                prepare_resources(self.root, run)
        self.assertEqual('previous catalog', (run / 'catalog.json').read_text())
        self.assertFalse((run / 'resources/resource-0').exists())
        self.assertEqual(b'unrecognized resource', conflict.read_bytes())


if __name__ == '__main__':
    unittest.main()
