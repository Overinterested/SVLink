import json
from pathlib import Path
import tempfile
import unittest
from review_attribute_samples import inspect


class SampleReviewTest(unittest.TestCase):
    def test_vcf_tail_and_bed_misclassification_are_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/'samples.jsonl'
            def sample(rid,start,end,raw):
                return dict(recordIndex=0,fields=dict(contig='chr1',start=start,end=end,source_record_id=rid,
                    attributes='chr1\t{}\t{}\t{}\t{}'.format(start,end,rid,raw)))
            vcf=sample('id:ALT1',10,20,'chr1 10 id N <DEL> . PASS SVTYPE=DEL;END=20;AF=0.1 GT:GQ 0/1:50 0/0:60')
            bed=sample('EH38E1',11,20,'chr1 10 20 EH38E1 0 . 10 20 255,0,0 pELS')
            file.write_text('\n'.join(json.dumps(r) for r in [vcf,bed])+'\n')
            value=inspect(file);c=value['counts']
            self.assertEqual(c.get('legacyParserContaminatedLastInfo',0),0)
            self.assertEqual(c.get('legacyParserEmptyAttributes',0),0)
            self.assertEqual(c['bed0ToInclusiveMatches'],1)
            self.assertEqual(value['sampleColumnRange'],[2,2])
            self.assertEqual(value['examples'][0]['AF'],'0.1')
            self.assertGreater(value['estimatedSampleCharsRemoved'],0)


if __name__=='__main__':unittest.main()
