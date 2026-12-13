import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]


@unittest.skipUnless(shutil.which('bgzip') and shutil.which('tabix'),'Requires HTSlib')
class DbnsfpReenableTest(unittest.TestCase):
    def test_real_two_assembly_build_index_install_and_positive_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'runtime').mkdir()
            for name in ('ecc-alpha-5.1.jar','SDFA5.0.jar','annotate-ecc.jar'):
                (root/'runtime'/name).symlink_to(REPO/'backend/libs'/name)
            source=root/'dbNSFP_grch38.gz'
            source.write_bytes(gzip.compress(('#chr\tpos(1-based)\tref\talt\thg19_chr\thg19_pos(1-based)\tCADD_raw\tCADD_phred\tCADD_raw_rankscore\n'
                   '1\t200\tA\tC\t2\t100\t-1.25\t10\t0.2\n1\t201\tA\tG\t2\t102\t0\t2\t0.1\n').encode()))
            built=root/'source38'
            env=dict(os.environ,DBNSFP_HEAP='512m',DBNSFP_THREADS='1',DBNSFP_SORT_MEMORY='32M')
            subprocess.run(['bash',str(REPO/'tools/annotation/build_dbnsfp_ecc.sh'),'--input',str(source),'--output',str(built),'--ecc-jar',str(root/'runtime/ecc-alpha-5.1.jar')],env=env,check=True,capture_output=True)
            p=subprocess.run([sys.executable,str(HERE/'reenable_dbnsfp.py'),'--root',str(root),'--grch38-ecc',str(built/'dbNSFP.ecc'),
                '--grch37-source',str(source),'--output',str(root/'checked'),'--java','java','--javac','javac','--heap','512m',
                '--build-heap','512m','--threads','1','--sort-memory','32M','--build-missing-grch37','--run','--refresh-inventory'],capture_output=True,text=True)
            self.assertEqual(0,p.returncode,p.stdout+p.stderr)
            results=json.loads((root/'checked/status.json').read_text())
            self.assertEqual(['PASSED','PASSED'],[r['status'] for r in results])
            self.assertTrue((root/'checked/dbnsfp-context.jar').is_file())
            for assembly in ('GRCh37','GRCh38'):
                pointer=root/'management'/('dbnsfp-context-'+assembly+'.ecc-path')
                self.assertEqual(str((root/'checked'/assembly/'context.ecc').resolve()),pointer.read_text().strip())
                self.assertFalse((root/'management'/('latest-dbnsfp-context-path.txt')).exists())
            self.assertTrue((built/'dbNSFP.ecc').is_file())
            for assembly,chrom,pos in [('GRCh38','1',200),('GRCh37','2',100)]:
                dest=root/'checked'/assembly
                inspection=json.loads((dest/'inspection.json').read_text())
                self.assertEqual(dict(stepBp=1000000,contigs=1),inspection['coordinateIndex'])
                hit=json.loads((dest/'smoke.json').read_text())['items'][0]
                self.assertEqual((chrom,pos),(hit['chrom'],hit['pos']))
                self.assertEqual([-1.25],hit['values']['CADD_raw'])
            snapshot=json.loads((root/'management/report/snapshot.json').read_text())
            for assembly in ('GRCh37','GRCh38'):
                row=next(r for r in snapshot['resources'] if r['key']=='dbnsfp@'+assembly)
                self.assertEqual(1,row['passedEccCount'])


if __name__=='__main__':unittest.main()
