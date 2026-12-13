import assert from 'node:assert/strict';
import test from 'node:test';
import { showConservation } from '../src/utils/conservationVisibility.ts';

test('unselected conservation resources do not create a results tab', () => {
  assert.equal(showConservation(null, [{ id: 'phylop' }], []), false);
  assert.equal(showConservation(null, [], [{ id: 'phylop', selected: false, status: 'NOT_SELECTED' }]), false);
  assert.equal(showConservation(null, [], [{ id: 'not_phylop', status: 'SUCCEEDED' }]), false);
});

test('selected tracks keep their tab even when failed, pending or without coverage', () => {
  for (const status of ['FAILED', 'RUNNING', 'UNAVAILABLE', 'SUCCEEDED']) {
    assert.equal(showConservation(null, [], [{ id: 'phastcons', status }]), true);
  }
  assert.equal(showConservation(null, [{ id: 'private', evidenceFamily: 'conservation' }], [{ id: 'private', status: 'FAILED' }]), true);
  assert.equal(showConservation({ specializedResources: [{ id: 'private', kind: 'CONSERVATION_SCORE', status: 'SUCCEEDED' }] }, [], []), true);
  assert.equal(showConservation({ conservationSummary: { phylop: { scoredVariants: 0 } } }, [], []), true);
});

test('explicitly unselected tracks override stale legacy summaries', () => {
  assert.equal(showConservation({ conservationSummary: { phylop: {} } }, [], [{ id: 'phylop', status: 'NOT_SELECTED' }]), false);
});
