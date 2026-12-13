import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from conservation_manifest import snapshot,finalize


class ManifestTest(unittest.TestCase):
    def test_source_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'track.bw';source.write_bytes(b'fixture')
            snapshot(source,root/'source.json')
            source.write_bytes(b'changed source')
            with self.assertRaisesRegex(ValueError,'changed during conversion'):finalize(root,'track','test')

    def test_source_coverage_must_equal_ecc_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'track.bw';source.write_bytes(b'fixture')
            snapshot(source,root/'source.json')
            (root/'track.ecc.stats.json').write_text(json.dumps(dict(records=2,coveredBases=20,minimum=-1,maximum=0.5)))
            (root/'bigWigInfo.txt').write_text('basesCovered: 21\n')
            with self.assertRaisesRegex(ValueError,'covered-base count mismatch'):finalize(root,'track','test')


@unittest.skipUnless(os.environ.get('ECC_JAR') and shutil.which('javac'),'ECC_JAR and JDK required')
class ConservationEccTest(unittest.TestCase):
    def test_explicit_grch37_assembly_does_not_inherit_grch38_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);jar=os.environ['ECC_JAR'];script=Path(__file__).parent
            subprocess.run(['javac','-cp',jar,'-d',tmp,str(script/'ConservationEccBuilder.java'),str(script/'VerifyResourceEcc.java')],check=True)
            file=root/'track37.ecc'
            subprocess.run(['java','-cp',tmp+':'+jar,'ConservationEccBuilder','write',str(file),'fixture','test','GRCh37'],input='1\tchr1\t1\t2\t0.5\n',universal_newlines=True,check=True,stdout=subprocess.PIPE)
            subprocess.run(['java','-cp',tmp+':'+jar,'VerifyResourceEcc',str(file),'GRCh37','1'],check=True,stdout=subprocess.PIPE)
            wrong=subprocess.run(['java','-cp',tmp+':'+jar,'VerifyResourceEcc',str(file),'GRCh38','1'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertNotEqual(0,wrong.returncode)

    def test_embedded_blocks_cover_65536_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);jar=os.environ['ECC_JAR'];script=Path(__file__).parent
            subprocess.run(['javac','-cp',jar,'-d',tmp,str(script/'ConservationEccBuilder.java'),str(script/'VerifyResourceEcc.java')],check=True)
            data=''.join('1\tchr1\t{0}\t{0}\t0.5\n'.format(i) for i in range(1,65538))
            file=root/'track.ecc'
            subprocess.run(['java','-cp',tmp+':'+jar,'ConservationEccBuilder','write',str(file),'fixture','test'],
                input=data,universal_newlines=True,check=True,stdout=subprocess.PIPE)
            subprocess.run(['java','-cp',tmp+':'+jar,'VerifyResourceEcc',str(file),'GRCh38','65537'],check=True,stdout=subprocess.PIPE)
            rows=Path(str(file)+'.ranges.tsv').read_text().splitlines()
            self.assertEqual(3,len(rows))
            self.assertTrue(rows[1].endswith('\t0\t65535'))
            self.assertTrue(rows[2].endswith('\t65536\t65536'))

    def test_negative_score_zero_missing_gaps_sort_and_embedded_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);classes=root/'classes';classes.mkdir()
            script=Path(__file__).parent;jar=os.environ['ECC_JAR']
            subprocess.run(['javac','-cp',jar,'-d',str(classes),str(script/'ConservationEccBuilder.java'),str(script/'VerifyResourceEcc.java'),str(script/'ConservationEccQuery.java')],check=True)
            cmd=['java','-cp',str(classes)+':'+jar,'ConservationEccBuilder']
            # Each line stays one interval; source coordinates are BED0.
            normalized=subprocess.check_output(cmd+['normalize'],input='chrX\t100\t110\t-4.123\nchr1\t5\t6\t0\nchr1\t0\t2\t0.9\n',universal_newlines=True)
            records=sorted(normalized.splitlines(),key=lambda line:(int(line.split('\t')[0]),line.split('\t')[1],int(line.split('\t')[2]),int(line.split('\t')[3])))
            file=root/'track.ecc'
            subprocess.run(cmd+['write',str(file),'testtrack','fixture'],input='\n'.join(records)+'\n',universal_newlines=True,check=True)
            subprocess.run(['java','-cp',str(classes)+':'+jar,'VerifyResourceEcc',str(file),'GRCh38','3'],check=True)
            stats=json.loads(Path(str(file)+'.stats.json').read_text())
            self.assertEqual(13,stats['coveredBases']);self.assertEqual(-4.123,stats['minimum'])
            probe=root/'ScoreProbe.java'
            probe.write_text('''
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.util.*;
public class ScoreProbe {
 public static void main(String[] args) throws Exception {
  ECCTable table=new ECCTable(args[0]);
  Map<String,String> ranges=table.getOptionValue("RESOURCE_RECORD_RANGES");
  if(!"0-1".equals(ranges.get("chr1"))||!"2-2".equals(ranges.get("chrX")))throw new Exception("contig ranges");
  try(ECCReader reader=new ECCReader(table)) {
   BoxRecord row=reader.getRecord();reader.read(row);
   if(((Number)row.get("start")).longValue()!=1||((Number)row.get("end")).longValue()!=2)throw new Exception("coordinate conversion");
   if(((Number)row.get("score")).doubleValue()!=0.9)throw new Exception("score changed");
   reader.read(row);
   if(((Number)row.get("start")).longValue()!=6||((Number)row.get("score")).doubleValue()!=0)throw new Exception("zero or gap changed");
   reader.read(row);
   if(((Number)row.get("score")).doubleValue()!=-4.123)throw new Exception("negative score changed");
  }
 }
}''')
            subprocess.run(['javac','-cp',jar,'-d',str(classes),str(probe)],check=True)
            subprocess.run(['java','-cp',str(classes)+':'+jar,'ScoreProbe',str(file)],check=True)
            query=json.loads(subprocess.check_output(['java','-cp',str(classes)+':'+jar,'ConservationEccQuery',str(file),'1','1','6'],universal_newlines=True))
            self.assertEqual(3,query['coveredBases']);self.assertEqual(0.5,query['coverageFraction'])
            self.assertAlmostEqual(0.6,query['mean']);self.assertEqual(0,query['min']);self.assertEqual(0.9,query['max'])
            gap=json.loads(subprocess.check_output(['java','-cp',str(classes)+':'+jar,'ConservationEccQuery',str(file),'chr1','3','5'],universal_newlines=True))
            self.assertEqual('NO_COVERAGE',gap['status']);self.assertIsNone(gap['mean'])
            rejected=subprocess.run(cmd+['normalize'],input='chr1\t0\t2\tNaN\n',universal_newlines=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertNotEqual(0,rejected.returncode)

    def test_shell_continues_other_track_and_never_publishes_upstream_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);raw=root/'releases/2026-10-09/GRCh38/raw/interval/ucsc';raw.mkdir(parents=True)
            for track in ('phyloP100way','phastCons100way'):(raw/('hg38.'+track+'.bw')).write_bytes(b'fake bigWig fixture')
            bin_dir=root/'bin';bin_dir.mkdir()
            # Only the unavailable UCSC converter/tool is mocked here; Java ECC
            # writing, reading, options and publication checks are real.
            tools={
                'flock':'#!/bin/sh\nexit 0\n',
                'bigWigInfo':'#!/bin/sh\nprintf "basesCovered: 2\\n"\n',
                'bigWigToBedGraph':'''#!/bin/sh
printf 'chr1\t0\t2\t0.5\n' > "$2"
case "$1" in *phyloP*) echo 'simulated converter failure' >&2;exit 1;; esac
'''}
            for name,body in tools.items():p=bin_dir/name;p.write_text(body);p.chmod(0o755)
            output=root/'output'
            proc=subprocess.run(['bash',str(Path(__file__).with_name('prepare_conservation_ecc.sh'))],
                env=dict(os.environ,RESOURCE_ROOT=str(root),RESOURCE_RELEASE='2026-10-09',CONSERVATION_OUTPUT=str(output),
                    BIGWIGINFO_BIN=str(bin_dir/'bigWigInfo'),BIGWIGTOBEDGRAPH_BIN=str(bin_dir/'bigWigToBedGraph'),
                    PATH=str(bin_dir)+':'+os.environ['PATH'],CONSERVATION_SORT_MEMORY='16M',CONSERVATION_HEAP='1g'),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
            self.assertNotEqual(0,proc.returncode,proc.stdout+proc.stderr)
            self.assertIn('[FAILED] phyloP100way',proc.stdout)
            self.assertIn('[SUCCEEDED] phastCons100way',proc.stdout,proc.stdout+proc.stderr+(output/'logs/phastCons100way.log').read_text())
            self.assertFalse((output/'phyloP100way').exists())
            self.assertTrue((output/'phastCons100way/phastCons100way.ecc').is_file())
            manifest=json.loads((output/'phastCons100way/manifest.json').read_text())
            self.assertEqual(2,manifest['coveredBases'])
            self.assertFalse(manifest['webAvailable'])
            self.assertEqual(hashlib.sha256(b'fake bigWig fixture').hexdigest(),manifest['source']['sha256'])


if __name__=='__main__':unittest.main()
