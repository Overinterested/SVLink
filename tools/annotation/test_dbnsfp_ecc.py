import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from dbnsfp_ecc_schema import field_spec, validate_numeric, stream
from contextlib import redirect_stdout
import io

ALOFT_NESTED_VALUE = '.;.;.;.;.;0.1543|0.09275;.;.;.;.;.;.;.;.'


class SchemaTest(unittest.TestCase):
    def test_grch37_uses_explicit_hg19_coordinates_not_primary_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'dbNSFP_grch37.gz'
            header = '#chr\tpos(1-based)\tref\talt\thg19_chr\thg19_pos(1-based)\n'
            source.write_bytes(gzip.compress((header + '1\t200\tA\tC\t2\t100\n1\t201\tA\tG\t.\t.\n').encode()))
            out = io.StringIO()
            with redirect_stdout(out):
                stream(source, root, assembly='GRCh37')
            self.assertEqual(['2', '2', '100'], out.getvalue().split('\t')[:3])
            schema = json.loads((root / 'schema.json').read_text())
            self.assertEqual('GRCh37', schema['assembly'])
            self.assertEqual(['hg19_chr', 'hg19_pos(1-based)'], schema['coordinateColumns'])
            self.assertEqual(1, json.loads((root / 'normalization.json').read_text())['missingPrimaryCoordinates'])

    def test_frequency_and_count_types_keep_small_values_and_exact_counts(self):
        self.assertEqual(('Population_gnomAD4_1', 'float64Array'), field_spec('gnomAD4.1_joint_AF'))
        self.assertEqual(('Population_gnomAD4_1', 'float64Array'), field_spec('gnomAD4.1_joint_AC'))
        for name in ('RegeneronME_AFR_AC', 'AllofUs_ALL_AN', 'ALFA_Total_AC', 'TOPMed_frz8_AC', 'gnomAD4.1_joint_nhomalt'):
            self.assertEqual('float64Array', field_spec(name)[1])
        self.assertEqual(('Predictor_SIFT', 'float16Array'), field_spec('SIFT_score'))
        self.assertEqual(('Clinical', 'string'), field_spec('clinvar_clnsig'))

    def test_numeric_preflight_keeps_fractional_counts_but_rejects_fractional_coordinates(self):
        validate_numeric('0.5;.;1.25;2e-3', field_spec('RegeneronME_AFR_AC')[1])
        with self.assertRaises(ValueError):
            validate_numeric('0.5', 'int64Array')

    def test_all_aloft_fields_preserve_nested_source_text(self):
        for field in ('Aloft_Fraction_transcripts_affected', 'Aloft_pred', 'Aloft_Confidence', 'Aloft_unknown'):
            self.assertEqual(('Constraint_Aloft', 'string'), field_spec(field))
        for field in ('Aloft_prob_Tolerant', 'Aloft_prob_Recessive', 'Aloft_prob_Dominant'):
            self.assertEqual(('Constraint_Aloft', 'string'), field_spec(field))
            validate_numeric(ALOFT_NESTED_VALUE, field_spec(field)[1])
        validate_numeric('1/1;0/2;.', field_spec('Aloft_Fraction_transcripts_affected')[1])


@unittest.skipUnless(os.environ.get('ECC_JAR') and shutil.which('bgzip') and shutil.which('tabix'),
                     'Set ECC_JAR and install HTSlib for real ECC tests')
class DbnsfpConversionTest(unittest.TestCase):
    header = '#chr\tpos(1-based)\tref\talt\taapos\tgenename\tSIFT_score\tESM1b_score\tgnomAD4.1_joint_AF\tgnomAD4.1_joint_AC\tTOPMed_frz8_AC\tRegeneronME_AFR_AC\tclinvar_clnsig\tDenisova\tAloft_Fraction_transcripts_affected\tAloft_prob_Tolerant'
    line = '1\t65565\tA\tC\t1\tOR4F5\t0.1;.;0\t-6.0662003\t0.0000000001\t0.0;2.0\t.;2.0\t0.5;.;1.25;2e-3\t.\t./.\t1/1;0/2;.\t' + ALOFT_NESTED_VALUE

    def run_build(self, root, content):
        source = root / 'input.gz'
        source.write_bytes(content)
        output = root / 'output'
        proc = subprocess.run(['bash', str(Path(__file__).with_name('build_dbnsfp_ecc.sh')),
                               '--input', str(source), '--output', str(output), '--ecc-jar', os.environ['ECC_JAR']],
                              env=dict(os.environ, DBNSFP_THREADS='1', DBNSFP_HEAP='1g', DBNSFP_SORT_MEMORY='32M'),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return proc, output

    def test_grouped_ecc_numeric_roundtrip_and_exact_indexed_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Unsorted positions, duplicate alleles and source rows all survive.
            content = self.header + '\n' + self.line.replace('65565', '70000') + '\n' + self.line + '\n' + self.line + '\n'
            proc, output = self.run_build(root, gzip.compress(content.encode()))
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            manifest = json.loads((output / 'manifest.json').read_text())
            self.assertEqual(3, manifest['normalization']['outputRecords'])
            self.assertEqual('dbnsfp-grouped-v4', manifest['schema'])
            hits = subprocess.check_output(['tabix', str(output / 'records.tsv.gz'), '1:65565-65565'], universal_newlines=True)
            self.assertEqual(2, len(hits.splitlines()))
            self.assertIn('-6.0662003\t0.0000000001', hits)
            self.assertIn('\t.\t./.', hits)
            self.assertIn('1/1;0/2;.', hits)
            self.assertIn(ALOFT_NESTED_VALUE, hits)
            self.assertIn('0.5;.;1.25;2e-3', hits)
            probe = root / 'Probe.java'
            probe.write_text('''
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.container.array.*;
public class Probe {
 public static void main(String[] args) throws Exception {
  try(ECCReader reader=new ECCReader(args[0])) {
   BoxRecord row=reader.getRecord(); if(!reader.read(row)) throw new Exception("empty");
   FloatArray sift=row.get("Predictor_SIFT","SIFT_score");
   if(sift.length()!=3||!Float.isNaN(sift.get(1))||sift.get(2)!=0||Math.abs(sift.get(0)-0.1)>0.0002) throw new Exception("half or missing element");
   FloatArray esm=row.get("Predictor_ESM1b","ESM1b_score");
   if(Math.abs(esm.get(0)+6.0662003)>0.01) throw new Exception("negative score");
   DoubleArray af=row.get("Population_gnomAD4_1","gnomAD4.1_joint_AF");
   if(af.get(0)!=1e-10) throw new Exception("rare AF lost");
   DoubleArray ac=row.get("Population_gnomAD4_1","gnomAD4.1_joint_AC");
   if(ac.get(0)!=0||ac.get(1)!=2) throw new Exception("decimal integer parsing");
   DoubleArray topmed=row.get("Population_TOPMed","TOPMed_frz8_AC");
   if(!Double.isNaN(topmed.get(0))||topmed.get(1)!=2) throw new Exception("population missing sentinel");
   DoubleArray regen=row.get("Population_RegeneronME","RegeneronME_AFR_AC");
   if(regen.get(0)!=0.5||!Double.isNaN(regen.get(1))||regen.get(2)!=1.25||regen.get(3)!=0.002) throw new Exception("fractional count lost");
   if(!"./.".equals(row.get("AncientGenome","Denisova"))) throw new Exception("genotype changed");
   if(!"1/1;0/2;.".equals(row.get("Constraint_Aloft","Aloft_Fraction_transcripts_affected"))) throw new Exception("fraction expression lost");
   String prob=row.get("Constraint_Aloft","Aloft_prob_Tolerant");
   if(!".;.;.;.;.;0.1543|0.09275;.;.;.;.;.;.;.;.".equals(prob)) throw new Exception("Aloft nested value changed: "+prob);
  }
 }
}''')
            subprocess.run(['javac', '-cp', os.environ['ECC_JAR'], '-d', str(root), str(probe)], check=True)
            subprocess.run(['java', '-cp', str(root) + ':' + os.environ['ECC_JAR'], 'Probe', str(output / 'dbNSFP.ecc')], check=True)

    def test_grch37_ecc_and_tabix_use_hg19_while_preserving_grch38_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'dbNSFP_grch37.gz';output=root/'output'
            content='#chr\tpos(1-based)\tref\talt\thg19_chr\thg19_pos(1-based)\n1\t200\tA\tC\t2\t100\n'
            source.write_bytes(gzip.compress(content.encode()))
            p=subprocess.run(['bash',str(Path(__file__).with_name('build_dbnsfp_ecc.sh')),'--input',str(source),'--output',str(output),'--ecc-jar',os.environ['ECC_JAR'],'--assembly','GRCh37'],env=dict(os.environ,DBNSFP_THREADS='1',DBNSFP_HEAP='512m',DBNSFP_SORT_MEMORY='32M'),capture_output=True,text=True)
            self.assertEqual(0,p.returncode,p.stdout+p.stderr)
            self.assertEqual('GRCh37',json.loads((output/'manifest.json').read_text())['assembly'])
            hits=subprocess.check_output(['tabix',str(output/'records.tsv.gz'),'2:100-100'],text=True)
            self.assertTrue(hits.startswith('2\t100\tA\tC\t2\t1\t200'),hits)

    def test_truncated_source_never_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, output = self.run_build(Path(tmp), gzip.compress((self.header + '\n' + self.line + '\n').encode())[:-8])
            self.assertNotEqual(0, proc.returncode)
            self.assertFalse(output.exists())
            self.assertTrue(Path(str(output) + '.building').exists())

    def test_bad_column_count_never_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, output = self.run_build(Path(tmp), gzip.compress((self.header + '\n1\t2\tA\tC\n').encode()))
            self.assertNotEqual(0, proc.returncode)
            self.assertFalse(output.exists())
            self.assertIn('Column count mismatch', proc.stderr)

    def test_early_numeric_error_does_not_wait_for_external_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = self.line.replace('\t1\tOR4F5', '\t0.5\tOR4F5')
            proc, output = self.run_build(Path(tmp), gzip.compress((self.header + '\n' + bad + '\n').encode()))
            self.assertNotEqual(0, proc.returncode)
            self.assertFalse(output.exists())
            self.assertIn('source_row=2 field=aapos', proc.stderr)
            self.assertFalse((Path(str(output) + '.building') / 'normalization.json').exists())

    def test_missing_primary_coordinates_are_accounted_and_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = self.header + '\n' + self.line + '\n' + self.line.replace('65565', '.') + '\n'
            proc, output = self.run_build(Path(tmp), gzip.compress(content.encode()))
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            counts = json.loads((output / 'normalization.json').read_text())
            self.assertEqual(2, counts['inputRecords'])
            self.assertEqual(1, counts['outputRecords'])
            self.assertEqual(1, counts['missingPrimaryCoordinates'])
            self.assertEqual(1, len((output / 'unmapped.tsv').read_text().splitlines()))


if __name__ == '__main__':
    unittest.main()
