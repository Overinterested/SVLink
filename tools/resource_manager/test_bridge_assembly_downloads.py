import gzip
from pathlib import Path
import tempfile
import unittest

from bridge_assembly_downloads import adopt, contained, export_transfer
from collection_pipeline import entries, resource_dir, save
from resource_inventory import hashes, read_json


class OfflineAssemblyTest(unittest.TestCase):
    def fixture(self, root):
        manifest = Path(__file__).with_name('collection-manifest.json')
        row = next(r for r in entries(manifest) if r['key'] == 'gnomad_sv@GRCh37@main')
        attempt = resource_dir(root, row) / 'downloads/fixture'
        attempt.mkdir(parents=True)
        source = attempt / row['filename']
        source.write_bytes(gzip.compress(b'#chrom\tstart\tend\nchr1\t0\t10\n'))
        dependencies = {}
        for name, content in [('chrom.sizes', 'chr1\t1000\n'),
                              ('assembly-report.txt', '# test GRCh37 assembly report\n')]:
            path = attempt / name
            path.write_text(content)
            dependencies[name] = dict(path=str(path), sha256=hashes(path, {}, 'all')['sha256'])
        evidence = dict(resourceId=row['id'], assembly=row['assembly'], release=row['release'],
                        sourceUrl=row['url'], coordinateSystem=row['coordinates'],
                        downloadedAt='2026-11-05T00:00:00+00:00',
                        source=dict(path=str(source), sha256=hashes(source, {}, 'all')['sha256']),
                        dependencies=dependencies)
        save(attempt / 'manifest.json', evidence)
        save(attempt.parent.parent / 'latest-download.json', dict(manifest=str(attempt / 'manifest.json')))
        export_transfer(root, manifest)
        return row, source

    def test_relocated_transfer_adopts_without_network_and_keeps_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            import shutil
            base = Path(temp)
            local, incoming, server = base/'local', base/'incoming', base/'server'
            row, _ = self.fixture(local)
            shutil.copytree(local, incoming)
            shutil.rmtree(local)
            adopt(server, incoming, run=False)
            self.assertFalse(server.exists())
            adopt(server, incoming, run=True)
            directory = resource_dir(server, row)
            pointer = read_json(directory / 'latest-download.json')
            evidence = read_json(Path(pointer['manifest']))
            self.assertTrue(Path(evidence['source']['path']).is_relative_to(incoming.resolve()))
            self.assertEqual('2026-11-05T00:00:00+00:00', evidence['offlineDownloadEvidence']['downloadedAt'])
            self.assertEqual('SUCCEEDED', read_json(Path(evidence['offlineDownloadEvidence']['importOperation']))['status'])
            adopt(server, incoming, run=True)
            self.assertEqual(pointer, read_json(directory / 'latest-download.json'))

    def test_corrupt_source_refused_before_adoption(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            _, source = self.fixture(base/'incoming')
            source.write_bytes(source.read_bytes() + b'corruption')
            with self.assertRaisesRegex(ValueError, 'checksum/size mismatch'):
                adopt(base/'server', base/'incoming', run=True)
            self.assertFalse((base/'server').exists())

    def test_transfer_path_cannot_escape_incoming_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, 'outside incoming'):
                contained(Path(temp), '../outside')


if __name__ == '__main__':
    unittest.main()
