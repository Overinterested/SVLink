import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
SCRIPT=HERE/'package_sites_only_resources.py'


class PackageSitesOnlyTest(unittest.TestCase):
    def test_accepts_audit_schema_expected_records_and_reads_range_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);derived=root/'derived';derived.mkdir()
            (root/'management/ecc-audits/sites-only-derived').mkdir(parents=True)
            resources=[('1000g_sv','1000G_SV_freezeV3_GRCh38.ecc','known_sv'),
                       ('hgsvc3_insdel','HGSVC3_INSDEL_GRCh38.ecc','known_sv'),
                       ('hgsvc3_inv','HGSVC3_INV_GRCh38.ecc','known_sv'),
                       ('encode','ENCODE_cCRE_GRCh38.ecc','regulatory')]
            status=[]
            for rid,filename,_ in resources:
                directory=derived/rid;directory.mkdir()
                ecc=directory/filename;ecc.write_bytes(b'ecc fixture '+rid.encode())
                count=12
                (directory/'manifest.json').write_text(json.dumps(dict(sourceIdentityVerified=False,publicDeploymentEnabled=False,release='fixture')))
                Path(str(ecc)+'.stats.json').write_text(json.dumps(dict(records=count)))
                (directory/'audit.json').write_text(json.dumps(dict(schema='sdfa-ecc-stream-audit/v1',status='PASSED',
                    scanComplete=True,expectedRecords=count,recordsRead=count,rangeCheck='PASSED')))
                operations=directory/'operations';operations.mkdir();(operations/'op.json').write_text('{}')
                status.append(dict(resource=rid,status='SUCCEEDED',path=str(ecc),records=count))
            (derived/'status.json').write_text(json.dumps(status))
            query=derived/'query-validation-20261020T181546Z';query.mkdir()
            (query/'validation.json').write_text(json.dumps(dict(status='PASSED',positiveQueries=48,negativeQueries=1,
                genotypeColumnsIncluded=False,activeCatalogChanged=False)))
            audit_dir=root/'management/ecc-audits/sites-only-derived'
            (audit_dir/'summary.json').write_text('{}')
            archive=root/'bundle.tar.gz'
            subprocess.run([sys.executable,str(SCRIPT),'--root',str(root),'--derived',str(derived),'--output',str(archive)],check=True,capture_output=True,text=True)
            self.assertTrue(archive.is_file())
            self.assertTrue(Path(str(archive)+'.sha256').is_file())
            self.assertEqual(len(status),4)


if __name__=='__main__':unittest.main()
