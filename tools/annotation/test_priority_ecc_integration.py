"""Run with SDFA_JAR, ECC_JAR and ANNOTATION_ECC_JAR set to local runtime JARs."""
import os
from pathlib import Path
import subprocess
import hashlib
import json
import tempfile
import unittest


@unittest.skipUnless(all(os.environ.get(k) for k in ('SDFA_JAR', 'ECC_JAR', 'ANNOTATION_ECC_JAR')),
                     'Set runtime JAR paths to run Java integration tests')
class EccIntegrationTests(unittest.TestCase):
    def test_clingen_changed_file_is_built_only_as_a_separate_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            raw=root/'releases/2026-10-09/GRCh38/raw/dosage/clingen'
            raw.mkdir(parents=True)
            source=raw/'ClinGen_gene_curation_list_GRCh38.tsv'
            source.write_text('#ClinGen Gene Curation Results\n#10 Oct,2026\n#Genomic Locations are reported on GRCh38 (hg38)\n#Gene Symbol\tGene ID\tGenomic Location\tHaploinsufficiency Score\nB\t2\tchr2:30-50\t3\nA\t1\tchr1:10-20\t30\n')
            metadata=root/'releases/2026-10-09/metadata'
            metadata.mkdir()
            report=metadata/'verification.json'
            report.write_text(json.dumps(dict(generatedAt='fixture',files=[dict(resourceId='clingen_gene',path=str(source),
                sha256=hashlib.sha256(source.read_bytes()).hexdigest(),status='FAILED',
                error='LOCAL_BASELINE_CHANGED; use a new release directory',previousSha256='0'*64)])))
            baseline=metadata/'verified-inputs.json'
            baseline.write_text('{"old":"retained"}')
            original_report=report.read_bytes()
            result=subprocess.run(['bash',str(Path(__file__).with_name('convert_clingen_gene_snapshot.sh'))],
                env=dict(os.environ,RESOURCE_ROOT=str(root),ECC_JAR=os.environ['ECC_JAR'],PRIORITY_SORT_MEMORY='16M'),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
            self.assertEqual(0,result.returncode,result.stdout+result.stderr)
            builds=list(root.glob('releases/2026-10-10/GRCh38/ecc-builds/*/ClinGen_gene'))
            self.assertEqual(1,len(builds))
            self.assertTrue((builds[0]/'ClinGen_gene.ecc').is_file())
            self.assertEqual(source.read_bytes(),(builds[0]/'source.tsv').read_bytes())
            provenance=json.loads((builds[0]/'provenance.json').read_text())
            self.assertEqual('2026-10-10',provenance['exportHeaderDate'])
            self.assertEqual('0'*64,provenance['previousSha256'])
            self.assertEqual(original_report,report.read_bytes())
            self.assertEqual('{"old":"retained"}',baseline.read_text())
            # A failed MD5 check must never be accepted as a new snapshot.
            value=json.loads(report.read_text());value['files'][0]['error']='OFFICIAL_MD5_MISMATCH'
            report.write_text(json.dumps(value))
            rejected=subprocess.run(['bash',str(Path(__file__).with_name('convert_clingen_gene_snapshot.sh'))],
                env=dict(os.environ,RESOURCE_ROOT=str(root),ECC_JAR=os.environ['ECC_JAR']),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertNotEqual(0,rejected.returncode)

    def test_second_script_builds_only_verified_inputs_and_preserves_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            raw=root/'releases/2026-10-09/GRCh38/raw'
            dosage=raw/'dosage/clingen'
            dosage.mkdir(parents=True)
            metadata=root/'releases/2026-10-09/metadata'
            metadata.mkdir(parents=True)
            runtime=root/'runtime'
            runtime.mkdir()
            for name,key in [('ecc-alpha-5.1.jar','ECC_JAR'),('annotation-ecc.jar','ANNOTATION_ECC_JAR')]:
                (runtime/name).symlink_to(os.environ[key])
            source=dosage/'ClinGen_gene_curation_list_GRCh38.tsv'
            source.write_text('#Genomic Locations GRCh38\n#Gene Symbol\tGene ID\tGenomic Location\nB\t2\tchr2:30-50\nA\t1\tchr1:10-20\n')
            metadata.joinpath('verification.json').write_text(json.dumps(dict(generatedAt='fixture',files=[dict(
                resourceId='clingen_gene',path=str(source),sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                status='FORMAT_VERIFIED_NO_OFFICIAL_CHECKSUM',sourceUrl='fixture')])) )
            # macOS does not ship flock; this fixture exercises build logic only,
            # while the production shell uses the real Linux flock executable.
            bin_dir=root/'bin'
            bin_dir.mkdir()
            bin_dir.joinpath('flock').write_text('#!/bin/sh\nexit 0\n')
            bin_dir.joinpath('flock').chmod(0o755)
            result=subprocess.run(['bash',str(Path(__file__).with_name('convert_verified_resources.sh'))],
                env=dict(os.environ,RESOURCE_ROOT=str(root),PATH=str(bin_dir)+':'+os.environ['PATH'],PRIORITY_SORT_MEMORY='16M'),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
            self.assertNotEqual(0,result.returncode)
            builds=list(root.glob('releases/2026-10-09/ecc-builds/*'))
            self.assertEqual(1,len(builds))
            gene_log=(builds[0]/'logs/ClinGen_gene.log').read_text()
            self.assertIn('[SUCCEEDED] ClinGen_gene',result.stdout,result.stdout+result.stderr+gene_log)
            self.assertTrue((builds[0]/'GRCh38/ClinGen_gene/ClinGen_gene.ecc').is_file())
            state=(builds[0]/'metadata/build-status.tsv').read_text()
            self.assertIn('SKIPPED_UNVERIFIED',state)
            self.assertFalse((builds[0]/'GRCh38/ClinVar_SV_20261004').exists())
            selected=subprocess.run(['bash',str(Path(__file__).with_name('convert_verified_resources.sh')),'--only','ClinGen_gene'],
                env=dict(os.environ,RESOURCE_ROOT=str(root),PATH=str(bin_dir)+':'+os.environ['PATH'],PRIORITY_SORT_MEMORY='16M'),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
            self.assertEqual(0,selected.returncode,selected.stdout+selected.stderr)
            runs=list(root.glob('releases/2026-10-09/ecc-builds/*'))
            newest=next(item for item in runs if item!=builds[0])
            selected_state=(newest/'metadata/build-status.tsv').read_text()
            self.assertEqual(7,selected_state.count('NOT_SELECTED'))
            self.assertEqual(1,selected_state.count('SUCCEEDED'))
            self.assertNotIn('SKIPPED_UNVERIFIED',selected_state)
            invalid=subprocess.run(['bash',str(Path(__file__).with_name('convert_verified_resources.sh')),'--only','Typo'],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertEqual(2,invalid.returncode)

    def test_real_generic_and_gene_ecc_read_and_range_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ecc = os.environ['ECC_JAR']
            subprocess.run(['javac', '-cp', ecc, '-d', tmp,
                            str(Path(__file__).with_name('VerifyResourceEcc.java')),
                            str(Path(__file__).with_name('AddEccRangeOptions.java')),
                            str(Path(__file__).with_name('SortedIntervalEccBuilder.java'))], check=True)
            normalized = root / 'normalized.tsv'
            normalized.write_text('chr1\t30\t60\tid3\t{}\nchr1\t1\t10\tid1\t{}\nchr2\t20\t20\tid2\t{}\n')
            output = root / 'fixture.ecc'
            subprocess.run(['java', '-Xmx1g', '-cp', os.environ['SDFA_JAR'] + ':' + ecc,
                            'edu.sysu.pmglab.sdfa.command.SDFAProgram', 'resource-build',
                            '--input', str(normalized), '--output', str(output), '--assembly', 'GRCh38',
                            '--contig-col', '0', '--start-col', '1', '--end-col', '2', '--id-col', '3',
                            '--threads', '1', '--block-size', '1'], check=True)
            indexed = root / 'indexed.ecc'
            subprocess.run(['java', '-cp', tmp+':'+ecc, 'AddEccRangeOptions', str(output), str(indexed), '1'], check=True)
            output = indexed
            verify = ['java', '-Xmx1g', '-cp', tmp + ':' + ecc, 'VerifyResourceEcc', str(output), 'GRCh38']
            subprocess.run(verify + ['3'], check=True)
            wrong_assembly = subprocess.run(verify[:-1] + ['T2T-CHM13v2.0'],
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(0, wrong_assembly.returncode)
            self.assertIn(b'assembly mismatch', wrong_assembly.stderr)
            mismatch = subprocess.run(verify + ['4'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(0, mismatch.returncode)
            self.assertIn(b'count mismatch', mismatch.stderr)
            sidecar = Path(str(output) + '.ranges.tsv')
            sidecar.write_text(sidecar.read_text().replace('chr1\t1\t10\t0\t0', 'chr1\t1\t11\t0\t0'))
            corrupt = subprocess.run(verify, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(0, corrupt.returncode)
            self.assertIn(b'Range coordinate bounds mismatch', corrupt.stderr)

            gtf = root / 'fixture.gtf'
            gtf.write_text('chr1\tRefSeq\tgene\t1\t100\t.\t+\t.\tgene_id "G1"; gene_name "GENE1";\n'
                           'chr1\tRefSeq\ttranscript\t1\t100\t.\t+\t.\tgene_id "G1"; transcript_id "T1";\n'
                           'chr1\tRefSeq\texon\t1\t30\t.\t+\t.\tgene_id "G1"; transcript_id "T1"; exon_number "1";\n')
            gene = root / 'gene.ecc'
            subprocess.run(['java', '-Xmx1g', '-cp', os.environ['ANNOTATION_ECC_JAR'] + ':' + ecc,
                            'edu.sysu.pmglab.easytools.annotation.AnnotationEccProgram', '--type', 'gtf',
                            '--input', str(gtf), '--output', str(gene), '--assembly', 'T2T-CHM13v2.0',
                            '--source', 'RefSeq', '--release', 'fixture', '--threads', '1', '--strict'], check=True)
            indexed_gene=root/'indexed_gene.ecc'
            subprocess.run(['java','-cp',tmp+':'+ecc,'AddEccRangeOptions',str(gene),str(indexed_gene),'1'],check=True)
            missing_option=subprocess.run(['java', '-Xmx1g', '-cp', tmp + ':' + ecc, 'VerifyResourceEcc', str(gene),
                            'T2T-CHM13v2.0', '3'], stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertNotEqual(0,missing_option.returncode)
            self.assertIn(b'Missing RESOURCE_RECORD_RANGES',missing_option.stderr)
            subprocess.run(['java', '-Xmx1g', '-cp', tmp + ':' + ecc, 'VerifyResourceEcc', str(indexed_gene),
                            'T2T-CHM13v2.0', '3'], check=True)

            sorted_output=root/'standalone.ecc'
            subprocess.run(['java','-cp',tmp+':'+ecc,'SortedIntervalEccBuilder',str(sorted_output),'fixture','test','GRCh38'],
                           input='1\tchr1\t1\t10\tid1\t{}\n1\tchr1\t1\t20\tid2\t{}\n23\tchrX\t20\t30\tid3\t{}\n',
                           universal_newlines=True,check=True)
            indexed_output=root/'standalone.indexed.ecc'
            subprocess.run(['java','-cp',tmp+':'+ecc,'AddEccRangeOptions',str(sorted_output),str(indexed_output),'1'],check=True)
            subprocess.run(['java','-cp',tmp+':'+ecc,'VerifyResourceEcc',str(indexed_output),'GRCh38','3'],check=True)
            inspect=subprocess.check_output(['java','-cp',tmp+':'+ecc,'AddEccRangeOptions','inspect',str(indexed_output)],universal_newlines=True)
            self.assertIn('chr1\t0-1',inspect)
            self.assertIn('chrX\t2-2',inspect)
            # Real reader confirms source attributes and ID survive the rewrite.
            probe=root/'RangeProbe.java'
            probe.write_text('''
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.util.*;
public class RangeProbe {
 public static void main(String[] args) throws Exception {
  ECCTable table=new ECCTable(args[0]);
  Map<String,String> ranges=table.getOptionValue("RESOURCE_RECORD_RANGES");
  if(!"0-1".equals(ranges.get("chr1")))throw new Exception("range");
  try(ECCReader reader=new ECCReader(table)) {
   BoxRecord row=reader.getRecord();reader.read(row);
   if(!"{}".equals(row.get("attributes"))||!"id1".equals(row.get("source_record_id")))throw new Exception("content changed");
  }
 }
}''')
            subprocess.run(['javac','-cp',ecc,'-d',tmp,str(probe)],check=True)
            subprocess.run(['java','-cp',tmp+':'+ecc,'RangeProbe',str(indexed_output)],check=True)
            bad=root/'bad.ecc'
            subprocess.run(['java','-cp',tmp+':'+ecc,'SortedIntervalEccBuilder',str(bad),'fixture','test','GRCh38'],
                input='1\tchr1\t30\t40\ta\t{}\n1\tchr1\t1\t20\tb\t{}\n',universal_newlines=True,check=True)
            rejected=subprocess.run(['java','-cp',tmp+':'+ecc,'AddEccRangeOptions',str(bad),str(root/'bad.indexed.ecc'),'1'],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertNotEqual(0,rejected.returncode)
            self.assertIn(b'not sorted',rejected.stderr)


if __name__ == '__main__':
    unittest.main()
