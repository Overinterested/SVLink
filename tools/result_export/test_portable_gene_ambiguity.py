import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tools.result_export.gene_locus_store import LocusReader, SCHEMA, canonical, materialize, sha256


class PortableGeneAmbiguityTest(unittest.TestCase):
    def test_ambiguous_symbol_does_not_abort_export_or_choose_an_arbitrary_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            identity = dict(schema=SCHEMA, sourceSha256='a' * 64, source='GENCODE', assembly='GRCh38', release='fixture')
            stage = root / 'models.sqlite'
            with sqlite3.connect(stage) as db:
                db.executescript('CREATE TABLE metadata(json TEXT); CREATE TABLE models(gene_id,chrom,chrom_key,model,sha256); CREATE TABLE aliases(key,gene_id,chrom);')
                db.execute('INSERT INTO metadata VALUES(?)', (json.dumps(identity),))
                for gid in ['G1', 'G2']:
                    raw = canonical({'geneId': gid, 'symbol': 'SHARED', 'chrom': 'chr2'})
                    db.execute('INSERT INTO models VALUES(?,?,?,?,?)', (gid, 'chr2', '2', gzip.compress(raw), hashlib.sha256(raw).hexdigest()))
                    db.executemany('INSERT INTO aliases VALUES(?,?,?)', [(gid, gid, 'chr2'), ('SHARED', gid, 'chr2')])
            reference = dict(identity, indexSha256=sha256(stage), indexBytes=stage.stat().st_size)
            target = root / reference['sourceSha256'] / reference['indexSha256']
            target.mkdir(parents=True)
            stage.rename(target / 'loci.sqlite')
            (target / 'manifest.json').write_text(json.dumps(reference))
            with LocusReader(root, reference) as reader:
                with self.assertRaisesRegex(ValueError, 'Ambiguous'):
                    reader.get('SHARED', '2')
            with self.assertWarnsRegex(UserWarning, 'Ambiguous.*SHARED'):
                result = materialize(root, {'gene': reference}, [{'id': 'G1'}, {'id': 'SHARED', 'chrom': '2'}])
            self.assertEqual(['G1'], list(result['GENCODE']))


if __name__ == '__main__':
    unittest.main()
