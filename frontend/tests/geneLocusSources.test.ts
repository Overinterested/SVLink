import assert from 'node:assert/strict';
import test from 'node:test';
import { geneLocusSources } from '../src/utils/geneLocusSources.ts';
import type { GeneDetail } from '../src/types/index.ts';

const gene: GeneDetail = { id: 'PRIVATE_G1', symbol: 'PRIVATE_GENE', variantCount: 2, variants: [],
  evidence: [], resources: ['Synthetic gene'] };

test('private gene source uses the task shared-locus identity and source label', () => {
  assert.deepEqual(geneLocusSources(gene, [
    { id: 'private_gene', label: 'Synthetic gene', category: 'gene' },
    { id: 'unrelated', label: 'Other gene', category: 'gene' },
  ], { sharedGeneLoci: { private_gene: { source: 'Synthetic gene' } } }),
  [{ label: 'Synthetic gene', value: 'private_gene' }]);
});

test('historical shared identity is retained without relabeling it as GENCODE', () => {
  assert.deepEqual(geneLocusSources(gene, [{ id: 'private_gene', label: 'Synthetic gene', category: 'gene' }],
    { sharedGeneLoci: { gencode: { source: 'Synthetic gene' } } }),
  [{ label: 'Synthetic gene', value: 'gencode' }]);
});

test('legacy GENCODE/RefSeq require recorded resource evidence; empty tasks invent no options', () => {
  const legacy = { ...gene, resources: ['GENCODE', 'RefSeq'] };
  assert.deepEqual(geneLocusSources(legacy, [
    { id: 'gene', label: 'GENCODE', category: 'gene' },
    { id: 'refseq', label: 'RefSeq', category: 'gene' },
  ], null), [{ label: 'GENCODE', value: 'gencode' }, { label: 'RefSeq', value: 'refseq' }]);
  assert.deepEqual(geneLocusSources({ ...gene, resources: [] }, [], null), []);
});

test('feature evidence and task locusSources can resolve a source without catalog metadata', () => {
  assert.deepEqual(geneLocusSources({ ...gene, resources: [], features: [
    { variantId: 'v1', resource: 'Private models', chrom: '1', start: 1, end: 10, label: 'exon' },
  ] }, [], { locusSources: { 'Private models': 1 } }), [{ label: 'Private models', value: 'private_models' }]);
});
