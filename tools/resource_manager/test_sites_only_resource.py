import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
SDFA=Path(os.environ.get('SDFA_HOME',HERE.parents[1]/'.local/SDFA5.0'))
SAMPLES=HERE.parents[1]/'data/resource-management/server-reviews/selected-review-20261020T144649Z-40351'


@unittest.skipUnless((SDFA/'dist/lib/ecc-alpha-5.1.jar').is_file() and SAMPLES.is_dir(),'Local Java runtime and captured samples required')
class SitesOnlyTest(unittest.TestCase):
    def test_real_samples_transform_verify_and_audit_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);classes=root/'classes';classes.mkdir()
            sources=[HERE/n for n in ['AuditResourceEcc.java','SitesOnlyResourceEcc.java','SampleToEccFixture.java','ProbeResourceAttributes.java']]
            sources.append(SDFA/'src/edu/sysu/pmglab/sdfa/command/AnnotateEccProgram.java')
            subprocess.run(['javac','-source','8','-target','8','-cp',str(SDFA/'dist/lib/*'),'-d',str(classes),*map(str,sources)],check=True)
            cp=str(classes)+os.pathsep+str(SDFA/'dist/lib/*')
            for prefix,mode in [('0001','vcf'),('0004','vcf'),('0005','vcf'),('0006','ccre')]:
                source=root/(prefix+'.ecc');derived=root/(prefix+'-derived.ecc')
                sample=next(SAMPLES.glob(prefix+'*.samples.jsonl'))
                subprocess.run(['java','-cp',cp,'SampleToEccFixture',str(sample),str(source)],check=True,capture_output=True)
                before=source.read_bytes()
                for action in ('write','verify'):
                    subprocess.run(['java','-Xmx256m','-cp',cp,'SitesOnlyResourceEcc',action,str(source),str(derived),mode],check=True,capture_output=True)
                report=root/(prefix+'.json')
                subprocess.run(['java','-Xmx128m','-cp',cp,'AuditResourceEcc',str(derived),str(report)],check=True,capture_output=True)
                self.assertEqual(json.loads(report.read_text())['status'],'PASSED')
                self.assertEqual(json.loads(Path(str(derived)+'.stats.json').read_text())['records'],12)
                self.assertEqual(before,source.read_bytes())
                repeated=subprocess.run(['java','-cp',cp,'SitesOnlyResourceEcc','write',str(source),str(derived),mode],capture_output=True)
                self.assertNotEqual(repeated.returncode,0)
            probe=subprocess.run(['java','-cp',cp,'ProbeResourceAttributes',*map(str,sorted(SAMPLES.glob('*.samples.jsonl')))],text=True,capture_output=True,check=True)
            self.assertEqual(len(probe.stdout.splitlines()),7)
            for line in probe.stdout.splitlines():
                self.assertIn('lastInfoContaminated=0',line);self.assertIn('lastInfoDropped=0',line);self.assertIn('emptyAttributes=0',line)


if __name__=='__main__':unittest.main()
