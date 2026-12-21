import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const reportPath = new URL('../../tools/result_export/report.js', import.meta.url);
const publishedReportPath = new URL('./fixtures/cn405-2000/assets/report.js', import.meta.url);
const source = readFileSync(reportPath, 'utf8');

test('published example uses the current report renderer', () => {
  assert.equal(readFileSync(publishedReportPath, 'utf8'), source);
});

test('static report script can be evaluated without a browser document', () => {
  const module = { exports: {} as Record<string, unknown> };
  assert.doesNotThrow(() => vm.runInNewContext(source, { module }));
});

test('saved example manifest omits expired task identifiers only for static examples', () => {
  const module = { exports: {} as Record<string, unknown> };
  vm.runInNewContext(source, { module });
  const publicManifest = module.exports.publicManifest as (manifest: Record<string, unknown>) => Record<string, unknown>;
  const example = publicManifest({ savedExample: true, taskId: 'expired', resultWriter: { taskId: 'expired', profile: 'server' } });
  assert.equal('taskId' in example, false);
  assert.equal('taskId' in (example.resultWriter as Record<string, unknown>), false);
  assert.equal((example.resultWriter as Record<string, unknown>).profile, 'server');

  const live = { savedExample: false, taskId: 'active' };
  assert.equal(publicManifest(live), live);
});

test('published example JSON does not expose the expired task ID', () => {
  const directory = new URL('./fixtures/cn405-2000/payload/', import.meta.url);
  for (const name of ['manifest.json', 'overview.json']) {
    const payload = JSON.parse(readFileSync(new URL(name, directory), 'utf8'));
    assert.equal(payload.taskId, undefined, `${name} should not carry a live-task identifier`);
  }

  const manifest = JSON.parse(readFileSync(new URL('manifest.json', directory), 'utf8'));
  assert.equal(manifest.analysisScope.description, 'A saved example with a fixed resource snapshot.');

  const html = readFileSync(new URL('./fixtures/cn405-2000/index.html', import.meta.url), 'utf8');
  assert.doesNotMatch(html, /03dc17bb-7100-478e-b522-b195abb2977f|A fixed 2,000-variant GRCh38 example/);
});


test('local distribution links to the hosted CN405 report', () => {
  const page = readFileSync(new URL('../public/examples/cn405-2000/index.html', import.meta.url), 'utf8');
  assert.ok(page.includes('href="https://pog.fudan.edu.cn/svlink/examples/cn405-2000/index.html"'));
});
