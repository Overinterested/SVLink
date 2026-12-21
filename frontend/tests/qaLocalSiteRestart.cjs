// Restart only the explicitly selected managed QA site, then read its existing task.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const root = path.resolve(__dirname, '../..');
const home = process.env.SITE_HOME;
if (!home) throw new Error('Set SITE_HOME to the managed QA deployment');
const site = process.env.SITE_URL || 'http://127.0.0.1:5176/svlink';
const output = path.join(home, 'browser-acceptance');
const taskId = fs.readFileSync(path.join(output, 'task-id.txt'), 'utf8').trim();
for (const action of ['stop', 'start', 'check']) {
  const log = execFileSync('bash', ['env/local_site.sh', action, '--home', home], { cwd: root, encoding: 'utf8' });
  fs.writeFileSync(path.join(output, 'restart-' + action + '.log'), log);
}
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  const evidence = { status: 'RUNNING', taskId, checks: [] };
  try {
    const context = await browser.newContext({ storageState: path.join(output, 'browser-state.json') });
    const api = site + '/api/v1/tasks/' + taskId;
    const task = await (await context.request.get(api)).json();
    assert.equal(task.status, 'COMPLETED');
    const variants = await (await context.request.get(api + '/variants?page=1&pageSize=100')).json();
    assert.equal(variants.total, 3);
    const gene = await context.request.get(api + '/genes/PRIVATE_G1/locus?source=private_gene&variantId=v000000001');
    assert.ok(gene.ok(), await gene.text());
    assert.match(await gene.text(), /PRIVATE_T1/);
    const page = await context.newPage();
    await page.goto(site + '/summary/' + taskId);
    await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
    await page.getByRole('button', { name: /Export 3 matching SVs$/ }).waitFor();
    await page.locator('.sdfa-toggle-label').filter({ hasText: 'Annotated SVs only' }).getByRole('switch').click();
    await page.getByRole('button', { name: /Export 2 matching SVs$/ }).waitFor();
    assert.equal(await page.locator('tbody tr.ant-table-row').count(), 2);
    const exported = await context.request.post(api + '/exports/stream', { data: {
      format: 'tsv', columns: ['id'], annotationColumns: [{ resourceId: 'private_known_sv', attribute: 'AF' }],
    } });
    assert.ok(exported.ok(), await exported.text());
    assert.match(require('node:zlib').gunzipSync(await exported.body()).toString(), /0\.125,0\.25/);
    evidence.checks = ['Existing task is COMPLETED after managed stop/start', 'Existing three variants and shared private gene model remain readable',
      'Annotated-only browser table and export count both change from three to two', 'TSV.gz remains correct after restart'];
    evidence.status = 'PASSED';
    await page.screenshot({ path: path.join(output, 'after-restart.png'), fullPage: true });
  } catch (error) { evidence.status = 'FAILED'; evidence.error = String(error.stack || error); throw error; }
  finally {
    fs.writeFileSync(path.join(output, 'restart-validation.json'), JSON.stringify(evidence, null, 2));
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
