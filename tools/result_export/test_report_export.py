import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from svlink_report_export import build_report


class ExportIdentityTest(unittest.TestCase):
    def test_gwas_report_link_and_lookup_require_an_explicit_gene_identifier(self):
        script = build_report.JS2 + build_report.OFFLINE_RESOURCE_PATCH
        harness = r"""
const assert = require('node:assert/strict');
const nodes = new Map();
const document = {
  querySelectorAll: () => [],
  querySelector(selector) {
    if (!nodes.has(selector)) nodes.set(selector, {
      style: {}, classList: {add() {}, remove() {}}, children: []
    });
    return nodes.get(selector);
  }
};
const window = {__SVLINK_DATA__: {}};
const requests = [];
let returnedId = 'ENSG00000142609';
async function fetch(_url, options) {
  requests.push(JSON.parse(options.body).variables.id);
  return {ok: true, json: async () => ({data: {target: {id: returnedId}}})};
}
"""
        checks = r"""
(async () => {
  const symbol = 'CFAP74', target = 'ENSG00000142609';
  const refseq = {id: symbol, symbol};
  const testGene = async (genes) => {
    state.payload.genes = genes;
    const status = $('#openTargetsStatus');
    status.textContent = '';
    $('#openTargetsBody').innerHTML = '';
    openGene(refseq.id);
    await $('#loadOpenTargets').onclick();
    return [$('#drawer').innerHTML, status.textContent];
  };
  const ensembl = {id: target + '.3', symbol};
  state.payload.genes = [ensembl, refseq, {id: 'ENSG00000222222', symbol}];
  const field = {field: 'gene_name', value: symbol};
  assert.match(linkForField(field), /data-gene="CFAP74"/);
  assert.match(geneLinks({annotations: [{fields: [field]}]}), /data-gene="CFAP74"/);
  state.payload.genes = state.payload.genes.filter(gene => gene !== refseq);
  assert.doesNotMatch(linkForField(field), /data-gene/);
  assert.doesNotMatch(geneLinks({annotations: [{fields: [field]}]}), /data-gene/);
  const [html, status] = await testGene([ensembl, refseq, {...ensembl, id: target + '.4'}]);
  assert.match(html, /search\?q=CFAP74/);
  assert.match(status, /No exact Ensembl gene ID/);
  assert.deepEqual(requests, []);

  const [unmapped, missingStatus] = await testGene([refseq]);
  assert.match(unmapped, /search\?q=CFAP74/);
  assert.match(missingStatus, /No exact Ensembl gene ID/);
  const [, ambiguousStatus] = await testGene([refseq, ensembl, {id: 'ENSG00000222222', symbol}]);
  assert.match(ambiguousStatus, /No exact Ensembl gene ID/);
  const [, candidateStatus] = await testGene([refseq, {...ensembl, openTargetsGeneIdStatus: 'ambiguous'}]);
  assert.match(candidateStatus, /No exact Ensembl gene ID/);
  assert.deepEqual(requests, []);

  const [savedHtml, savedStatus] = await testGene([{...refseq, openTargetsGeneId: target}]);
  assert.match(savedHtml, /platform\.opentargets\.org\/target\/ENSG00000142609/);
  assert.equal(savedStatus, 'LIVE');
  const [conflictHtml, conflictStatus] = await testGene([
    {...refseq, openTargetsGeneId: target, openTargetsGeneIdStatus: 'ambiguous'}, ensembl
  ]);
  assert.match(conflictHtml, /search\?q=CFAP74/);
  assert.match(conflictStatus, /Conflicting gene identifiers/);
  assert.deepEqual(requests, [target]);

  returnedId = 'ENSG00000222222';
  const [, mismatchedStatus] = await testGene([{...refseq, openTargetsGeneId: target}, ensembl]);
  assert.equal(mismatchedStatus, 'UNAVAILABLE');
  assert.match($('#openTargetsBody').innerHTML, /No exact Open Targets target returned/);
  assert.deepEqual(requests, [target, target]);
  const links = geneLinks({id:'sv', annotations:[{fields:[field,{field:'gene_id',value:ensembl.id}]}]});
  assert.equal((links.match(/<button/g)||[]).length, 1);
  assert.match(links, /data-gene-label="CFAP74"/);
  const duplicate = {id:'sv', start:200, annotations:[{fields:[field,{field:'gene_id',value:ensembl.id}]}]};
  state.payload.variants = [{id:'sv', start:100, annotations:[]}, duplicate];
  const sourceButton = {dataset:{gene:refseq.id}};
  $('#drawer').querySelectorAll = () => [sourceButton];
  let opened;
  loadGeneLocus = (_gene, variant) => { opened = variant; };
  openGeneGroup(symbol, duplicate);
  sourceButton.onclick();
  assert.equal(opened, duplicate);
  const reference = {resource:'gnomAD', recordId:'gnomAD-1', fields:[]};
  state.payload.variants[0].annotations.push(reference);
  duplicate.annotations.push(reference);
  const svButton = {dataset:{variantRow:'1'}};
  const hitButton = {dataset:{variantRow:'1',hitResource:'gnomAD',hitRecord:'gnomAD-1'}};
  const table = {
    querySelector: () => ({}),
    querySelectorAll: selector => selector==='[data-variant]' ? [svButton] : selector==='[data-hit-record]' ? [hitButton] : [],
  };
  $('#variantPanel').querySelector = () => table;
  $('#columnOptions').querySelectorAll = () => [];
  openVariant = variant => { opened = variant; };
  openAnnotationRecord = (_hit, variant) => { opened = variant; };
  renderResourceTable();
  for(const button of [svButton, hitButton]){
    opened = null;
    button.onclick();
    assert.equal(opened, duplicate);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run(['node', '-'], input=harness + script + checks,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_report_stores_exact_refseq_mapping(self):
        hit = {'resource': 'RefSeq', 'recordId': 'CFAP74', 'fields': [],
               'rawAttributes': 'gene_id "CFAP74"; db_xref "HGNC:HGNC:29368";'}
        payload = {'overview': {}, 'manifest': {}, 'variants': [{
            'id': 'sv', 'chrom': '1', 'start': 10, 'end': 20, 'length': 11,
            'type': 'DEL', 'annotations': [hit]}],
            'genes': [{'id': 'CFAP74', 'symbol': 'CFAP74'}], 'knownSvs': [], 'resources': []}
        with tempfile.TemporaryDirectory() as directory, patch.dict('sys.modules', {'plot_report': None}):
            root = Path(directory)
            build_report.write_report(payload, root)
            self.assertIn('"openTargetsGeneId":"ENSG00000142609"', (root / 'assets/entities-data.js').read_text())

    def test_private_shared_locus_source_is_listed_without_materializing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'data').mkdir(); (root / 'assets').mkdir()
            payload = {'genes': [{'id': 'G', 'symbol': 'GENE'}], 'manifest': {
                'sharedGeneLoci': {'private_gene': {'source': 'Private gene model', 'models': 1}}}}
            status = build_report.write_locus_assets(payload, root, {}, portable_assets=False)
            self.assertEqual('ON_DEMAND', status['Private gene model|G']['status'])
            self.assertEqual('ON_DEMAND', payload['manifest']['locusCoverage']['Private gene model']['status'])
            self.assertFalse(list(root.rglob('G.json')))

    def test_shared_server_loci_are_on_demand_without_task_models(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'data').mkdir();(root/'assets').mkdir()
            payload={'genes':[{'id':'G','symbol':'GENE'}],
                     'manifest':{'sharedGeneLoci':{'gencode':{'source':'GENCODE','models':100}}}}
            status=build_report.write_locus_assets(payload,root,{},portable_assets=False)
            self.assertEqual('ON_DEMAND',status['GENCODE|G']['status'])
            self.assertEqual('ON_DEMAND',payload['manifest']['locusCoverage']['GENCODE']['status'])
            self.assertFalse(list(root.rglob('G.json')))

    def test_locus_source_aliases_and_real_missing_status(self):
        from locus import load_gtf
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            (root / 'assets').mkdir()
            gtf = root / 'refseq.gtf'
            gtf.write_text('chr1\ts\texon\t100\t200\t.\t+\t.\tgene_id "ABC"; transcript_id "NM_1"; gene "ABC";\n')
            payload = {'genes': [{'id': 'ENSG1', 'symbol': 'ABC'}, {'id': 'ENSG2', 'symbol': 'ENSG2'}], 'manifest': {}}
            status = build_report.write_locus_assets(payload, root, {'RefSeq': load_gtf(gtf, 'RefSeq')})
            self.assertEqual(status['RefSeq|ENSG1']['status'], 'AVAILABLE')
            self.assertEqual(status['RefSeq|ENSG2']['status'], 'GENE_NOT_MAPPED_IN_LOCAL_INDEX')
            self.assertEqual(status['GENCODE|ENSG1']['status'], 'SOURCE_NOT_CONFIGURED')
            self.assertTrue((root / 'data/loci/refseq/ENSG1.json').is_file())
            self.assertEqual(json.loads((root / 'data/loci-index.json').read_text())['paths']['RefSeq|ENSG1'], 'loci/refseq/ABC.json')

    def test_feature_identity_shared_record_context_and_lazy_assets(self):
        variants = []
        raw = 'gene_id "G"; transcript_id "T"; exon_number "1";'
        for index in range(2):
            annotations = [{'resource': 'GENCODE', 'recordId': 'G', 'rawAttributes': raw,
                            'fields': [{'field': 'gene_id', 'value': 'G'}, {'field': 'feature', 'value': feature}]} for feature in ('exon', 'CDS')]
            variants.append({'id': 'sv' + str(index), 'row': index, 'chrom': '1', 'start': 100 + index,
                             'end': 200, 'length': 100, 'type': 'DEL', 'af': None, 'annotations': annotations})
        payload = {'overview': {}, 'manifest': {}, 'variants': variants, 'genes': [{'id': 'G', 'symbol': 'Gene'}], 'knownSvs': [], 'resources': []}
        with tempfile.TemporaryDirectory() as directory, patch.dict('sys.modules', {'plot_report': None}):
            root = Path(directory)
            build_report.write_report(payload, root)
            first, second = variants[0]['annotations']
            self.assertNotEqual(first['detailKey'], second['detailKey'])
            self.assertEqual(first['detailKey'], variants[1]['annotations'][0]['detailKey'])
            text = (root / first['detailAsset']).read_text()
            self.assertNotIn('inputCoordinates', text)
            self.assertNotIn('variantId', text)
            html = (root / 'index.html').read_text()
            self.assertNotIn('src="assets/variants-data.js"', html)
            self.assertNotIn('src="assets/loci-index.js"', html)
            browser_text = (root / 'assets/variants-data.js').read_text()
            browser = json.loads(browser_text.split('=', 1)[1].rstrip(';'))
            self.assertEqual(browser[0]['geneRefs'], [{'id': 'G', 'symbol': 'Gene'}])
            self.assertNotIn('rawAttributes', browser_text)
            self.assertEqual(len(browser[0]['annotations']), 2)
            self.assertEqual(json.loads((root / 'data/annotation-hits.json').read_text())[0]['variantId'], 'sv0')


if __name__ == '__main__':
    unittest.main()
