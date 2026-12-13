import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from resource_inventory import scan
from resource_guidance import fingerprint
import repair_legacy_ecc_ranges as repair
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
JAR = Path(os.environ.get('ECC_AUDIT_JAR', str(Path(__file__).resolve().parents[2] / 'backend/libs/ecc-alpha-5.1.jar')))


@unittest.skipUnless(JAR.is_file(), 'Set ECC_AUDIT_JAR to run real ECC integration tests')
class EccAuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.classes = Path(cls.tmp.name) / 'classes'; cls.classes.mkdir()
        subprocess.run(['javac', '-cp', str(JAR), '-d', str(cls.classes), str(HERE / 'AuditResourceEcc.java'), str(HERE / 'RepairResourceEcc.java'), str(HERE / 'SampleResourceEcc.java'), str(HERE / 'EccAuditFixture.java')], check=True)
        cls.cp = str(cls.classes) + os.pathsep + str(JAR)

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def test_order_ranges_projection_and_lookup_using_real_ecc_reader(self):
        for mode, issue in [('ok', None), ('same-rank', None), ('end', 'POSITION_ORDER'), ('start', 'POSITION_ORDER'),
                            ('reappear', 'CONTIG_REAPPEARED'), ('rank', 'CONTIG_RANK_ORDER'),
                            ('wrong-range', 'RANGE_OPTION_MISMATCH'), ('missing-range', 'MISSING_RANGE_OPTION'),
                            ('count', 'RECORD_COUNT_OPTION'), ('lookup', None)]:
            with self.subTest(mode=mode):
                ecc = Path(self.tmp.name) / (mode + '.ecc')
                report = ecc.with_suffix('.json')
                subprocess.run(['java', '-cp', self.cp, 'EccAuditFixture', str(ecc), mode], check=True)
                checked = subprocess.run(['java', '-Xmx128m', '-cp', self.cp, 'AuditResourceEcc', str(ecc), str(report)])
                value = json.loads(report.read_text())
                self.assertEqual(value['recordsRead'], 4)
                self.assertTrue(value['scanComplete'])
                self.assertFalse(any('attributes' in f for f in value['projectedFields']))
                self.assertEqual(checked.returncode, 1 if issue else 0)
                self.assertEqual(value['status'], 'FAILED' if issue else 'PASSED')
                if issue: self.assertIn(issue, value['issues'])
                if mode == 'lookup': self.assertEqual(value['rangeCheck'], 'NOT_APPLICABLE')

    def test_options_repair_preserves_every_field_and_original(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            runtime = root / 'runtime'; runtime.mkdir(); (runtime / 'ecc-alpha-5.1.jar').symlink_to(JAR)
            source = root / 'ecc-rebuild/known_sv/gnomAD-SV_v4.1_GRCh38.ecc'; source.parent.mkdir(parents=True)
            subprocess.run(['java', '-cp', self.cp, 'EccAuditFixture', str(source), 'missing-range'], check=True)
            before = source.read_bytes()
            audit_path = root / 'management/ecc-audits/test/0000.json'; audit_path.parent.mkdir(parents=True)
            subprocess.run(['java', '-cp', self.cp, 'AuditResourceEcc', str(source), str(audit_path)])
            audit = json.loads(audit_path.read_text()); audit.update(path=str(source), fingerprint=fingerprint(source), checkedAt='2026-10-19')
            # Shared files can have a different st_dev on another cluster node.
            audit['fingerprint'][0] += 1
            audit_path.write_text(json.dumps(audit))
            with patch.object(repair, 'CANDIDATES', [['gnomad_sv', str(source.relative_to(root)), 4]]), patch('sys.argv', ['repair', '--root', str(root), '--java', 'java', '--heap', '128m', '--run']):
                repair.main()
            output = next(root.glob('repairs/*/gnomAD-SV_v4.1_GRCh38/*.ecc'))
            self.assertEqual(source.read_bytes(), before)
            subprocess.run(['java', '-cp', self.cp, 'EccAuditFixture', str(source), 'compare', str(output)], check=True)
            manifest = json.loads((output.parent / 'manifest.json').read_text())
            self.assertEqual(manifest['stats']['records'], 4)
            self.assertFalse(manifest['publicDeploymentEnabled'])
            self.assertEqual(json.loads((output.parent / 'audit.json').read_text())['status'], 'PASSED')
            source.write_bytes(before + b'changed')
            with self.assertRaisesRegex(ValueError, 'No audit'):
                repair.accepted_audit(root, source)

    def test_header_collection_reads_metadata_without_record_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            source = root / 'GRCh38/gnomad_sv.ecc'; source.parent.mkdir()
            subprocess.run(['java', '-cp', self.cp, 'EccAuditFixture', str(source), 'ok'], check=True)
            output = root / 'management/report'
            subprocess.run(['python3', str(HERE / 'resource_inventory.py'), '--root', str(root), '--output', str(output),
                '--read-ecc-headers', '--jar', str(JAR), '--java', 'java'], check=True)
            data = json.loads((output / 'snapshot.json').read_text())
            row = next(r for r in data['resources'] if r['key']=='gnomad_sv@GRCh38')
            self.assertEqual(row['observedRelease'], 'fixture-v1')
            self.assertEqual(row['publishedAtDisplay'], '2026-10-01')
            file = next(f for f in row['files'] if f['kind']=='ecc')
            self.assertEqual(file['metadata']['records'], 4)
            self.assertEqual(file['eccHeaderStatus'], 'READABLE_NOT_FULL_VALIDATION')
            self.assertNotIn('streamAudit', file)
            cached = scan([root], HERE / 'resource-plan.tsv', output)
            row = next(r for r in cached['resources'] if r['key']=='gnomad_sv@GRCh38')
            self.assertEqual(row['observedRelease'], 'fixture-v1')
            self.assertEqual(row['publishedAtDisplay'], '2026-10-01')
            source.write_bytes(source.read_bytes()+b'changed')
            changed = scan([root], HERE / 'resource-plan.tsv', output)
            row = next(r for r in changed['resources'] if r['key']=='gnomad_sv@GRCh38')
            self.assertIsNone(row['observedRelease'])

    def test_sorter_repairs_real_records_aliases_options_and_empty_is_blocked(self):
        from recheck_failed_ecc import repair_mode
        for mode in ('start','end','reappear','missing-range','wrong-range','aliases'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                source=Path(temp)/'source.ecc';target=Path(temp)/'output.ecc';audit=Path(temp)/'audit.json'
                subprocess.run(['java','-cp',self.cp,'EccAuditFixture',str(source),mode],check=True)
                before=source.read_bytes()
                subprocess.run(['java','-cp',self.cp,'AuditResourceEcc',str(source),str(audit)])
                decision=repair_mode(json.loads(audit.read_text()))
                if mode=='aliases':self.assertEqual(decision,'PASSED');continue
                subprocess.run(['java','-Xmx256m','-cp',self.cp,'RepairResourceEcc',str(source),str(target),decision,'1'],check=True)
                subprocess.run(['java','-cp',self.cp,'AuditResourceEcc',str(target),str(audit)],check=True)
                result=json.loads(audit.read_text());self.assertEqual(result['recordsRead'],4)
                self.assertEqual(result['status'],'PASSED');self.assertEqual(before,source.read_bytes())
                subprocess.run(['java','-cp',self.cp,'EccAuditFixture',str(source),'multiset',str(target)],check=True)
        self.assertEqual(repair_mode(dict(status='FAILED',scanComplete=True,recordsRead=0,issues={'EMPTY_INTERVAL_RESOURCE':1})),'NEEDS_REBUILD')
        self.assertEqual(repair_mode(dict(status='FAILED',scanComplete=False,issues={'READ_OR_SCHEMA_ERROR':1})),'NEEDS_REBUILD')

    def test_bounded_sampler_reads_attributes_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'source.ecc';target=Path(temp)/'samples.jsonl'
            subprocess.run(['java','-cp',self.cp,'EccAuditFixture',str(source),'ok'],check=True)
            before=source.read_bytes()
            subprocess.run(['java','-Xmx128m','-cp',self.cp,'SampleResourceEcc',str(source),str(target)],check=True)
            rows=[json.loads(line) for line in target.read_text().splitlines()]
            self.assertEqual([r['recordIndex'] for r in rows],[0,1,2,3])
            self.assertTrue(any('attributes' in key for key in rows[0]['fields']))
            self.assertEqual(before,source.read_bytes())
            output=target.read_bytes()
            repeated=subprocess.run(['java','-cp',self.cp,'SampleResourceEcc',str(source),str(target)],capture_output=True)
            self.assertNotEqual(repeated.returncode,0);self.assertEqual(output,target.read_bytes())

    def test_refreshed_audit_does_not_allow_bad_order_or_wrong_count(self):
        for mode, expected, message in [('start', 4, 'options-only'), ('missing-range', 5, 'record count')]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                runtime = root / 'runtime'; runtime.mkdir(); (runtime / 'ecc-alpha-5.1.jar').symlink_to(JAR)
                source = root / 'GRCh38/gnomad_sv.ecc'; source.parent.mkdir()
                subprocess.run(['java', '-cp', self.cp, 'EccAuditFixture', str(source), mode], check=True)
                before = source.read_bytes()
                args = type('Args', (), dict(java='java', javac='javac'))()
                with self.assertRaisesRegex(ValueError, message):
                    repair.validated_sources(root, [('gnomad_sv', str(source.relative_to(root)), expected)], args)
                self.assertEqual(before, source.read_bytes())
                self.assertFalse((root / 'repairs').exists())


class InventoryAuditEvidenceTest(unittest.TestCase):
    def test_exclusion_audit_fingerprint_invalidation_and_guidance(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / 'server'; root.mkdir()
            data = root / 'GRCh38/gnomad_sv.ecc'; data.parent.mkdir(); data.write_bytes(b'fixture')
            excluded = root / 'GRCh38/dbnsfp/dbnsfp.ecc'; excluded.parent.mkdir(); excluded.write_bytes(b'do not read')
            audits = root / 'management/ecc-audits/test'; audits.mkdir(parents=True)
            (audits / '0000.json').write_text(json.dumps(dict(schema='sdfa-ecc-stream-audit/v1', status='PASSED', path=str(data),
                fingerprint=fingerprint(data), checkedAt='2026-10-19', scanComplete=True)))
            output = Path(folder) / 'report'
            snapshot = scan([root], HERE / 'resource-plan.tsv', output)
            row = next(r for r in snapshot['resources'] if r['key'] == 'gnomad_sv@GRCh38')
            self.assertEqual(row['streamAuditStatus'], 'PASSED')
            self.assertTrue(any(r['resourceId'] == 'dbnsfp' for r in snapshot['resources']))
            self.assertEqual(snapshot['fileCount'], 2)
            self.assertIn('v3 ID', row['guidance']['caveat'])
            self.assertTrue((output / 'resource-actions.tsv').is_file())
            self.assertIn('审计与下一步', (output / 'index.html').read_text())
            data.write_bytes(b'changed')
            snapshot = scan([root], HERE / 'resource-plan.tsv', output)
            row = next(r for r in snapshot['resources'] if r['key'] == 'gnomad_sv@GRCh38')
            self.assertEqual(row['streamAuditStatus'], 'PENDING')
            pgg = next(r for r in snapshot['resources'] if r['key'] == 'pgg_sv@GRCh37')
            self.assertIn('Table Browser', pgg['guidance']['nextAction'])
            self.assertIn('mane@Independent', {r['key'] for r in snapshot['resources']})


if __name__ == '__main__': unittest.main()
