import json
from pathlib import Path
import tempfile
import unittest

from check_local_grch37_candidates import candidates


class LocalCandidateTest(unittest.TestCase):
    def test_only_local_names_are_candidates_and_old_ccf_is_not_ecc(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'screen_ccre').mkdir();(root/'gencode').mkdir()
            old=root/'screen_ccre/GRCh37_ENCODE_cCRE.ccf';old.touch()
            false=root/'gencode/kggseqv1.1_hg19_GEncode.txt.gz.ccf';false.touch()
            snapshot={'schema':'sdfa-resource-inventory/v1','snapshotId':'snap','host':'web01','generatedAt':'now',
                'resources':[dict(key='screen_ccre@GRCh37',resourceId='screen_ccre',name='ENCODE cCRE',assembly='GRCh37',priority='REUSE',files=[]),
                    dict(key='gencode@GRCh37',resourceId='gencode',name='GENCODE',assembly='GRCh37',priority='P1',files=[])]}
            result=candidates(snapshot,[root]);rows={r['resourceId']:r for r in result['resources']}
            self.assertEqual(rows['screen_ccre']['localCandidates'][0]['state'],'LEGACY_CCF_NOT_ECC')
            self.assertEqual(len(rows['gencode']['localCandidates']),1)
            self.assertIn('GEncode',rows['gencode']['localCandidates'][0]['path'])


if __name__=='__main__':unittest.main()
