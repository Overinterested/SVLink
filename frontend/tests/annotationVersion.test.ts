import assert from 'node:assert/strict';
import test from 'node:test';
import { annotationResourceVersion } from '../src/utils/annotationVersion.ts';

test('detail release is shown for both direct and association-table records', () => {
  assert.equal(annotationResourceVersion({ release: 'v4.1' }), 'v4.1');
  assert.equal(annotationResourceVersion({ release: 'v4.1' }, { release: 'v3' }), 'v4.1');
  assert.equal(annotationResourceVersion({ resourceVersion: '  ', release: 'v4.1' }), 'v4.1');
  assert.equal(annotationResourceVersion({}, { version: 'snapshot' }), 'snapshot');
  assert.equal(annotationResourceVersion({}), null);
});
