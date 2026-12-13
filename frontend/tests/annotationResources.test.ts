import assert from 'node:assert/strict';
import test from 'node:test';
import { groupAnnotationResources, INPUT_ASSEMBLIES, reconcileResourceSelection, resourceDistribution, resourceSourceLabel, resourceVersionLabel } from '../src/utils/annotationResources.ts';
import type { AnnotationResource } from '../src/types/index.ts';

const resource = (id: string, category: string, overrides: Partial<AnnotationResource> = {}): AnnotationResource => ({
  id, label: id, category, assembly: 'GRCh38', available: true, defaultSelected: true, ...overrides,
});

test('submission offers only GRCh37 and GRCh38 while historical assembly matching remains supported', () => {
  assert.deepEqual(INPUT_ASSEMBLIES, ['GRCh37', 'GRCh38']);
});

test('resource groups retain every source and keep assembly separate from category', () => {
  const groups = groupAnnotationResources([
    resource('gencode', 'gene'), resource('refseq', 'gene'), resource('repeat', 'interval'),
    resource('custom', 'new_category'), resource('dbnsfp', 'site_context'),
  ]);
  assert.deepEqual(groups.find(group => group.key === 'gene')?.resources.map(item => item.id), ['gencode', 'refseq']);
  assert.equal(groups.find(group => group.key === 'interval')?.label, 'Interval Features');
  assert.deepEqual(groups.find(group => group.key === 'other')?.resources.map(item => item.id), ['custom']);
  assert.equal(groups.flatMap(group => group.resources).length, 5);
});

test('refresh retains explicit choices, removes unavailable or mismatched resources, and does not select new defaults', () => {
  const items = [resource('keep', 'gene'), resource('removed', 'gene', { available: false }),
    resource('other-build', 'gene', { assembly: 'GRCh37' }), resource('new-default', 'interval')];
  assert.deepEqual(reconcileResourceSelection(items, ['keep', 'removed', 'other-build'], false, 'GRCh38'), ['keep']);
  assert.deepEqual(reconcileResourceSelection(items, [], false, 'GRCh38'), []);
  assert.deepEqual(reconcileResourceSelection(items, [], true, 'GRCh38'), ['keep', 'new-default']);
});

test('switching assemblies selects only matching defaults and never carries cross-assembly evidence', () => {
  const items = [resource('gene38', 'gene'), resource('gene37', 'gene', { assembly: 'GRCh37' }),
    resource('chm13', 'gene', { assembly: 'T2T-CHM13v2.0' }),
    resource('missing37', 'gene', { assembly: 'GRCh37', available: false })];
  assert.deepEqual(reconcileResourceSelection(items, ['gene38'], true, 'GRCh37'), ['gene37']);
  assert.deepEqual(reconcileResourceSelection(items, ['gene37'], true, 'T2T-CHM13v2.0'), ['chm13']);
  assert.deepEqual(reconcileResourceSelection(items, ['gene38', 'gene37'], false, 'GRCh37'), ['gene37']);
});

test('only explicitly identifier-based Independent resources are shared between builds', () => {
  const items = [resource('hgnc', 'lookup', { kind: 'lookup', assembly: 'Independent' }),
    resource('unsafe', 'interval', { assembly: 'Independent' }),
    resource('phylop38', 'conservation', { kind: 'score' })];
  assert.deepEqual(reconcileResourceSelection(items, [], true, 'GRCh37'), ['hgnc']);
  assert.deepEqual(reconcileResourceSelection(items, [], true, 'GRCh38'), ['hgnc', 'phylop38']);
  assert.deepEqual(groupAnnotationResources(items).find(group => group.key === 'lookup')?.resources.map(r => r.id), ['hgnc']);
});

test('resource versions distinguish provider releases from internal conversion generations', () => {
  const input = resource('1000g', 'known_sv', { release: 'freeze_V3-coordinate-v2' });
  assert.equal(resourceVersionLabel(input), 'freeze V3');
  assert.equal(input.release, 'freeze_V3-coordinate-v2', 'the pinned generation must not be mutated');
  assert.equal(resourceVersionLabel(resource('ccre', 'regulatory', { release: 'ENCSR800VNX-ENCFF420VPZ-coordinate-v2' })), 'ENCSR800VNX / ENCFF420VPZ');
  assert.equal(resourceVersionLabel(resource('1000g', 'known_sv', { assembly: 'GRCh37', release: 'freeze_V3-coordinate-v2-lifted-to-GRCh37' })), 'freeze V3 (LiftOver to GRCh37)');
  assert.equal(resourceVersionLabel(resource('custom', 'interval', { release: 'v50', displayRelease: 'Provider release 50' })), 'Provider release 50');
  assert.equal(resourceVersionLabel(resource('custom', 'interval', { release: 'custom-coordinate-v2-unrelated' })), 'custom-coordinate-v2-unrelated');
  assert.equal(resourceVersionLabel(resource('missing', 'interval')), 'Version not recorded');
});

test('single-site associations and reference background remain scientifically distinct', () => {
  const groups = groupAnnotationResources([resource('gwas_catalog', 'gwas'), resource('dbnsfp', 'site_context')]);
  assert.equal(groups.find(g => g.key === 'gwas')?.label, 'Single-site Associations');
  assert.equal(groups.find(g => g.key === 'site_context')?.label, 'Single-site Background');
  assert.ok(groups.find(g => g.key === 'site_context')?.description.includes('not sample SNV calls'));
});

test('download publication fails closed for unknown licences and unverified sources', () => {
  for (const license of [undefined, null, 'public data', { name: 'unknown' }, { redistribution: 'prohibited' }]) {
    assert.equal(resourceDistribution(resource('private', 'interval', { license, downloadUrl: '/downloads/private' })), false);
  }
  assert.equal(resourceDistribution(resource('public', 'interval', { license: { redistribution: 'allowed' }, sourceIdentityVerified: true })), true);
  assert.equal(resourceDistribution(resource('unreviewed', 'interval', { license: { redistribution: 'allowed' } })), false);
  assert.equal(resourceDistribution(resource('unsafe', 'interval', { license: { redistribution: 'allowed' }, sourceIdentityVerified: false })), false);
});

test('source links distinguish public data from restricted branches without granting download permission', () => {
  const publicSource = resource('gnomad_sv', 'known_sv', { sourceUrl: 'https://gnomad.broadinstitute.org/', license: { redistribution: 'unknown' } });
  assert.equal(resourceSourceLabel(publicSource), 'Public source');
  assert.equal(resourceDistribution(publicSource), false);
  assert.equal(resourceSourceLabel(resource('dbnsfp', 'site_context')), 'Academic branch');
  assert.equal(resourceSourceLabel(resource('private', 'interval', { license: { redistribution: 'local-only' } })), 'Provider source');
});
