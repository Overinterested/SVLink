import json
import unittest
from pathlib import Path

from svlink_report_export.gene_evidence import (
    OPEN_TARGETS, PROTEIN_CODING, classify_record, load_index, matches_open_targets, merge_target, open_targets_id,
    target_fields,
)


class GeneEvidenceTest(unittest.TestCase):
    def test_only_gene_models_create_gene_evidence(self):
        gene = {'id': 'gencode', 'category': 'gene'}
        record = {'geneId': 'ENSG00000049540.1', 'parsedAttributes': {'gene_type': 'protein_coding'}}
        self.assertEqual((PROTEIN_CODING, OPEN_TARGETS), classify_record(record, gene))
        self.assertEqual((), classify_record(
            {'parsedAttributes': {'Haploinsufficiency Score': '3'}},
            {'id': 'clingen_gene', 'category': 'interval'}))
        self.assertEqual((), classify_record(
            {'parsedAttributes': {'gene_type': 'protein_coding'}},
            {'id': 'gene2phenotype', 'category': 'lookup'}))

    def test_exact_ensembl_and_unique_hgnc_mapping(self):
        index = load_index()
        target = next(iter(index['ensembl']))
        self.assertTrue(matches_open_targets({'geneId': target + '.2'}, {}, index))
        self.assertFalse(matches_open_targets({'geneId': 'ENSG00000000000'}, {}, index))
        hgnc = next(iter(index['hgnc']))
        self.assertTrue(matches_open_targets(
            {'rawAttributes': f'db_xref "HGNC:HGNC:{hgnc}";'}, {}, index))
        self.assertFalse(matches_open_targets(
            {'rawAttributes': f'db_xref "HGNC:{hgnc}"; db_xref "HGNC:99999999";'}, {}, index))

    def test_manifest_excludes_clingen_and_gene2phenotype(self):
        snapshot = json.loads(Path(__file__).with_name('open-targets-genes.json').read_text())['snapshot']
        self.assertEqual('26.09', snapshot['release'])
        self.assertEqual('CC0-1.0', snapshot['license'])
        self.assertIn('clingen', snapshot['excludedSources'])
        self.assertIn('gene2phenotype', snapshot['excludedSources'])
        self.assertEqual(
            'germline-eva-pathogenic-reviewed-or-panelapp-green-v1',
            snapshot['policy'])

    def test_refseq_id_resolution_uses_the_same_hgnc_mapping_as_the_filter(self):
        index = load_index()
        record = {'geneId': 'CFAP74', 'rawAttributes': 'db_xref "HGNC:HGNC:29368";'}
        self.assertEqual('ENSG00000142609', open_targets_id(record, {}, index))
        self.assertIsNone(open_targets_id(record, {'hgnc_id': 'HGNC:99999999'}, index))
        self.assertIsNone(open_targets_id({**record, 'geneId': 'ENSG00000000000'}, {}, index))
        gene = {'id': 'CFAP74'}
        merge_target(gene, {'openTargetsGeneId': 'ENSG00000142609'})
        merge_target(gene, {'openTargetsGeneId': 'ENSG00000999999'})
        merge_target(gene, {'openTargetsGeneId': 'ENSG00000142609'})
        self.assertEqual({'id': 'CFAP74', 'openTargetsGeneIdStatus': 'ambiguous'}, gene)

    def test_structured_cross_references_are_checked_against_raw_attributes(self):
        index = load_index()
        record = {'geneId': 'CFAP74'}
        attrs = {'db_xref': 'GeneID:79846,HGNC:HGNC:29368'}
        self.assertEqual('ENSG00000142609', open_targets_id(record, attrs, index))
        record['rawAttributes'] = 'db_xref "HGNC:99999999";'
        self.assertEqual({'openTargetsGeneIdStatus': 'ambiguous'}, target_fields(record, attrs, index))

    def test_conflicting_ensembl_and_hgnc_disable_filter_and_detail_mapping(self):
        index = load_index()
        target = 'ENSG00000142609'
        other = next(value for value in index['ensembl'] if value != target)
        record = {'geneId': other, 'parsedAttributes': {'hgnc_id': 'HGNC:29368'}}
        self.assertNotIn(OPEN_TARGETS, classify_record(record, {'category': 'gene'}))
        gene = {'openTargetsGeneId': other}
        merge_target(gene, target_fields(record, record['parsedAttributes'], index))
        self.assertEqual({'openTargetsGeneIdStatus': 'ambiguous'}, gene)
