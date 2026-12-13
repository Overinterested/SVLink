const { test } = require('node:test');
const assert = require('node:assert/strict');
const { groupGeneLabels } = require('./report.js');

test('one display label retains every distinct underlying identifier', () => {
  assert.deepEqual(groupGeneLabels([
    { id: 'ENSG00000223823', symbol: 'LINC01342' },
    { id: 'LINC01342', symbol: 'LINC01342' },
    { id: 'LINC01342', symbol: 'LINC01342' },
    { id: 'LOC124903820', symbol: 'LOC124903820' },
  ]), [
    { symbol: 'LINC01342', ids: ['ENSG00000223823', 'LINC01342'] },
    { symbol: 'LOC124903820', ids: ['LOC124903820'] },
  ]);
});
