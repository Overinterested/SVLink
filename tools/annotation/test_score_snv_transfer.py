import gzip
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from transfer_score_snv_resources import digest,pack_one,import_one


class TransferTest(unittest.TestCase):
    def fixture(self,root,name):
        source=root/name;source.mkdir()
        if name=='dbnsfp':
            files=['dbNSFP.ecc','dbNSFP.ecc.ranges.tsv','records.tsv.gz','records.tsv.gz.csi','schema.json']
            for extra in ('ecc-stats.json','normalization.json','header.tsv','schema.tsv','contigs.txt','source-snapshot.json'):
                (source/extra).write_text('{}')
            manifest=dict(schema='dbnsfp-grouped-v4',assembly='GRCh38',release='5.4a',
                normalization=dict(outputRecords=2),eccStats=dict(records=2),licenseStatus='review_required')
        else:
            files=[name+'.ecc',name+'.ecc.ranges.tsv',name+'.ecc.stats.json','source.json','bigWigInfo.txt']
            manifest=dict(schema='conservation-score-v1',resource=name,assembly='GRCh38',records=2,release='test')
        hashes={}
        for file in files:
            path=source/file
            if file=='records.tsv.gz':
                path.write_bytes(gzip.compress(b'#chrom\tpos\tref\talt\tsource_row\tSIFT_score\n1\t10\tA\tC\t2\t0.1\n'))
            else:path.write_text('fixture '+file)
            hashes[file]=dict(sha256=digest(path),bytes=path.stat().st_size)
        manifest['files']=hashes
        (source/'manifest.json').write_text(json.dumps(manifest))
        (source/'checksums.sha256').write_text('fixture')
        (source/'huge-raw-do-not-pack.tsv').write_text('must not be in archive')
        return source

    def test_three_packages_import_with_exact_details_and_separate_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archives=root/'archives';output=root/'imported'
            for name in ('phyloP100way','phastCons100way','dbnsfp'):
                source=self.fixture(root,name);pack_one(source,name,archives)
                archive=archives/(name+'-grch38-20261013.tar.gz')
                with tarfile.open(str(archive)) as stream:
                    self.assertFalse(any('huge-raw' in x.name for x in stream.getmembers()))
                import_one(archive,output)
                self.assertEqual((source/(name+'.ecc' if name!='dbnsfp' else 'dbNSFP.ecc')).read_bytes(),
                    (output/name/(name+'.ecc' if name!='dbnsfp' else 'dbNSFP.ecc')).read_bytes())
            manifest=json.loads((output/'dbnsfp/query-manifest.json').read_text())
            self.assertEqual(['chrom','pos','ref','alt','source_row','SIFT_score'],manifest['columns'])
            catalog=json.loads((output/'specialized-resources.json').read_text())
            self.assertEqual(3,len(catalog));self.assertTrue(all(not x['webAvailable'] for x in catalog))
            self.assertFalse(any(x.name.endswith('.building') for x in output.iterdir()))

    def test_changed_source_hash_cannot_publish_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.fixture(root,'phyloP100way');(source/'phyloP100way.ecc').write_text('damaged')
            with self.assertRaises(ValueError):pack_one(source,'phyloP100way',root/'archives')
            self.assertFalse((root/'archives/phyloP100way-grch38-20261013.tar.gz').exists())

    def test_incomplete_dbnsfp_counts_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.fixture(root,'dbnsfp')
            manifest=json.loads((source/'manifest.json').read_text());manifest['eccStats']['records']=1
            (source/'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):pack_one(source,'dbnsfp',root/'archives')

    def test_archive_hash_and_path_escape_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=root/'evil.tar.gz'
            transfer=dict(schema='score-snv-transfer-v1',id='dbnsfp',files={'../../outside':dict(bytes=4,sha256='0'*64)})
            with tarfile.open(str(archive),'w:gz') as stream:
                data=json.dumps(transfer).encode();member=tarfile.TarInfo('dbnsfp/transfer-manifest.json');member.size=len(data);stream.addfile(member,io.BytesIO(data))
                member=tarfile.TarInfo('dbnsfp/../../outside');member.size=4;stream.addfile(member,io.BytesIO(b'evil'))
            sidecar=Path(str(archive)+'.sha256');sidecar.write_text('0'*64+'  evil.tar.gz\n')
            with self.assertRaisesRegex(ValueError,'SHA-256'):import_one(archive,root/'out')
            sidecar.write_text(digest(archive)+'  evil.tar.gz\n')
            with self.assertRaisesRegex(ValueError,'Unsafe'):import_one(archive,root/'out')
            self.assertFalse((root/'outside').exists());self.assertFalse((root/'out/dbnsfp').exists())


if __name__=='__main__':unittest.main()
