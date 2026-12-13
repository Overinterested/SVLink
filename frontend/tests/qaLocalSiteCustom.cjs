// Exercise a changed catalog without losing the original task's gene model.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { pathToFileURL } = require('node:url');
const home = process.env.SITE_HOME;
if (!home) throw new Error('Set SITE_HOME');
const site = process.env.SITE_URL;
if (!site) throw new Error('Set SITE_URL');
const state = path.join(home, 'browser-acceptance');
const output = process.env.CUSTOM_QA_OUTPUT || state;
fs.mkdirSync(output, { recursive: true });
const oldTask = fs.readFileSync(path.join(state, 'task-id.txt'), 'utf8').trim();
const demo = JSON.parse(fs.readFileSync(path.join(home, 'private-demo/deployment.json')));
const input = process.env.SITE_INPUT || demo.inputVcf;
const resume = process.env.VERIFY_CUSTOM === '1';

(async () => {
  const evidence = { status: 'RUNNING', oldTask, checks: [] };
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    const context = await browser.newContext({ acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(45000);
    let taskId;
    if (resume) {
      taskId = fs.readFileSync(path.join(state, 'custom-task-id.txt'), 'utf8').trim();
    } else {
      await page.goto(site + '/submit/annotate');
      await page.getByText('2 selected / 2 available', { exact: false }).waitFor();
      await page.locator('input[type=file]').setInputFiles(input);
      await page.getByText('Uploaded and ready for analysis', { exact: true }).waitFor();
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url().endsWith('/tasks/annotate') && r.request().method() === 'POST'),
        page.getByRole('button', { name: /Submit annotation task/ }).click(),
      ]);
      assert.equal(response.status(), 201, await response.text());
      taskId = (await response.json()).taskId;
      fs.writeFileSync(path.join(state, 'custom-task-id.txt'), taskId + '\n');
    }
    evidence.taskId = taskId;
    const api = site + '/api/v1/tasks/';
    for (let attempt = 0; attempt < 120; attempt++) {
      const task = await (await page.request.get(api + taskId)).json();
      if (task.status === 'COMPLETED') break;
      assert.ok(!['FAILED', 'CANCELLED', 'COMPLETED_WITH_ERRORS'].includes(task.status), JSON.stringify(task));
      assert.ok(attempt < 119, 'Task did not finish');
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    const variants = await (await page.request.get(api + taskId + '/variants?page=1&pageSize=100')).json();
    assert.equal(variants.total, 3);
    const positive = variants.items.find(row => row.id === 'POSITIVE_DEL');
    const negative = variants.items.find(row => row.id === 'NEGATIVE_DEL');
    for (const [resource, count] of [['my-enhancers', 1], ['my-genes', 4]]) {
      for (const [variant, expected] of [[positive, count], [negative, 0]]) {
        const result = await (await page.request.get(api + taskId + `/variants/by-key/${variant.variantKey}/reference-records?resource=${resource}&page=1&pageSize=100`)).json();
        assert.equal(result.total, expected, resource);
      }
    }
    for (const [id, source] of [[oldTask, 'private_gene'], [taskId, 'my-genes']]) {
      const response = await page.request.get(api + id + `/genes/PRIVATE_G1/locus?source=${source}&variantId=v000000001`);
      assert.ok(response.ok(), await response.text());
      for (const value of ['PRIVATE_T1', '250', '300']) assert.match(await response.text(), new RegExp(value));
    }
    evidence.checks.push('New catalog has correct positive/negative hits; old and new task gene models remain readable');
    const exported = await page.request.post(api + taskId + '/exports/stream', { data: {
      format: 'tsv', columns: ['id'], annotationColumns: [{ resourceId: 'my-enhancers', attribute: 'tissue' }],
    } });
    assert.ok(exported.ok(), await exported.text());
    const compressed = await exported.body();
    assert.match(zlib.gunzipSync(compressed).toString(), /synthetic_tissue/);
    fs.writeFileSync(path.join(output, resume ? 'custom-after-restart.tsv.gz' : 'custom.tsv.gz'), compressed);
    // Prepare a fresh archive for A after the catalog switch, rather than reusing A's old ZIP.
    const prepared = await page.request.post(api + oldTask + '/exports', { data: { format: 'html', filters: {} } });
    assert.equal(prepared.status(), 202, await prepared.text());
    const exportId = (await prepared.json()).exportId;
    let artifact;
    for (let attempt = 0; attempt < 120; attempt++) {
      artifact = await (await page.request.get(api + oldTask + '/exports/' + exportId)).json();
      if (['COMPLETED', 'FAILED', 'CANCELLED'].includes(artifact.status)) break;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    assert.equal(artifact.status, 'COMPLETED', JSON.stringify(artifact));
    const archive = await page.request.get(api + oldTask + '/exports/' + exportId + '/download');
    assert.ok(archive.ok(), await archive.text());
    fs.writeFileSync(path.join(output, resume ? 'old-task-after-restart.zip' : 'old-task-after-catalog-switch.zip'), await archive.body());
    const preparedCustom = await page.request.post(api + taskId + '/exports', { data: { format: 'html', filters: {} } });
    assert.equal(preparedCustom.status(), 202, await preparedCustom.text());
    const customExportId = (await preparedCustom.json()).exportId;
    let customArtifact;
    for (let attempt = 0; attempt < 120; attempt++) {
      customArtifact = await (await page.request.get(api + taskId + '/exports/' + customExportId)).json();
      if (['COMPLETED', 'FAILED', 'CANCELLED'].includes(customArtifact.status)) break;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    assert.equal(customArtifact.status, 'COMPLETED', JSON.stringify(customArtifact));
    const customArchive = await page.request.get(api + taskId + '/exports/' + customExportId + '/download');
    assert.ok(customArchive.ok(), await customArchive.text());
    const customZip = path.join(output, resume ? 'custom-report-after-restart.zip' : 'custom-report.zip');
    fs.writeFileSync(customZip, await customArchive.body());
    const portable = path.join(output, resume ? 'custom-portable-after-restart' : 'custom-portable');
    fs.mkdirSync(portable, { recursive: true });
    execFileSync('unzip', ['-oq', customZip, '-d', portable]);
    const offlineContext = await browser.newContext({ offline: true });
    try {
      const offline = await offlineContext.newPage();
      const errors = [];
      offline.on('pageerror', error => errors.push(error.message));
      await offline.goto(pathToFileURL(path.join(portable, 'index.html')).href);
      await offline.locator('[data-view="variants"]').click();
      const row = offline.locator('#variantTable tbody tr').filter({ has: offline.getByRole('button', { name: 'POSITIVE_DEL', exact: true }) });
      await row.getByRole('button', { name: 'PRIVATE_ENHANCER', exact: true }).click();
      await offline.locator('#modal').getByRole('img', { name: 'Input SV and selected reference record overlap' }).waitFor();
      assert.match(await offline.locator('#modal').innerText(), /61\s*bp/);
      await offline.locator('#modal').getByRole('button', { name: 'Close dialog', exact: true }).click();
      await row.getByRole('button', { name: 'PRIVATE_GENE', exact: true }).click();
      await offline.locator('#locus svg').waitFor();
      assert.match(await offline.locator('#locus').textContent(), /PRIVATE_T1/);
      assert.deepEqual(errors, []);
      await offline.screenshot({ path: path.join(output, resume ? 'custom-offline-after-restart.png' : 'custom-offline.png') });
    } finally { await offlineContext.close(); }
    evidence.checks.push('Custom streamed attributes, fresh historical HTML and new-task HTML with offline interval/gene models succeed');
    await page.goto(site + '/summary/' + taskId);
    await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
    await page.getByRole('button', { name: /Export 3 matching SVs$/ }).waitFor();
    await page.screenshot({ path: path.join(output, resume ? 'custom-after-restart.png' : 'custom-catalog.png'), fullPage: true });
    evidence.status = 'PASSED';
  } catch (error) { evidence.status = 'FAILED'; evidence.error = String(error.stack || error); throw error; }
  finally {
    fs.writeFileSync(path.join(output, resume ? 'custom-restart-validation.json' : 'custom-validation.json'), JSON.stringify(evidence, null, 2));
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
