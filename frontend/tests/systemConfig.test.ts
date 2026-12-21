import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';

registerHooks({ resolve(specifier, context, nextResolve) {
  if (context.parentURL?.includes('/frontend/src/') && specifier.startsWith('.') && !/\.[a-z]+$/i.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { default: api } = await import('../src/services/api.ts');
const { DEFAULT_SVLINK_CONFIG, getSystemConfig } = await import('../src/services/systemConfigService.ts');

test('a failed configuration request is retried and concurrent requests share the retry', async () => {
  let calls = 0;
  api.defaults.adapter = async (config) => {
    calls++;
    if (calls === 1) throw new Error('Temporary connection failure');
    return { data: { retentionDays: 3, maxInputRecords: 1234 }, status: 200, statusText: 'OK', headers: {}, config };
  };
  assert.deepEqual(await getSystemConfig(), DEFAULT_SVLINK_CONFIG);
  const [first, second] = await Promise.all([getSystemConfig(), getSystemConfig()]);
  assert.equal(calls, 2);
  assert.equal(first.retentionDays, 3);
  assert.equal(first.maxInputRecords, 1234);
  assert.deepEqual(first, second);
});

test('submission retention notice follows the server configuration', () => {
  const page = readFileSync(new URL('../src/pages/TaskSubmission.tsx', import.meta.url), 'utf8');
  assert.match(page, /Results expire after \{limits\.retentionDays\}/);
  assert.doesNotMatch(page, /Results expire after 7 days/);
});

test('offline configuration fallback keeps tasks for 15 days and prepared exports for 2 hours', () => {
  assert.equal(DEFAULT_SVLINK_CONFIG.retentionDays, 15);
  assert.equal(DEFAULT_SVLINK_CONFIG.exportRetentionHours, 2);
});
