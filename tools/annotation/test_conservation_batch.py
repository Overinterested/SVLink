import json
import csv
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get('ECC_JAR') and shutil.which('javac'), 'ECC_JAR and JDK needed')
class BatchTest(unittest.TestCase):
    def test_batch_matches_independent_brute_force_and_single_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);jar=os.environ['ECC_JAR'];scripts=Path(__file__).parent
            subprocess.run(['javac','-cp',jar,'-d',tmp,*[str(scripts/f) for f in ('ConservationEccBuilder.java','ConservationEccBatch.java','ConservationEccQuery.java')]],check=True)
            rng=random.Random(71);records=[];position=1
            for i in range(150):
                start=position;end=start+rng.randrange(1,8);score=rng.choice([-4.123,0,0.9,1.2])
                records.append((start,end,score));position=end+1+rng.randrange(0,4)
            file=root/'score.ecc'
            subprocess.run(['java','-cp',tmp+':'+jar,'ConservationEccBuilder','write',str(file),'fixture','test'],
                input=''.join(f'1\tchr1\t{a}\t{b}\t{s}\n' for a,b,s in records),universal_newlines=True,check=True,stdout=subprocess.PIPE)
            queries=[(rng.randrange(1,position),rng.randrange(1,position)) for _ in range(80)]
            queries=[(min(a,b),max(a,b)) for a,b in queries]+[(10,10),(position+1,position+5)]
            queryfile=root/'queries.tsv';queryfile.write_text(''.join(f'q{i}\t1\t{a}\t{b}\tinterval\n' for i,(a,b) in enumerate(queries))+'unknown\tchr99\t1\t10\tinterval\n')
            out=root/'result.tsv'
            subprocess.run(['java','-cp',tmp+':'+jar,'ConservationEccBatch',str(file),str(queryfile),str(out)],check=True)
            with out.open() as stream:results=list(csv.DictReader(stream,delimiter='\t'))
            for result,(left,right) in zip(results,queries):
                overlaps=[(max(0,min(right,b)-max(left,a)+1),s) for a,b,s in records]
                overlaps=[(bp,s) for bp,s in overlaps if bp]
                covered=sum(bp for bp,s in overlaps)
                self.assertEqual(covered,int(result['covered_bases']))
                if covered:
                    self.assertAlmostEqual(sum(bp*s for bp,s in overlaps)/covered,float(result['mean']),places=10)
                    self.assertEqual(min(s for bp,s in overlaps),float(result['min']))
                    self.assertEqual(max(s for bp,s in overlaps),float(result['max']))
                else:self.assertEqual('NO_COVERAGE',result['status'])
            self.assertEqual('CONTIG_NOT_INDEXED',results[-1]['status'])
            single=json.loads(subprocess.check_output(['java','-cp',tmp+':'+jar,'ConservationEccQuery',str(file),'1','10','10'],universal_newlines=True))
            self.assertEqual(single['coveredBases'],int(results[-3]['covered_bases']))


if __name__=='__main__':unittest.main()
