import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class ObjectStoreTest(unittest.TestCase):
    def test_byte_budget_reports_utf8_size_without_storing_record(self):
        from object_store import MAX_RECORD_BYTES, ObjectWriter
        self.assertEqual(MAX_RECORD_BYTES, 268435456)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = {'recordKey': 'gene:aa', 'resourceId': 'gene', 'value': '\u6c49\t"'}
            size = len(json.dumps(record, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
            with patch('object_store.MAX_RECORD_BYTES', size - 1):
                with self.assertRaisesRegex(ValueError, f'serializedBytes={size} limitBytes={size - 1}'):
                    ObjectWriter(root).put(record)
            self.assertFalse((root / 'objects').exists())

    def test_independent_members_and_integrity(self):
        from object_store import ObjectWriter, read_object, compact_record
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with ObjectWriter(root) as writer:
                first = {'recordKey': 'gene:aa000001', 'resourceId': 'gene', 'recordId': 'G1',
                         'rawAttributes': 'A' * 200000, 'fields': []}
                second = {**first, 'recordKey': 'gene:aa000002', 'recordId': 'G2'}
                a, b = writer.put(first), writer.put(second)
            self.assertEqual(a['path'], b['path'])
            self.assertGreater(b['offset'], a['offset'])
            self.assertEqual(read_object(root, a), first)
            self.assertEqual(read_object(root, b), second)
            compact = compact_record(first, a)
            self.assertNotIn('rawAttributes', compact)
            self.assertLess(len(json.dumps(compact)), 2048)
            with self.assertRaises(ValueError):
                read_object(root, {**a, 'path': '../outside.gz'})
            with self.assertRaises(ValueError):
                read_object(root, {**a, 'sha256': '0' * 64})

    def test_colon_and_slash_record_keys_use_real_hash_prefix(self):
        from object_store import record_prefix
        self.assertEqual(record_prefix('gnomad_sv:aabb1234'), 'aa')
        self.assertEqual(record_prefix('gnomad_sv/aabb1234'), 'aa')


if __name__ == '__main__':
    unittest.main()
