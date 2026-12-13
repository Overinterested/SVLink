import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from resource_inventory import scan, assembly, catalog_rows, safe_source_url
from record_operation import main as operation_main
from resource_guidance import enrich
from render_resource_snapshot import render


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / 'server'
        self.root.mkdir()
        self.output = Path(self.tmp.name) / 'report'
        self.catalog = Path(__file__).parent / 'resource-plan.tsv'

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    def row(self, snapshot, key):
        return next(r for r in snapshot['resources'] if r['key'] == key)

    def test_assemblies_and_catalog_are_distinct_without_false_coverage(self):
        self.assertEqual(assembly('GRCh38/snv/dbnsfp/dbNSFP_grch37.gz'), 'GRCh37')
        rows = catalog_rows(self.catalog)
        self.assertEqual(len({r['key'] for r in rows}), len(rows))
        self.assertIn('pgg_sv@GRCh37', {r['key'] for r in rows})
        self.assertIn('gencc@Independent', {r['key'] for r in rows})
        snapshot = scan([self.root], self.catalog, self.output)
        self.assertEqual(self.row(snapshot, 'gnomad_sv@GRCh38')['status'], 'NOT_OBSERVED')
        self.assertEqual(self.row(snapshot, 'gnomad_sv@GRCh37')['status'], 'NOT_OBSERVED')

    def test_reused_ecc_count_dates_storage_and_repair_labels(self):
        old = self.write('GRCh38/gnomad_sv.ecc', 'old-ecc')
        new = self.write('GRCh38/repairs/gnomad_sv.ecc', 'new-ecc')
        raw = self.write('GRCh38/gnomad_sv.vcf.gz', 'vcf')
        self.write('GRCh38/gnomad_sv.raw.ecc', 'temporary')
        self.write('GRCh38/repairs/manifest.json', json.dumps(dict(resourceId='gnomad_sv', assembly='GRCh38', release='legacy-source-identity-unverified')))
        snapshot = scan([self.root], self.catalog, self.output)
        row = self.row(snapshot, 'gnomad_sv@GRCh38')
        for file in row['files']:
            if file['kind'] == 'ecc':
                file['streamAudit'] = dict(expectedRecords=12, recordsRead=12, status='PASSED' if file['path']==str(new) else 'FAILED', reportPath='audit.json')
        row['sourceMetadata'] = dict(downloadedAt='2026-10-19', lastModified='2026-10-18')
        # One physical path bound into a second row must count only once globally.
        other = self.row(snapshot, 'gnomad_sv@GRCh37')
        other['files'].append(row['files'][0])
        enrich(snapshot, Path(__file__).parent / 'collection-manifest.json')
        self.assertIsNone(row['observedRelease'])
        self.assertIsNone(row['publishedAtDisplay'])
        self.assertEqual(row['passedEccCount'], 1)
        self.assertIn('选择来源明确', row['guidance']['nextAction'])
        self.assertTrue(all(f['metadata']['records']==12 for f in row['files'] if f['kind']=='ecc'))
        self.assertEqual(snapshot['storageTotals']['eccBytes'], old.stat().st_size + new.stat().st_size)
        self.assertEqual(snapshot['storageTotals']['rawBytes'], raw.stat().st_size)
        self.assertIn('下载时间', ' '.join(row['metadataGaps']))
        self.assertEqual(next(f for f in row['files'] if f['name'].endswith('.raw.ecc'))['kind'], 'intermediate')

    def test_offline_render_preserves_server_time_and_fills_known_evidence(self):
        self.write('GRCh38/gnomad_sv.ecc', 'fixture')
        snapshot = scan([self.root], self.catalog, self.output)
        original_time = snapshot['generatedAt']
        old = self.output / 'index.html'
        destination = Path(self.tmp.name) / 'new-report'
        updated = render(old, destination)
        self.assertEqual(updated['generatedAt'], original_time)
        self.assertEqual(updated['host'], snapshot['host'])
        self.assertIn('原始文件总量', (destination/'index.html').read_text())
        self.assertIn('ECC 文件总量', (destination/'index.html').read_text())

    def test_partial_files_old_success_and_current_mismatch_stay_distinct(self):
        raw = self.write('releases/GRCh38/raw/clinvar/clinvar.vcf.gz.part', 'partial')
        ecc = self.write('releases/GRCh38/ecc/ClinVar_SV/ClinVar_SV.ecc', 'ecc fixture')
        self.write('releases/GRCh38/ecc/ClinVar_SV/manifest.json', json.dumps(dict(resource='clinvar', assembly='GRCh38', release='1', records=4, files={ecc.name:dict(bytes=ecc.stat().st_size,sha256='0'*64)})))
        self.write('build-status.tsv', 'resource\tassembly\tstatus\toutput\tlog\nClinVar_SV\tGRCh38\tSUCCEEDED\t'+str(ecc.parent)+'\tlog\n')
        snapshot = scan([self.root], self.catalog, self.output)
        row = self.row(snapshot, 'clinvar_sv@GRCh38')
        self.assertEqual(row['status'], 'BUILD_REPORTED_SUCCESS')
        self.assertEqual(next(f for f in row['files'] if f['path'] == str(raw))['completion'], 'PARTIAL')
        self.assertEqual(next(f for f in row['files'] if f['path'] == str(ecc))['metadata']['records'], 4)
        snapshot = scan([self.root], self.catalog, self.output, 'missing')
        self.assertEqual(self.row(snapshot, 'clinvar_sv@GRCh38')['status'], 'CHECKSUM_MISMATCH')

    def test_hash_cache_is_invalidated_when_file_changes(self):
        raw = self.write('GRCh37/gnomad_sv.vcf.gz', 'abc')
        first = scan([self.root], self.catalog, self.output, 'missing')
        self.assertEqual(self.row(first, 'gnomad_sv@GRCh37')['files'][0]['hashes']['md5'], '900150983cd24fb0d6963f7d28e17f72')
        raw.write_text('abd')
        second = scan([self.root], self.catalog, self.output, 'none')
        self.assertEqual(self.row(second, 'gnomad_sv@GRCh37')['files'][0]['hashes']['status'], 'NOT_COMPUTED')

    def test_published_html_escapes_script_end_and_has_no_external_dependencies(self):
        self.write('GRCh38/clinvar/manifest.json', json.dumps(dict(resource='clinvar',assembly='GRCh38',release='</script><script>alert(1)</script>')))
        self.write('GRCh38/clinvar/ClinVar_SV.ecc', 'test')
        scan([self.root], self.catalog, self.output)
        text = (self.output / 'index.html').read_text()
        self.assertNotIn('</script><script>alert(1)</script>', text)
        self.assertIn('\\u003c/script>', text)
        self.assertNotIn('src="https://', text)
        self.assertTrue((self.output / 'snapshot.json').is_file())

    def test_checksum_source_and_manual_binding_are_traceable(self):
        raw = self.write('GRCh38/dgv/GRCh38_hg38_variants_2025-12-01.txt', 'abc')
        self.write('GRCh38/dgv/data.md5', '900150983cd24fb0d6963f7d28e17f72  '+raw.name+'\n')
        unknown = self.write('GRCh37/custom.ecc', 'custom')
        snapshot = scan([self.root], self.catalog, self.output, 'missing', [dict(path=str(unknown),resourceId='pgg_sv',assembly='GRCh37')])
        self.assertEqual(self.row(snapshot, 'dgv@GRCh38')['files'][0]['completion'], 'CHECKSUM_MATCH')
        self.assertEqual(self.row(snapshot, 'pgg_sv@GRCh37')['status'], 'ECC_PRESENT')
        self.assertTrue(self.row(snapshot, 'dgv@GRCh38')['files'][0]['evidence'])

    def test_operation_captures_command_failure_inputs_outputs_and_metrics(self):
        import sys
        output = self.root / 'GRCh37/pgg_sv.ecc'
        output.parent.mkdir()
        record_dir = self.root / 'operations'
        argv = ['record_operation.py','--record-dir',str(record_dir),'--resource-id','pgg_sv','--assembly','GRCh37','--output',str(output),'--hash','--',sys.executable,'-c','import pathlib; pathlib.Path('+repr(str(output))+').write_text("ecc")']
        with patch('sys.argv', argv), self.assertRaises(SystemExit) as caught:
            operation_main()
        self.assertEqual(caught.exception.code, 0)
        entry = json.loads(next(record_dir.glob('*.json')).read_text())
        self.assertEqual(entry['status'], 'SUCCEEDED')
        self.assertGreater(entry['peakRssBytes'], 0)
        self.assertTrue(entry['outputs'][0]['hashes']['md5'])
        snapshot = scan([self.root], self.catalog, self.output)
        self.assertEqual(len(self.row(snapshot,'pgg_sv@GRCh37')['builds']),1)
        self.assertEqual(self.row(snapshot,'pgg_sv@GRCh37')['status'],'BUILD_REPORTED_SUCCESS')

    def test_url_sanitization_removes_credentials_and_signed_parameters(self):
        self.assertEqual(safe_source_url('https://user:password@example.org/file?token=secret&download=1'), 'https://example.org/file?download=1')

    def test_empty_unmapped_output_is_not_an_incomplete_download(self):
        self.write('GRCh38/EnhancerDB2/EnhancerDB2.ecc', 'ecc')
        self.write('GRCh38/EnhancerDB2/unmapped.bed', '')
        snapshot=scan([self.root],self.catalog,self.output)
        row=self.row(snapshot,'enhancerdb2@GRCh38')
        self.assertEqual(row['status'],'ECC_PRESENT')
        self.assertEqual(next(f for f in row['files'] if f['name']=='unmapped.bed')['kind'],'auxiliary')

    def test_installed_catalog_is_observed_and_dbnsfp_is_visible_by_assembly(self):
        ecc=self.write('ecc/legacy/custom/GENCODE_v50_GRCh38.ecc','ecc')
        self.write('resources-combined.json',json.dumps([dict(id='gene',label='GENCODE',assembly='GRCh38',release='v50',path='legacy/custom/'+ecc.name)]))
        self.write('GRCh38/snv/dbnsfp/dbNSFP5.4a_grch37.gz','gzip fixture')
        snapshot=scan([self.root],self.catalog,self.output)
        self.assertEqual(self.row(snapshot,'gencode@GRCh38')['observedRelease'],'v50')
        row = self.row(snapshot, 'dbnsfp@GRCh37')
        self.assertTrue(any(f['name']=='dbNSFP5.4a_grch37.gz' for f in row['files']))
        self.assertEqual([], snapshot['excludedResources'])
        self.assertNotIn('dbNSFP 已排除', snapshot['storageTotals']['scope'])
        self.assertTrue(self.root.joinpath('GRCh38/snv/dbnsfp/dbNSFP5.4a_grch37.gz').exists())

    def test_operation_failure_is_recorded_and_does_not_become_success(self):
        import sys
        record_dir=self.root/'operations'
        argv=['record_operation.py','--record-dir',str(record_dir),'--resource-id','pgg_sv','--assembly','GRCh37','--',sys.executable,'-c','raise SystemExit(7)']
        with patch('sys.argv',argv),self.assertRaises(SystemExit) as caught:operation_main()
        self.assertEqual(caught.exception.code,7)
        entry=json.loads(next(record_dir.glob('*.json')).read_text())
        self.assertEqual(entry['status'],'FAILED')
        self.assertEqual(entry['exitCode'],7)
        self.assertIn('elapsedSeconds',entry)

    def test_metadata_header_reader_failure_is_not_ready(self):
        import subprocess
        self.write('GRCh38/ClinVar_SV.ecc','not an ecc')
        with patch('resource_inventory.subprocess.run',return_value=subprocess.CompletedProcess([],1,b'',b'Invalid ECC')):
            snapshot=scan([self.root],self.catalog,self.output,ecc_classpath='fixture')
        self.assertEqual(self.row(snapshot,'clinvar_sv@GRCh38')['status'],'ECC_HEADER_FAILED')

    def test_gene_relation_files_do_not_acquire_assembly_from_folder(self):
        file=self.write('GRCh38/raw/gencc/gencc.tsv','gene\tdisease\n')
        self.write('GRCh38/raw/gencc/manifest.json',json.dumps(dict(resourceId='gencc',assembly='GRCh38',files={file.name:{}})))
        snapshot=scan([self.root],self.catalog,self.output)
        self.assertEqual(self.row(snapshot,'gencc@Independent')['status'],'RAW_PRESENT')
        self.assertNotIn('gencc@GRCh38',{r['key'] for r in snapshot['resources']})


if __name__ == '__main__':
    unittest.main()
