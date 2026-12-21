import copy
import gzip
import tempfile
import unittest
from pathlib import Path

from report_quality import add_genotype_summary, enrich_payload, frequency, overlap_evidence, parse_reference


class ReportQualityTest(unittest.TestCase):
    def test_embedded_vcf_info_stops_before_format_and_keeps_terminal_flag(self):
        raw='chr1\t10\t20\tid:ALT1\tchr1 10 id N <DEL> . PASS END=20;AF=0.1;FLAG GT:GQ 0/1:50 0/0:60'
        attrs,ref=parse_reference(raw,'id:ALT1')
        self.assertEqual(attrs,{'END':'20','AF':'0.1','FLAG':True})
        self.assertEqual(ref['start'],10)
        from report_quality import sites_only_reference
        safe=sites_only_reference(raw)
        self.assertNotIn('GT:GQ',safe);self.assertNotIn('0/1:50',safe)
        self.assertEqual(parse_reference(safe,'id:ALT1')[0],attrs)

    def test_ccre_bed9plus1_attributes_and_coordinates(self):
        raw='chr1\t10034\t10250\tEH38E2776516\tchr1 10033 10250 EH38E2776516 0 . 10033 10250 255,167,0 pELS'
        attrs,ref=parse_reference(raw,'EH38E2776516')
        self.assertEqual(attrs['cCREClass'],'pELS');self.assertEqual(attrs['score'],'0')
        self.assertEqual((ref['start'],ref['end']),(10034,10250))

    def test_non_vcf_and_gtf_payloads_are_never_truncated(self):
        from report_quality import sites_only_reference
        raw='chr1\t11\t20\tbed-id\tchr1 10 20 bed-id 0 . 10 20 255,0,0 other-class'
        self.assertEqual(sites_only_reference(raw),raw)
        raw='chr1\tsource\texon\t10\t20\t.\t+\t.\tgene_id "g"; transcript_id "t";'
        self.assertEqual(sites_only_reference(raw),raw)

    def test_report_normalization_removes_gt_from_raw_fields_and_reparses(self):
        from svlink_report_export.build_full_report import normalize_record
        raw='chr1\t10\t20\tid:ALT1\tchr1 10 id N <DEL> . PASS END=20;AF=0.1 GT 0/1'
        record=dict(recordKey='k',recordId='id:ALT1',resourceId='hgsvc',rawAttributes=raw,
            parsedAttributes={'AF':'0.1 GT 0/1'},fields=[{'field':'attributes','value':raw}])
        normalized=normalize_record(record)
        self.assertEqual(normalized['parsedAttributes']['AF'],'0.1')
        self.assertNotIn('0/1',str(normalized))
    def test_real_reference_type_and_af_are_not_input_evidence(self):
        raw = 'chr1 10000 295666 source:ALT1 chr1 10000 source N <DUP> 134 HIGH_NCR END=295666;SVTYPE=DUP;AF=0.001997;AN=69594;FLAG'
        payload = {'variants': [{'id': 'input', 'chrom': '1', 'start': 10059, 'end': 10060,
                                'type': 'INS', 'length': 3242, 'af': None,
                                'annotations': [{'resource': 'gnomAD', 'recordId': 'source:ALT1', 'rawAttributes': raw}]}]}
        enrich_payload(payload)
        variant = payload['variants'][0]
        hit = variant['annotations'][0]
        self.assertEqual(hit['start'], 10000)
        self.assertEqual(hit['end'], 295666)
        self.assertEqual(hit['type'], 'DUP')
        self.assertFalse(hit['typeMatch'])
        self.assertIsNone(hit['overlap']['reciprocal'])
        self.assertEqual(hit['overlap']['status'], 'interval_metric_not_applicable')
        self.assertEqual(hit['frequency']['value'], 0.001997)
        self.assertEqual(variant['frequency']['status'], 'missing')
        self.assertIsNone(variant['af'])
        self.assertEqual(hit['rawAttributes'], raw)
        self.assertTrue(hit['parsedAttributes']['FLAG'])
        self.assertEqual(enrich_payload(copy.deepcopy(payload)), payload)

    def test_reciprocal_has_both_interval_denominators(self):
        value = overlap_evidence({'chrom': '1', 'start': 100, 'end': 199, 'type': 'DEL', 'length': 9999},
                                 {'chrom': 'chr1', 'start': 150, 'end': 349, 'type': 'DEL'})
        self.assertEqual(value['bp'], 50)
        self.assertEqual(value['inputFraction'], 0.5)
        self.assertEqual(value['referenceFraction'], 0.25)
        self.assertEqual(value['reciprocal'], 0.25)

    def test_gtf_attributes_have_no_invented_coordinates_or_exon_label(self):
        attrs, reference = parse_reference('gene_id "ENSG1.2"; gene_name "ABC"; gene_type "protein_coding";', 'ENSG1.2')
        self.assertEqual(attrs['gene_type'], 'protein_coding')
        self.assertIsNone(reference)
        payload = {'variants': [{'type': 'DEL', 'annotations': [{'resource': 'GENCODE', 'recordId': 'ENSG1.2',
                    'rawAttributes': 'gene_id "ENSG1.2";', 'start': 10, 'end': 20}]}]}
        enrich_payload(payload)
        self.assertIsNone(payload['variants'][0]['annotations'][0]['start'])
        self.assertIsNone(payload['variants'][0]['annotations'][0]['overlap']['bp'])

    def test_parse_requires_reference_record_identity(self):
        attrs, reference = parse_reference('chr1 100 200 another chr1 100 original N <DEL> . PASS END=200;AF=0.1', 'wanted')
        self.assertIsNone(reference)
        self.assertEqual(attrs, {})

    def test_counts_distinguish_pairs_records_and_inputs(self):
        hit = {'resource': 'gnomAD', 'recordId': 'same', 'rawAttributes': ''}
        payload = {'variants': [{'type': 'DEL', 'annotations': [dict(hit), dict(hit)]}, {'type': 'DEL', 'annotations': [dict(hit)]}, {'annotations': []}]}
        enrich_payload(payload)
        overview = payload['overview']
        self.assertEqual((overview['knownSvHitCount'], overview['knownSvUniqueRecordCount'], overview['knownSvOverlappingVariantCount']), (3, 1, 2))
        self.assertEqual(overview['resourceCoverage'][0]['overlappingVariantCount'], 2)
        self.assertEqual(overview['resourceTypeCounts']['gnomAD']['DEL'], 3)
        self.assertEqual(overview['resourceVariantTypeCounts']['gnomAD']['DEL'], 2)
        self.assertIsNone(payload['resources'][0]['version'])

    def test_unique_resource_type_counts_keep_duplicate_input_ids_and_separate_types(self):
        hit = {'resource': 'gnomAD', 'recordId': 'same', 'rawAttributes': ''}
        other = dict(hit, resource='1000G')
        payload = {'variants': [{'id': 'duplicate', 'type': 'DEL', 'annotations': [dict(hit), dict(hit), other]},
                                {'id': 'duplicate', 'type': 'DEL', 'annotations': [dict(hit)]},
                                {'id': 'ins', 'type': 'INS', 'annotations': [dict(hit)]}]}
        enrich_payload(payload)
        self.assertEqual(payload['overview']['resourceVariantTypeCounts'], {'gnomAD': {'DEL': 2, 'INS': 1}, '1000G': {'DEL': 1}})
        self.assertEqual(payload['overview']['resourceTypeCounts']['gnomAD'], {'DEL': 3, 'INS': 1})

    def test_frequency_zero_missing_invalid_and_multiallelic(self):
        self.assertEqual(frequency('0', 'input')['value'], 0)
        for raw in (None, '', '.'):
            self.assertEqual(frequency(raw, 'input')['status'], 'missing')
        for raw in ('nan', 'inf', '-0.1', '1.1', 'word'):
            self.assertEqual(frequency(raw, 'input')['status'], 'invalid')
        self.assertEqual(frequency('0.1,0.2', 'reference', 1)['value'], 0.2)
        self.assertEqual(frequency('0.1', 'reference', 1)['status'], 'allele_unavailable')

    def test_input_af_normalization_preserves_raw_and_first_alt_on_repeat(self):
        payload = {'variants': [{'af': raw} for raw in ('.', '0.01,0.2', 'NaN', '0', '1.2')]}
        enrich_payload(payload)
        self.assertEqual([variant['af'] for variant in payload['variants']], [None, .01, None, 0, None])
        self.assertEqual([variant['frequency']['raw'] for variant in payload['variants']], ['.', '0.01,0.2', 'NaN', '0', '1.2'])
        self.assertEqual(payload['overview']['alleleFrequencyStatusCounts'], {'missing': 1, 'reported': 2, 'invalid': 2})
        self.assertEqual(enrich_payload(copy.deepcopy(payload)), payload)

    def test_unknown_carrier_counts_are_not_zero_in_details_or_bins(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.vcf'
            path.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\n'
                            '1\t100\tnoGT\tN\t<DEL>\t.\tPASS\t.\tDP\t22\t20\n'
                            '1\t200\tmissingGT\tN\t<DEL>\t.\tPASS\t.\tGT\t./.\t./.\n'
                            '1\t300\tzero\tN\t<DEL>\t.\tPASS\t.\tGT\t0/0\t0/0\n'
                            '1\t400\tone\tN\t<DEL>\t.\tPASS\t.\tGT\t0/1\t./.\n')
            payload = {'overview': {'sampleCount': 2}, 'manifest': {'sourceVcf': str(path)},
                       'variants': [{'row': row, 'carrierCount': 0} for row in range(2, 6)]}
            enrich_payload(payload)
        self.assertEqual([variant['carrierCount'] for variant in payload['variants']], [None, None, 0, 1])
        self.assertEqual(payload['overview']['carrierBins'], {'Not calculable': 2, '0': 1, '1': 1})
        self.assertIsNone(payload['variants'][0]['genotypeSummary']['carrierCount'])
        self.assertIsNone(payload['variants'][1]['genotypeSummary']['carrierCount'])

    def test_no_samples_have_no_calculable_carrier_count(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.vcf'
            path.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                            '1\t100\tx\tN\t<DEL>\t.\tPASS\t.\n')
            payload = {'overview': {'sampleCount': 0}, 'manifest': {'sourceVcf': str(path)}, 'variants': [{'row': 2, 'carrierCount': 0}]}
            enrich_payload(payload)
        self.assertIsNone(payload['variants'][0]['carrierCount'])
        self.assertEqual(payload['overview']['carrierBins'], {'Not calculable': 1})

    def test_gt_partial_missing_haploid_and_nonleading_format(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.vcf.gz'
            with gzip.open(path, 'wt') as stream:
                stream.write('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\tC\tD\tE\n')
                stream.write('1\t100\tx\tN\t<DEL>\t.\tPASS\t.\tDP:GT\t2:0/1\t2:./1\t0:./.\t2:1\n')
            variants = [{'row': 2, 'af': None}]
            add_genotype_summary(variants, path)
        summary = variants[0]['genotypeSummary']
        self.assertEqual((summary['fullyCalledCount'], summary['partialCallCount'], summary['missingCount'], summary['absentCount']), (2, 1, 1, 1))
        self.assertEqual((summary['calledAlleleCount'], summary['altAlleleCount'], summary['carrierCount']), (4, 3, 3))
        self.assertEqual(summary['anyAltAlleleFrequency'], .75)
        self.assertIsNone(variants[0]['af'])


if __name__ == '__main__':
    unittest.main()
