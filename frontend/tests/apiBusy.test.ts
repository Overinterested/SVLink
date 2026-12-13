import assert from 'node:assert/strict';
import test from 'node:test';
import { registerHooks } from 'node:module';
import { AxiosError } from 'axios';

registerHooks({ resolve(specifier, context, nextResolve) {
  if (context.parentURL?.includes('/frontend/src/') && specifier.startsWith('.') && !/\.[a-z]+$/i.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { default: api } = await import('../src/services/api.ts');

test('busy GET retry is bounded, respects cancellation and never repeats POST', async () => {
  let calls = 0;
  api.defaults.adapter = async config => {
    calls++;
    throw new AxiosError('busy', 'ERR_BAD_RESPONSE', config, null, { status: 429, statusText: 'Too many requests', headers: { 'retry-after': '0' }, config, data: {} });
  };
  await assert.rejects(api.get('/resources/annotation'), /server is busy/);
  assert.equal(calls, 3);
  calls = 0;
  await assert.rejects(api.post('/tasks/annotate', {}), /server is busy/);
  assert.equal(calls, 1);
  calls = 0;
  const controller = new AbortController();
  const request = api.get('/resources/annotation', { signal: controller.signal });
  setTimeout(() => controller.abort(), 5);
  await assert.rejects(request, error => error instanceof Error && error.name === 'CanceledError');
  assert.ok(calls <= 2);
});


test('Retry-After seconds and HTTP dates are not shortened by the client', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  for (const [header, before, after] of [['30', 29000, 1200], [new Date(Date.now() + 30000).toUTCString(), 28000, 2200]] as const) {
    let calls = 0;
    api.defaults.adapter = async config => {
      if (++calls === 1) throw new AxiosError('busy', 'ERR_BAD_RESPONSE', config, null, { status: 429, statusText: 'Too many requests', headers: { 'retry-after': header }, config, data: {} });
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config };
    };
    const pending = api.get('/resources/annotation');
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls, 1);
    t.mock.timers.tick(before);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls, 1, 'must not retry earlier than the advertised server delay');
    t.mock.timers.tick(after);
    await pending;
    assert.equal(calls, 2);
  }
});
