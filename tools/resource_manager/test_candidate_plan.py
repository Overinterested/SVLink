import unittest
from plan_active_resources import candidates


def file(path, status='PASSED', fields=None):
    return dict(path=path,kind='ecc',bytes=5,metadata=dict(release='v1', fieldNames=fields or []),
        streamAudit=dict(status=status,recordsRead=12,reportPath='audit.json'))


def row(rid, files, category='population_sv'):
    return dict(key=rid+'@GRCh38',resourceId=rid,assembly='GRCh38',category=category,files=files)


class CandidatePlanTest(unittest.TestCase):
    def plan(self, rows):
        return candidates(dict(resources=rows,snapshotId='old',generatedAt='old-date',host='web01'))

    def test_separate_components_and_avoid_exports_and_failed_originals(self):
        result=self.plan([row('dbvar_studies',[
            file('/r/ecc-rebuild/dbVar_nstd102.ecc','FAILED'),
            file('/r/repairs/run/dbVar_nstd102.ecc'),file('/r/repairs/run/dbVar_nstd186.ecc')]),
            row('hgsvc_sv',[file('/r/exports/HGSVC_INV.ecc'),file('/r/releases/run/HGSVC_INV.ecc'),file('/r/releases/run/HGSVC_INSDEL.ecc')])])
        self.assertEqual(len(result['resources']),4)
        inv=next(r for r in result['resources'] if r['component']=='inv')
        self.assertIn('/releases/', inv['candidatePath'])
        self.assertTrue(all(not r['activationAllowed'] for r in result['resources']))
        self.assertEqual(result['sourceSnapshotAt'],'old-date')

    def test_multiple_versions_not_guessed_and_gene_schema_blocks_locus(self):
        plan=self.plan([row('gencode',[file('/r/managed/v1/resource.ecc'),file('/r/managed/v2/resource.ecc')],'gene_model'),
            row('refseq',[file('/r/managed/refseq.ecc',fields=['contig','start','end','attributes','source_record_id','contig_rank'])],'gene_model')])
        self.assertIsNone(plan['resources'][0]['candidatePath'])
        self.assertIn('JSON_GENE_SCHEMA_NEEDS_LOCUS_READER_ADAPTER',plan['resources'][1]['blockers'])

    def test_lookup_not_default_and_dbnsfp_excluded(self):
        plan=self.plan([row('mane',[file('/r/managed/mane.ecc')]),row('dbnsfp',[file('/r/dbnsfp.ecc')])])
        self.assertEqual(len(plan['resources']),1)
        self.assertEqual(plan['resources'][0]['mode'],'LOOKUP_AUXILIARY')
        self.assertFalse(plan['resources'][0]['defaultSelected'])

    def test_explicit_repair_batch_uses_its_own_metadata_without_activating(self):
        fields=['contig','contig_rank','start','end','source_record_id','attributes']
        snapshot=dict(resources=[row('gnomad_sv',[
            file('/r/repairs/old/0000-gnomad/a.ecc',fields=fields),
            file('/r/repairs/chosen/0000-gnomad/a.ecc',fields=fields)])],
            snapshotId='s',generatedAt='now',host='server')
        plan=candidates(snapshot,prefer_repair_batch='chosen')
        r=plan['resources'][0]
        self.assertEqual(r['candidatePath'],'/r/repairs/chosen/0000-gnomad/a.ecc')
        self.assertEqual(r['records'],12)
        self.assertNotIn('MULTIPLE_CANDIDATES_REQUIRE_VERSION_CHOICE',r['blockers'])
        self.assertNotIn('INTERVAL_SCHEMA_HEADER_REQUIRED',r['blockers'])
        self.assertIn('SOURCE_IDENTITY_REVIEW_REQUIRED',r['blockers'])
        self.assertFalse(r['activationAllowed'])
        with self.assertRaisesRegex(ValueError,'No passed'):
            candidates(snapshot,prefer_repair_batch='not-found')

    def test_explicit_batch_cannot_select_failed_file(self):
        snapshot=dict(resources=[row('gnomad_sv',[file('/r/repairs/chosen/a.ecc','FAILED')])],
            snapshotId='s',generatedAt='now',host='server')
        with self.assertRaisesRegex(ValueError,'No passed'):
            candidates(snapshot,prefer_repair_batch='chosen')


if __name__=='__main__': unittest.main()
