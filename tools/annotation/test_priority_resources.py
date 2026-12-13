import argparse
import gzip
import hashlib
from pathlib import Path
import tempfile
import unittest
import json
import subprocess
import os
from unittest.mock import patch

from verify_priority_resources import audit, expected_md5, validate_format
from priority_resource_normalizer import normalize_clingen, normalize_clinvar, enhancer_bed, enhancer_lifted


class PriorityResourceTests(unittest.TestCase):
    def test_checksum_matches_exact_basename(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'md5.txt'
            p.write_text('abc ' + '0' * 32 + '\n' + '1' * 32 + '  ./dir/input.gz\n')
            self.assertEqual('1' * 32, expected_md5(p, 'input.gz'))
            self.assertIsNone(expected_md5(p, 'other.gz'))

    def test_format_audit_does_not_scan_a_large_gzip_to_eof(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'input.gz'
            p.write_bytes(gzip.compress(b'valid text')[:-5])
            # Full gzip validation is intentionally deferred to the streaming
            # conversion step; the audit must not run gzip -t on large files.
            validate_format(p)

    def test_single_bare_hash_is_only_accepted_for_exact_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'input.gz.md5'
            p.write_text('1' * 32 + '\n')
            self.assertEqual('1' * 32, expected_md5(p, 'input.gz'))
            self.assertIsNone(expected_md5(p, 'other.gz'))

    def test_audit_missing_partial_checksum_and_changed_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'clinvar.vcf.gz'
            src.write_bytes(gzip.compress(b'#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t1\ta\tN\t<DEL>\t.\tPASS\tEND=60\n'))
            md5 = Path(str(src) + '.md5')
            md5.write_text(hashlib.md5(src.read_bytes()).hexdigest() + '  ' + src.name + '\n')
            missing = root / 'missing.bed'
            Path(str(missing) + '.part').write_text('incomplete')
            def row(key, path):
                return '\t'.join([key, 'GRCh38', 'resource', 'test', 'url', str(path), 'PLANNED', 'test'])
            with patch('verify_priority_resources.subprocess.check_output', return_value=row('clinvar_20261004_vcf', src) + '\n' + row('missing', missing)):
                self.assertEqual(1, audit(root, 'test'))
                report = json.loads((root / 'releases/test/metadata/verification.json').read_text())
                self.assertEqual('CHECKSUM_VERIFIED', report['files'][0]['status'])
                self.assertIn('partial download', report['files'][1]['error'])
                md5.write_text('0' * 32 + '  ' + src.name + '\n')
                self.assertEqual(1, audit(root, 'test'))
                report = json.loads((root / 'releases/test/metadata/verification.json').read_text())
                self.assertIn('MD5_MISMATCH', report['files'][0]['error'])
            with patch('verify_priority_resources.subprocess.check_output', return_value=row('clinvar_20261004_vcf', src)):
                md5.write_text(hashlib.md5(src.read_bytes()).hexdigest() + '  ' + src.name + '\n')
                self.assertEqual(0, audit(root, 'test'))
            src.write_bytes(src.read_bytes() + b'changed')
            proc = subprocess.run(['python3', str(Path(__file__).with_name('verify_priority_resources.py')),
                                   '--root', str(root), '--release', 'test', '--check-input', str(src)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(0, proc.returncode)

    def test_audit_explicitly_skips_optional_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'optional.bw'
            source.write_bytes(b'not checked in this run')
            row = '\t'.join(['phylop100way', 'GRCh38', 'resource', 'test', 'url', str(source), 'PLANNED', 'optional'])
            with patch('verify_priority_resources.subprocess.check_output', return_value=row + '\n'):
                self.assertEqual(0, audit(root, 'test', skip_resources=['phylop100way']))
            report = json.loads((root / 'releases/test/metadata/verification.json').read_text())
            self.assertEqual('SKIPPED', report['files'][0]['status'])
            proc = subprocess.run(['python3', str(Path(__file__).with_name('verify_priority_resources.py')),
                                   '--root', str(root), '--release', 'test', '--check-input', str(source)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(0, proc.returncode)
            self.assertIn(b'Input is not verified', proc.stderr)

    def test_packaged_inventory_excludes_dbnsfp_without_opening_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            dbnsfp=root/'releases/test/GRCh38/snv/dbnsfp/dbNSFP5.4a_grch38.gz'
            dbnsfp.parent.mkdir(parents=True)
            dbnsfp.write_bytes(b'unreadable gzip is intentionally excluded')
            source=root/'ready.bed'
            source.write_text('chr1\t0\t10\tid\n')
            inventory=root/'inventory.tsv'
            inventory.write_text('\t'.join(['fixture','GRCh38','resource','test','url',str(source),'PLANNED','test'])+'\n')
            self.assertEqual(0,audit(root,'test',exclude_dbnsfp=True,plan_tsv=inventory))
            report=json.loads((root/'releases/test/metadata/verification.json').read_text())
            self.assertEqual(['fixture'],[f['resourceId'] for f in report['files']])

    def test_tool_failure_keeps_actual_file_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/'track.bw'
            source.write_bytes(b'fixture-contents')
            plan=root/'inventory.tsv'
            plan.write_text('\t'.join(['phylop100way','GRCh38','interval','test','url',str(source),'PLANNED','test'])+'\n')
            failure=subprocess.CalledProcessError(1,['bigWigInfo',str(source)],stderr=b'GLIBC_2.34 not found')
            with patch('verify_priority_resources.validate_format',side_effect=failure):
                self.assertEqual(1,audit(root,'test',plan_tsv=plan))
            row=json.loads((root/'releases/test/metadata/verification.json').read_text())['files'][0]
            self.assertEqual(source.stat().st_size,row['bytes'])
            self.assertEqual('TOOL_EXECUTION_FAILED',row['errorKind'])

    def test_changed_clingen_keeps_old_baseline_and_reports_both_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/'ClinGen_gene.tsv'
            source.write_text('#GRCh38\n#Gene Symbol\tGenomic Location\nGENE1\tchr1:1-10\n')
            plan=root/'inventory.tsv'
            plan.write_text('\t'.join(['clingen_gene','GRCh38','dosage','test','url',str(source),'PLANNED','test'])+'\n')
            self.assertEqual(0,audit(root,'test',plan_tsv=plan))
            old=hashlib.sha256(source.read_bytes()).hexdigest()
            source.write_text(source.read_text().replace('1-10','1-20'))
            self.assertEqual(1,audit(root,'test',plan_tsv=plan))
            metadata=root/'releases/test/metadata'
            row=json.loads((metadata/'verification.json').read_text())['files'][0]
            self.assertEqual(old,row['previousSha256'])
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),row['sha256'])
            self.assertEqual(old,json.loads((metadata/'verified-inputs.json').read_text())[str(source)]['sha256'])

    def test_dbnsfp_header_candidates_are_unambiguous(self):
        header = '#chr\tpos(1-based)\tref\talt\taaref\taaalt\n'
        script = Path(__file__).with_name('prepare_dbnsfp_resource.sh')
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'dbNSFP.gz'
            source.write_bytes(gzip.compress(header.encode() + b'1\t10\tA\tC\tK\tQ\n'))
            fakebin = Path(tmp) / 'bin'
            fakebin.mkdir()
            for tool in ('bgzip', 'tabix'):
                path = fakebin / tool
                if tool == 'bgzip':
                    path.write_text('#!/bin/sh\ncat\n')
                else:
                    path.write_text('#!/bin/sh\ntouch "$4.csi"\n')
                path.chmod(0o755)
            # The test only checks that the detector reaches the expected columns;
            # the fake indexer is intentionally not a production replacement.
            proc = subprocess.run(['bash', str(script), str(source), str(Path(tmp) / 'out')],
                                  env=dict(os.environ, PATH=str(fakebin) + ':' + os.environ.get('PATH', '')),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(0, proc.returncode)
            self.assertIn(b'columns chrom=chr pos=pos(1-based) ref=ref alt=alt', proc.stdout)

    def test_clingen_combined_location_header_preserves_scores(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / 'ClinGen.tsv', Path(tmp) / 'out.tsv'
            src.write_text('#ClinGen Gene Curation Results\n#Genomic Locations GRCh38\n'
                           '#Gene Symbol\tGene ID\tGenomic Location\tHaploinsufficiency Score\n'
                           'GENE1\t123\tchr1:10-20\t30\n')
            normalize_clingen(src, dst)
            value = dst.read_text()
            self.assertIn('chr1\t10\t20\t123', value)
            self.assertIn('Haploinsufficiency Score', value)
            self.assertIn('30', value)

    def test_clinvar_explicit_alleles_and_insertions(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / 'input.vcf.gz', Path(tmp) / 'out.tsv'
            text = '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
            text += '1\t10\tsnv\tA\tC\t.\tPASS\tEND=10;CLNVC=single_nucleotide_variant\n'
            text += '1\t30\tshort\tA\tAT\t.\tPASS\tCLNVC=Insertion\n'
            text += '1\t50\tlarge\t' + 'A' * 61 + '\tA\t.\tPASS\tCLNSIG=Pathogenic\n'
            text += '1\t200\tins\tN\t<INS>\t.\tPASS\tSVLEN=500;END=700\n'
            src.write_bytes(gzip.compress(text.encode()))
            normalize_clinvar(src, dst)
            value = dst.read_text()
            self.assertNotIn('snv:ALT', value)
            self.assertNotIn('short:ALT', value)
            self.assertIn('1\t50\t110\tlarge:ALT1', value)
            self.assertIn('1\t200\t200\tins:ALT1', value)

    def test_hgsvc_multiallelic_sequence_insertions_use_reference_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / 'input.vcf', Path(tmp) / 'out.tsv'
            src.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                           'chr1\t100\tcomplex\tA\t' + 'A' * 61 + ',<INV>\t.\tPASS\tSVTYPE=INS,INV;SVLEN=60,101;END=100,200\n')
            normalize_clinvar(src, dst, source_name='HGSVC3')
            lines = dst.read_text().splitlines()
            self.assertTrue(lines[0].startswith('chr1\t100\t100\tcomplex:ALT1'))
            self.assertTrue(lines[1].startswith('chr1\t100\t200\tcomplex:ALT2'))
            self.assertEqual('HGSVC3', json.loads(lines[0].split('\t')[4])['source'])

    def test_enhancer_projection_preserves_original_attributes(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, bed, lifted, dst = [Path(tmp) / n for n in ['source.txt', 'source.bed', 'lifted.bed', 'out.tsv']]
            src.write_text('"chrom"\t"start"\t"end"\t"eid"\t"tissue"\n"chr1"\t"10"\t"20"\t"E1"\t"liver"\n')
            enhancer_bed(src, bed, 'inclusive1')
            self.assertIn('chr1\t9\t20', bed.read_text())
            lifted.write_text('chr1\t109\t120\tenhancer_row_1\n')
            enhancer_lifted(bed, lifted, dst)
            self.assertTrue(dst.read_text().startswith('chr1\t110\t120\tE1:enhancer_row_1'))
            attrs = json.loads(dst.read_text().split('\t')[4])
            self.assertEqual('hg19', attrs['sourceAssembly'])
            self.assertEqual('liver', attrs['tissue'])


if __name__ == '__main__':
    unittest.main()
