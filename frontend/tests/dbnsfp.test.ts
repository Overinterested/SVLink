import assert from 'node:assert/strict';
import test from 'node:test';
import { registerHooks } from 'node:module';
registerHooks({ resolve(specifier, context, nextResolve) {
  if (context.parentURL?.includes('/frontend/src/') && specifier.startsWith('.') && !/\.[a-z]+$/i.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { default: api } = await import('../src/services/api.ts');
const { dbnsfpService, histogramBins, finiteDisplay, recordPageProgress } = await import('../src/services/dbnsfpService.ts');

test('histograms preserve signed boundaries and empty bins; malformed numerical metadata is rejected', () => {
  const base = { field: 'CADD_raw', numericSource: 'ecc_projection', sourceRecords: 5, scoredRecords: 4, finiteElements: 4 };
  const expected = [{ lower: -2, upper: 0, count: 0 }, { lower: 0, upper: 3, count: 4 }];
  assert.deepEqual(histogramBins({ ...base, bins: [0, 4], edges: [-2, 0, 3] }), expected);
  assert.deepEqual(histogramBins({ ...base, bins: expected }), expected);
  const openBins = [{ lower: null, upper: -2, count: 1 }, ...expected, { lower: 3, upper: null, count: 2 }];
  assert.deepEqual(histogramBins({ ...base, bins: openBins }), openBins);
  assert.deepEqual(histogramBins({ ...base, bins: [4], edges: [0] }), []);
  assert.deepEqual(histogramBins({ ...base, bins: [{ lower: 2, upper: 1, count: 4 }] }), []);
  assert.deepEqual(histogramBins({ ...base, bins: [Infinity], edges: [0, 1] }), []);
  assert.equal(finiteDisplay(0), '0'); assert.equal(finiteDisplay(-2), '-2');
  assert.equal(finiteDisplay(null), 'Not available'); assert.equal(finiteDisplay(NaN), 'Not available');
});

test('source preview preserves duplicate occurrences and cursor identity without requesting the whole region', async () => {
  const requests: any[] = [];
  const items = [11, 12].map((ordinal) => ({ ordinal, chrom: '1', pos: 50, ref: 'G', alt: 'A', values: { CADD_raw: [0, -1] } }));
  api.defaults.adapter = async (config) => {
    requests.push(config);
    return { data: { status: 'READY', generation: 'generation-A', items, hasMore: true, nextCursor: 'generation-A:12', sourceRecords: 1000, uniqueSites: 900 }, status: 200, statusText: 'OK', headers: {}, config };
  };
  const controller = new AbortController();
  const page = await dbnsfpService.records('task', 'input:42', ['CADD_raw'], undefined, controller.signal);
  assert.deepEqual(page.items.map((row) => row.ordinal), [11, 12]); assert.equal(page.sourceRecords, 1000); assert.equal(page.uniqueSites, 900);
  await dbnsfpService.records('task', 'input:42', ['CADD_raw'], page.nextCursor, controller.signal);
  assert.equal(requests.length, 2); assert.equal(requests[0].params.pageSize, 50);
  assert.equal(requests[1].params.cursor, 'generation-A:12'); assert.equal(requests[1].signal, controller.signal);
  controller.abort();
  await assert.rejects(dbnsfpService.records('task', 'input:43', ['CADD_raw'], undefined, controller.signal), /canceled/i);
  assert.equal(requests.length, 2);
});


test('remaining record count follows actual byte-limited pages and stays correct when revisiting a page', () => {
  const first = recordPageProgress(80, 0, 17);
  assert.deepEqual(first, { viewedRecords: 17, remainingRecords: 63 });
  const second = recordPageProgress(80, first.viewedRecords, 9);
  assert.deepEqual(second, { viewedRecords: 26, remainingRecords: 54 });
  const third = recordPageProgress(80, second.viewedRecords, 50);
  assert.deepEqual(third, { viewedRecords: 76, remainingRecords: 4 });
  assert.deepEqual(recordPageProgress(80, first.viewedRecords, 9), second);
  assert.equal(recordPageProgress(80, third.viewedRecords, 4).remainingRecords, 0);
  assert.equal(recordPageProgress(0, 0, 0).remainingRecords, 0);
});
