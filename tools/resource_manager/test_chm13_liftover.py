import json
from pathlib import Path
import tempfile
import unittest

from chm13_liftover import build_plan, command_for, dependency_sources, validate_dependencies


def resource(rid, assembly, path=None, category='regulatory', passed=True):
    return dict(resourceId=rid, assembly=assembly, category=category, files=[dict(
        kind='ecc', path=path or '/r/{}/{}/resource.ecc'.format(rid, assembly), bytes=10,
        metadata=dict(release='v1', fieldNames=['contig', 'start', 'end', 'source_record_id', 'attributes']),
        streamAudit=dict(status='PASSED' if passed else 'FAILED'))])


class Chm13PlanTest(unittest.TestCase):
    def test_existing_target_aliases_skip_and_all_resource_classes_accounted_for(self):
        rows = [resource('refseq', 'GRCh38'), resource('refseq', 'T2T-CHM13v2.0'),
                resource('enhancerdb2', 'GRCh38'), resource('enhancerdb2', 'GRCh37'),
                resource('clingen_dosage_region', 'GRCh38', '/r/region.ecc'),
                resource('gnomad_sv', 'GRCh38'), resource('pgg_sv', 'GRCh37'),
                resource('colors_sv', 'GRCh38'),
                resource('phylop', 'GRCh38'), resource('segdup', 'GRCh38'),
                resource('hgnc', 'Independent'), resource('mane', 'Independent'),
                resource('dbnsfp', 'GRCh38'), resource('custom', 'GRCh38')]
        plan = build_plan(dict(resources=rows, generatedAt='test', host='compute01'))
        by_id = {r['resourceId']: r for r in plan['resources']}
        self.assertEqual('EXISTING_CHM13_ECC', by_id['refseq']['action'])
        self.assertEqual('GRCh38', by_id['enhancerdb2']['sourceAssembly'])
        self.assertEqual('PROJECT_COORDINATES', by_id['enhancerdb2']['action'])
        self.assertEqual('03-dosage', by_id['clingen_dosage_region']['phase'])
        self.assertEqual('04-sv', by_id['pgg_sv']['phase'])
        self.assertEqual('PROVIDER_CHM13_CALLSET_REQUIRED', by_id['colors_sv']['action'])
        self.assertEqual('SPECIALIZED_SCORE_MAPPING_REQUIRED', by_id['phylop']['action'])
        self.assertEqual('TARGET_SPECIFIC_RESOURCE_REQUIRED', by_id['segdup']['action'])
        self.assertEqual('SHARE_BY_IDENTIFIER', by_id['hgnc']['action'])
        self.assertEqual('TRANSCRIPT_MAPPING_REVIEW_REQUIRED', by_id['mane']['action'])
        self.assertEqual('RESOURCE_POLICY_REVIEW_REQUIRED', by_id['custom']['action'])
        self.assertNotIn('dbnsfp', by_id)
        self.assertTrue(all(not r['activationAllowed'] for r in plan['resources']))

    def test_ambiguous_versions_need_selection_failed_audits_not_chosen(self):
        a = resource('enhancerdb2', 'GRCh38', '/r/managed/enhancer/a.ecc')
        a['files'].append(dict(a['files'][0], path='/r/managed/enhancer/b.ecc'))
        snap = dict(resources=[a, resource('fantom5', 'GRCh38', passed=False)])
        rows = {r['resourceId']: r for r in build_plan(snap)['resources']}
        self.assertEqual('SOURCE_SELECTION_REQUIRED', rows['enhancerdb2']['action'])
        self.assertEqual('SOURCE_AUDIT_REQUIRED', rows['fantom5']['action'])
        rows = {r['resourceId']: r for r in build_plan(snap, {
            'enhancerdb2@main': '/r/managed/enhancer/b.ecc'})['resources']}
        self.assertEqual('PROJECT_COORDINATES', rows['enhancerdb2']['action'])
        self.assertEqual('/r/managed/enhancer/b.ecc', rows['enhancerdb2']['sourcePath'])
        with self.assertRaisesRegex(ValueError, 'not a passed source'):
            build_plan(snap, {'enhancerdb2@main': '/not/in/snapshot.ecc'})
        with self.assertRaisesRegex(ValueError, 'Unknown selection'):
            build_plan(snap, {'typo@main': '/r/no.ecc'})

    def test_command_preserves_projection_and_compute_limits(self):
        row = build_plan(dict(resources=[resource('gnomad_sv', 'GRCh38')]))['resources'][0]
        cmd = command_for(row, Path('/deps'), Path('/out'), Path('/resources'),
                          'java17', 'javac17', '80g', 4)
        self.assertIn('T2T-CHM13v2.0', cmd)
        self.assertIn('/deps/grch38-chm13v2.chain', cmd)
        self.assertIn('/deps/chm13v2-grch38.chain', cmd)
        self.assertIn('80g', cmd)
        self.assertIn('--run', cmd)

    def test_dependencies_are_official_and_tampering_is_rejected(self):
        sources = dependency_sources()
        self.assertEqual(7, len(sources))
        self.assertTrue(all(url.startswith('https://') for url, fmt in sources.values()))
        self.assertNotIn('hg38ToHs1.over.chain.gz', sources)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            from resource_inventory import hashes
            files = {}
            for name in sources:
                (root/name).write_text('test')
                files[name] = hashes(root/name, {}, 'all')
            (root/'manifest.json').write_text(json.dumps(dict(status='SUCCEEDED', files=files)))
            validate_dependencies(root)
            (root/'hs1.chrom.sizes').write_text('changed')
            with self.assertRaisesRegex(ValueError, 'Dependency changed'):
                validate_dependencies(root)


if __name__ == '__main__':
    unittest.main()
