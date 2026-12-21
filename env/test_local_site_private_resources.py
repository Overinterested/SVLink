"""Real private ECC fixture acceptance; no network, servers or real resources."""
import json
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from env import local_site_private_resources as private

SCRIPT = ROOT / 'env/local_site_private_resources.py'


class PrivateAttributesTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='svlink-private-fields-')
        self.addCleanup(self.temporary.cleanup)
        self.source = Path(self.temporary.name) / 'source.tsv'
        self.schema = dict(id='attributes', model='interval', format='tsv', assembly='GRCh38',
                           contigs={'chr1': 248956422}, coordinateSystem='1-based-inclusive',
                           columns=dict(chrom='chrom', start='start', end='end', id='ID'),
                           fields={'value': 'decimal'}, license={'redistribution': 'allowed'})

    def convert(self, value):
        self.source.write_text('chrom\tstart\tend\tID\tvalue\nchr1\t100\t200\tR\t' + value + '\n')
        return list(private.records(self.source, self.schema))[0]

    def test_decimal_rejects_underflow_overflow_and_precision_loss(self):
        for value in ('1E-400', '-1E-400', '1E400', 'NaN', 'Infinity', '0.123456789012345678901'):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, 'source line 2.*value.*string'):
                    self.convert(value)

    def test_missing_attributes_use_dot_with_original_tokens_retained(self):
        for kind in ('string', 'integer', 'decimal', 'boolean'):
            self.schema['fields']['value'] = kind
            for value in ('', '.', 'NA', 'null'):
                with self.subTest(kind=kind, value=value):
                    detail = self.convert(value)
                    self.assertEqual('.', detail['parsedAttributes']['value'])
                    self.assertEqual('.', detail['fields'][-1]['value'])
                    self.assertTrue(detail['rawAttributes'].endswith('\t' + value))

    def test_exact_text_zero_and_ordinary_decimals_remain_valid(self):
        for value in ('0', '-0.25', '0.2', '1E-300'):
            self.assertEqual(float(value), self.convert(value)['parsedAttributes']['value'])
        self.schema['fields']['value'] = 'string'
        self.assertEqual('1E-400', self.convert('1E-400')['parsedAttributes']['value'])


class PrivateResourcesTest(unittest.TestCase):
    def test_commands_write_caches_inside_generation(self):
        with tempfile.TemporaryDirectory(prefix='svlink-private-cache-') as tmp:
            builder = private.Builder.__new__(private.Builder)
            builder.output = Path(tmp)
            (builder.output / 'logs').mkdir()
            builder.commands = []
            builder.env = dict(private.os.environ)
            builder.run([sys.executable, '-c',
                         'from pathlib import Path; Path(".cache").mkdir(); '
                         'Path(".cache/probe").write_text("private")'])
            self.assertEqual('private', (builder.output / '.cache/probe').read_text())
            self.assertEqual(0, builder.commands[0]['exitCode'])

    def test_demo_builds_verified_resources_and_rejects_overwrite(self):
        self.assertTrue(SCRIPT.is_file(), 'Private resource builder must exist')
        with tempfile.TemporaryDirectory(prefix='svlink-private-') as tmp:
            output = Path(tmp) / 'private demo'
            command = [sys.executable, str(SCRIPT), 'demo', '--output', str(output)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            deployment = json.loads((output / 'deployment.json').read_text())
            self.assertEqual(str((output / 'gene-locus-store').resolve()), deployment['geneLocusRoot'])
            checks = json.loads(Path(deployment['verification']).read_text())
            self.assertEqual('PASSED', checks['status'])
            self.assertEqual(7, len(checks['resources']))
            self.assertTrue(checks['vcfBedEquivalent'])
            self.assertEqual('PASSED', checks['knownSvFilters'])
            self.assertEqual('PASSED', checks['pointBoundary'])
            self.assertEqual('PASSED', checks['geneLocus'])
            self.assertEqual('PASSED', checks['lookupStorageOnly'])
            self.assertAlmostEqual(30.2 / 61, checks['nativeConservation']['mean'])
            self.assertEqual('GRCh38', checks['nativeConservation']['assembly'])
            for assembly in ('GRCh37', 'T2T-CHM13v2.0'):
                other = Path(tmp) / assembly
                result = subprocess.run([*command[:-1], str(other), '--runtime', deployment['runtime'],
                                         '--assembly', assembly, '--locus-store', str(Path(tmp) / 'shared-demo-locus')],
                                        capture_output=True, text=True)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertEqual(assembly, json.loads((other / 'expected.json').read_text())['assembly'])
                other_checks = json.loads((other / 'verification.json').read_text())
                self.assertEqual('PASSED', other_checks['status'])
                self.assertEqual(assembly, other_checks['nativeConservation']['assembly'])
                self.assertEqual(str((Path(tmp) / 'shared-demo-locus').resolve()),
                                 json.loads((other / 'deployment.json').read_text())['geneLocusRoot'])
            for folder in (output, Path(tmp) / 'GRCh37', Path(tmp) / 'T2T-CHM13v2.0'):
                assembly = json.loads((folder / 'expected.json').read_text())['assembly']
                commands = [item['command'] for item in json.loads((folder / 'commands.json').read_text())]
                for tool in ('ConservationEccQuery', 'ConservationEccBatch'):
                    actual = next(command for command in commands if tool in command)
                    self.assertEqual(assembly, actual[-1])
                    mismatch = [*actual[:-1], 'GRCh37' if assembly != 'GRCh37' else 'GRCh38']
                    result = subprocess.run(mismatch, capture_output=True, text=True)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn('assembly', result.stderr)
                if assembly == 'GRCh38':
                    query = next(command for command in commands if 'ConservationEccQuery' in command)
                    legacy = subprocess.run(query[:-1], capture_output=True, text=True)
                    self.assertEqual(0, legacy.returncode, legacy.stderr)
                    self.assertEqual('GRCh38', json.loads(legacy.stdout.strip().splitlines()[-1])['assembly'])
            # New catalog B must leave old task A's references readable in the same store.
            store = Path(deployment['geneLocusRoot'])
            reference_a = json.loads((output / 'resources/private_gene/locus-reference.json').read_text())
            folder_a = store / reference_a['sourceSha256'] / reference_a['indexSha256']
            saved_a = {name: private.digest(folder_a / name) for name in ('manifest.json', 'loci.sqlite')}
            source_b = Path(tmp) / 'gene-b.gtf'
            source_b.write_text((output / 'sources/gene.gtf').read_text().replace('PRIVATE_G1', 'PRIVATE_G2')
                                .replace('PRIVATE_T1', 'PRIVATE_T2'))
            schema_b = json.loads((output / 'sources/gene.schema.json').read_text())
            schema_b.update(id='private_gene_b', label='Synthetic gene B', coordinate='local:private_gene_b:v2')
            schema_b_path = Path(tmp) / 'gene-b.schema.json'
            schema_b_path.write_text(json.dumps(schema_b))
            output_b = Path(tmp) / 'generation B'
            built_b = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', str(source_b),
                                      '--schema', str(schema_b_path), '--category', 'gene', '--output', str(output_b),
                                      '--runtime', deployment['runtime'], '--locus-store', str(store)],
                                     capture_output=True, text=True)
            self.assertEqual(0, built_b.returncode, built_b.stdout + built_b.stderr)
            deployment_b = json.loads((output_b / 'deployment.json').read_text())
            self.assertEqual(deployment['geneLocusRoot'], deployment_b['geneLocusRoot'])
            catalog_b = json.loads(Path(deployment_b['catalog']).read_text())
            self.assertEqual(['private_gene_b'], [row['id'] for row in catalog_b])
            reference_b = json.loads((output_b / 'resources/private_gene_b/locus-reference.json').read_text())
            self.assertNotEqual(reference_a['sourceSha256'], reference_b['sourceSha256'])
            from tools.result_export.gene_locus_store import LocusReader, materialize
            for reference, gene in ((reference_a, 'PRIVATE_G1'), (reference_b, 'PRIVATE_G2')):
                with LocusReader(deployment_b['geneLocusRoot'], reference) as reader:
                    model = reader.get(gene, 'chr1')
                self.assertEqual(gene, model['geneId'])
                self.assertTrue(any(segment['start'] == 250 and segment['end'] == 300
                                    for rna in model['transcripts'] for segment in rna['segments']))
                portable = materialize(deployment_b['geneLocusRoot'], {reference['source']: reference},
                                       [dict(id=gene, chrom='chr1')])
                self.assertEqual(gene, portable[reference['source']][gene]['geneId'])
            # Reinstall reuses B's immutable index without a Java scan or overwrite.
            locus_b, reused_b = private.install(output_b / 'resources/private_gene_b/resource.ecc',
                                                catalog_b[0], store, [])
            self.assertEqual(reference_b, reused_b)
            self.assertEqual(str(locus_b), catalog_b[0]['locusIndex'])
            self.assertEqual(saved_a, {name: private.digest(folder_a / name) for name in saved_a})
            # Exercise the actual custom input interface, separate from demo creation.
            custom = Path(tmp) / 'custom interval'
            source = output / 'sources/interval.bed'
            schema = output / 'sources/interval.schema.json'
            build = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', str(source),
                                    '--schema', str(schema), '--category', 'interval', '--output', str(custom),
                                    '--runtime', deployment['runtime']], capture_output=True, text=True)
            self.assertEqual(0, build.returncode, build.stdout + build.stderr)
            custom_deploy = json.loads((custom / 'deployment.json').read_text())
            custom_catalog = json.loads(Path(custom_deploy['catalog']).read_text())
            self.assertEqual('private_interval', custom_catalog[0]['id'])
            self.assertTrue((Path(custom_deploy['resourceRoot']) / custom_catalog[0]['path']).is_file())
            # Exercise missing values and exact text through real ECC and Java readers.
            attrs_source = Path(tmp) / 'attributes.tsv'
            attrs_source.write_text('contig\tstart\tend\tID\tmeasurement\tmissing\tdecimal\n' + ''.join(
                f'chr1\t100\t200\tR{i}\t1E-400\t{value}\t0.2\n'
                for i, value in enumerate(('', '.', 'NA', 'null'))))
            attrs_schema = json.loads((output / 'sources/regulatory.schema.json').read_text())
            attrs_schema.update(id='attribute_test', coordinate='local:attribute_test:v1',
                                fields={'decimal': 'decimal'})
            attrs_builder = private.Builder(Path(tmp) / 'attributes', deployment['runtime'])
            attrs_entry = attrs_builder.build(attrs_source, attrs_schema, 'regulatory')
            attrs_output = Path(tmp) / 'attribute-annotation'
            attrs_builder.java(private.MAIN + 'AnnotateEccProgram', '--input', output / 'sources/input.vcf',
                               '--output', attrs_output, '--resource-root', attrs_builder.output / 'resources',
                               '--catalog', attrs_builder.output / 'catalog.json', '--resources', attrs_entry['id'],
                               '--assembly', 'GRCh38', '--threads', '1')
            details, hits = private.read_hits(attrs_output, attrs_entry)
            self.assertEqual(4, len(details))
            for row in details.values():
                self.assertEqual('.', row['parsedAttributes']['missing'])
                self.assertEqual('1E-400', row['parsedAttributes']['measurement'])
                self.assertEqual(0.2, row['parsedAttributes']['decimal'])
            self.assertEqual([4, 4, 0], [sum(hit['variant_key'] == f'v{i:09d}' for hit in hits)
                                        for i in (1, 2, 3)])
            bad_decimal = Path(tmp) / 'bad-decimal.tsv'
            bad_decimal.write_text('contig\tstart\tend\tID\tdecimal\nchr1\t100\t200\tBAD\t1E-400\n')
            attrs_schema_path = Path(tmp) / 'attributes.schema.json'
            attrs_schema_path.write_text(json.dumps(attrs_schema))
            bad_decimal_output = Path(tmp) / 'bad-decimal-output'
            rejected = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', str(bad_decimal),
                                       '--schema', str(attrs_schema_path), '--category', 'regulatory',
                                       '--output', str(bad_decimal_output), '--runtime', deployment['runtime']],
                                      capture_output=True, text=True)
            self.assertNotEqual(0, rejected.returncode)
            self.assertRegex(rejected.stderr, 'source line 2.*decimal.*1E-400.*string')
            self.assertFalse((bad_decimal_output / 'catalog.json').exists())
            # Direct ECC mode protects an output path, not coordinates across directories.
            original_ecc = Path(custom_deploy['resourceRoot']) / custom_catalog[0]['path']
            original_hash = hashlib.sha256(original_ecc.read_bytes()).hexdigest()
            changed_source = Path(tmp) / 'changed.bed'
            changed_source.write_text('chr1\t299\t400\tPRIVATE_CHANGED\n')
            second = Path(tmp) / 'same coordinate new directory'
            changed = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', str(changed_source),
                                      '--schema', str(schema), '--category', 'interval', '--output', str(second),
                                      '--runtime', deployment['runtime']], capture_output=True, text=True)
            self.assertEqual(0, changed.returncode, changed.stdout + changed.stderr)
            second_catalog = json.loads((second / 'catalog.json').read_text())
            self.assertEqual(custom_catalog[0]['id'], second_catalog[0]['id'])
            self.assertEqual(custom_catalog[0]['release'], second_catalog[0]['release'])
            self.assertEqual(original_hash, hashlib.sha256(original_ecc.read_bytes()).hexdigest())
            self.assertNotEqual(original_hash, hashlib.sha256((second / 'resources' / second_catalog[0]['path']).read_bytes()).hexdigest())
            # Every failing build keeps its failed-generation logs but no catalog.
            for name, contents, category, schema_name in (
                ('invalid-coordinate', 'chr1\t200\t100\tbad\n', 'interval', 'interval'),
                ('unknown-contig', 'chrUn\t99\t200\tbad\n', 'interval', 'interval'),
                ('missing-parent', 'chr1\tprivate\texon\t100\t150\t.\t+\t.\tgene_id "G"; transcript_id "T";\n', 'gene', 'gene'),
            ):
                bad_source = Path(tmp) / (name + '.txt')
                bad_source.write_text(contents)
                bad_output = Path(tmp) / name
                bad = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', str(bad_source),
                                      '--schema', str(output / ('sources/' + schema_name + '.schema.json')),
                                      '--category', category, '--output', str(bad_output),
                                      '--runtime', deployment['runtime']], capture_output=True, text=True)
                self.assertNotEqual(0, bad.returncode, bad.stdout + bad.stderr)
                self.assertFalse((bad_output / 'catalog.json').exists())
            catalog = Path(deployment['catalog'])
            before = catalog.read_bytes()
            repeat = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(0, repeat.returncode)
            self.assertEqual(before, catalog.read_bytes())

    def test_unsupported_model_rejected_without_an_output(self):
        self.assertTrue(SCRIPT.is_file(), 'Private resource builder must exist')
        with tempfile.TemporaryDirectory(prefix='svlink-private-reject-') as tmp:
            folder = Path(tmp)
            schema = folder / 'schema.json'
            schema.write_text(json.dumps({'id': 'lookup', 'model': 'lookup'}))
            source = folder / 'source.tsv'
            source.write_text('key\tvalue\ngene1\t1\n')
            output = folder / 'out'
            result = subprocess.run([sys.executable, str(SCRIPT), 'build',
                                     '--source', str(source), '--schema', str(schema),
                                     '--category', 'interval', '--output', str(output)],
                                    capture_output=True, text=True)
            self.assertNotEqual(0, result.returncode)
            self.assertIn('Supported models', result.stderr)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
