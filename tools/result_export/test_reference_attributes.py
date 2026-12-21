import unittest
import json
from copy import deepcopy
from pathlib import Path

from svlink_report_export.reference_attributes import present
from svlink_report_export.annotation_export import attributes
from svlink_report_export.build_full_report import normalize_record
from svlink_report_export.reference_attributes import SUPER_DUPS

FIXTURES = json.loads((Path(__file__).parent/'fixtures/reference_attribute_wrappers.json').read_text())
LEGACY_SEGDUP = json.loads((Path(__file__).parent/'fixtures/legacy_segdup_detail.json').read_text())


class ReferenceAttributesTest(unittest.TestCase):
    def test_real_legacy_segdup_container_recovers_empty_stored_detail(self):
        for projection in (present, normalize_record):
            with self.subTest(projection=projection.__name__):
                record=projection(deepcopy(LEGACY_SEGDUP))
                values=attributes(record)
                self.assertTrue(all(key in values for key in SUPER_DUPS))
                self.assertEqual('10027',values['chromStart'])
                self.assertEqual('10000',values['otherStart'])
                self.assertEqual('0.0211381',values['k2K'])
                self.assertEqual(29,len(record['parsedAttributes']))
                self.assertEqual(LEGACY_SEGDUP['rawAttributes'],record['rawAttributes'])
                self.assertEqual(record,present(deepcopy(record)))

    def test_legacy_segdup_container_requires_matching_prefix(self):
        raw=LEGACY_SEGDUP['rawAttributes']
        for invalid in (raw.replace('chr18\t','chr19\t',1),raw.replace('\t10028\t','\t10027\t',1),
                        raw.replace('\t84190\t','\t84191\t',1),raw.replace('\tchr10:10000\t','\tother-id\t',1),
                        raw.replace('\t',' ',4)):
            with self.subTest(raw=invalid):
                record=present(dict(LEGACY_SEGDUP,rawAttributes=invalid,parsedAttributes={}))
                self.assertEqual({},record['parsedAttributes'])
                self.assertEqual(invalid,record['rawAttributes'])
        record=present(dict(LEGACY_SEGDUP,parsedAttributes={'k2K':'source-wins'}))
        self.assertEqual('source-wins',record['parsedAttributes']['k2K'])

    def test_known_liftover_wrappers_expose_source_fields_and_prefixed_provenance(self):
        for name in ('lifted1000g','liftedHgsvc','liftedCcre'):
            with self.subTest(name=name):
                raw=json.dumps(FIXTURES[name])
                record=normalize_record(dict(resourceId=name,recordKey=name,recordId='source',rawAttributes=raw))
                values=attributes(record)
                for key,value in FIXTURES[name]['sourceAttributes'].items():
                    if key not in ('ID','END','SVTYPE'):
                        self.assertEqual(value,values[key])
                self.assertEqual('GRCh37',values['liftover.targetAssembly'])
                self.assertIs(False,values['liftover.variantSemanticsValidated'])
                self.assertNotIn('sourceAttributes',values)
                self.assertNotIn('liftover',values)
                self.assertEqual(raw,record['rawAttributes'])
                if name=='lifted1000g':self.assertEqual(0.241208,record['frequency']['value'])

    def test_serialized_known_wrapper_top_level_wins_without_flattening_other_objects(self):
        attrs={'sourceAttributes':json.dumps({'AF':'0.1','SVTYPE':'DEL','custom':{'nested':'kept'}}),
               'AF':'0.2','SVTYPE':'DUP','liftover':json.dumps({'sourceStart':10})}
        record=present(dict(resourceId='custom',parsedAttributes=attrs,fields=dict(attrs),attributePresentationVersion=1))
        self.assertEqual('0.2',record['parsedAttributes']['AF'])
        self.assertEqual('DUP',record['parsedAttributes']['SVTYPE'])
        self.assertEqual({'nested':'kept'},record['parsedAttributes']['custom'])
        self.assertNotIn('sourceAttributes',attributes(record))
        self.assertEqual(10,attributes(record)['liftover.sourceStart'])

    def test_segdup_real_source_columns_hide_duplicate_raw_representations(self):
        attrs=FIXTURES['segdup']
        raw=json.dumps(attrs)
        record=normalize_record(dict(resourceId='ucsc_segdup',recordKey='segdup',recordId='source',rawAttributes=raw,
                                     fields={key:value for key,value in attrs.items()}))
        values=attributes(record)
        self.assertTrue(all(key in values for key in SUPER_DUPS))
        self.assertEqual('156020216',values['otherStart'])
        self.assertEqual('0.0173215',values['k2K'])
        self.assertNotIn('originalRecord',values)
        self.assertNotIn('sourceColumns',values)
        self.assertEqual(raw,record['rawAttributes'])

    def test_full_server_047_liftover_and_025_segdup_payloads(self):
        fixture_root=Path(__file__).resolve().parents[2]/'backend/src/test/resources/reference-attributes'
        for name,resource in [('047-liftover','1000g_sv_grch37'),('025-segdup','ucsc_segdup')]:
            with self.subTest(name=name):
                source=json.loads((fixture_root/(name+'.json')).read_text())
                raw=json.dumps(source)
                record=normalize_record(dict(resourceId=resource,recordKey=name,recordId='source',rawAttributes=raw))
                values=attributes(record)
                self.assertNotIn('sourceAttributes',values)
                if name=='047-liftover':
                    self.assertEqual('0.241208',values['AF'])
                    self.assertEqual('0.291716',values['AFR_AF'])
                    self.assertGreater(len(record['parsedAttributes']),190)
                else:
                    self.assertTrue(all(key in values for key in SUPER_DUPS))
                    self.assertNotIn('sourceColumns',values)
                    self.assertNotIn('originalRecord',values)

    def test_segdup_invalid_columns_fall_back_and_existing_fields_win(self):
        source=FIXTURES['segdup']
        for invalid in (["bad"]*29, ["bad"]+source['sourceColumns'][-29:]):
            record=present(dict(resourceId='ucsc_segdup',parsedAttributes=dict(source,sourceColumns=invalid,k2K='source-wins')))
            self.assertEqual('source-wins',record['parsedAttributes']['k2K'])
            self.assertEqual('156020216',record['parsedAttributes']['otherStart'])
            self.assertNotIn('sourceColumns',record['parsedAttributes'])
        columns=source['sourceColumns'][-29:].copy()
        columns[5]='unknown'
        record=present(dict(resourceId='ucsc_segdup',parsedAttributes=dict(sourceColumns=columns,originalRecord='unknown')))
        self.assertIn('sourceColumns',record['parsedAttributes'])
        self.assertNotIn('k2K',record['parsedAttributes'])

    def test_description_decodes_once_preserves_plus_and_source(self):
        record = {'resourceId': 'dbvar_nstd186', 'rawAttributes': 'original',
                  'parsedAttributes': {'DESC': 'GRCh37%2Fhg19%201p36+A%252F'}}
        self.assertEqual('GRCh37/hg19 1p36+A%2F', present(present(record))['parsedAttributes']['DESC'])
        self.assertEqual('original', record['rawAttributes'])

    def test_schema_projection_hides_internal_fields(self):
        record = {'resourceId': 'ucsc_segdup', 'referenceCoordinates': {'chrom': 'chr1', 'start': 614574, 'end': 626782},
                  'fields': [{'field': 'start', 'value': 614573}, {'field': 'contig_rank', 'value': 1}],
                  'parsedAttributes': {'originalRecord': '589 chr1 614573 626782 chr1:223888834 0 + chr1 223888834 223900984 12150 49 1000 N/A N/A N/A N/A align_both/0014/both0071908 12271 12 183 12088 11851 237 162 75 0.980394 0.979421 0.019867 0.0199042'}}
        values = attributes(record)
        self.assertEqual(614574, values['START'])
        self.assertEqual('614573', values['chromStart'])
        self.assertEqual('223888834', values['otherStart'])
        self.assertEqual('0.0199042', values['k2K'])
        self.assertNotIn('originalRecord', values)
        self.assertNotIn('start', values)
        self.assertNotIn('contig_rank', values)

    def test_unknown_layout_kept(self):
        record = {'resourceId': 'ucsc_segdup', 'parsedAttributes': {'originalRecord': 'unknown layout'}}
        self.assertEqual('unknown layout', present(record)['parsedAttributes']['originalRecord'])

    def test_segdup_projection_does_not_reintroduce_raw_field(self):
        raw = '589 chr1 614573 626782 chr1:223888834 0 + chr1 223888834 223900984 12150 49 1000 N/A N/A N/A N/A align_both/0014/both0071908 12271 12 183 12088 11851 237 162 75 0.980394 0.979421 0.019867 0.0199042'
        record = {'resourceId': 'ucsc_segdup', 'fields': [{'field': 'originalRecord', 'value': raw}],
                  'parsedAttributes': {'originalRecord': raw}, 'rawAttributes': raw}
        self.assertNotIn('originalRecord', attributes(record))
        self.assertEqual(raw, record['rawAttributes'])
        legacy = present(dict(record))
        legacy['fields'] = [{'field': 'originalRecord', 'value': raw}]
        self.assertNotIn('originalRecord', attributes(legacy))
