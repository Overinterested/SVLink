// Actual website acceptance with locally generated private reference fixtures.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { pathToFileURL } = require('node:url');
const site = process.env.SITE_URL || 'http://127.0.0.1:5176/svlink';
const home = process.env.SITE_HOME;
if (!home) throw new Error('Set SITE_HOME to the isolated deployment data directory');
const demo = JSON.parse(fs.readFileSync(path.join(home, 'private-demo/deployment.json')));
const hostFixture = (name) => path.join(home, 'private-demo', 'sources', path.basename(demo[name]));
const bed = process.env.SITE_BED === '1';
const output = path.join(home, bed ? 'browser-bed-acceptance' : 'browser-acceptance');
fs.mkdirSync(output, { recursive: true });

async function submitInput(page, input) {
  await page.goto(site + '/submit/annotate');
  await page.getByText('7 of 7 resources selected for GRCh38', { exact: true }).waitFor();
  const [uploaded] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith('/files/upload') && response.request().method() === 'POST'),
    page.locator('input[type=file]').setInputFiles(input),
  ]);
  assert.equal(uploaded.status(), 201, await uploaded.text());
  await page.getByText('Uploaded and ready for analysis', { exact: true }).waitFor();
  const [submitted] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith('/tasks/annotate') && response.request().method() === 'POST'),
    page.getByRole('button', { name: /Submit annotation task/ }).click(),
  ]);
  assert.equal(submitted.status(), 201, await submitted.text());
  const { taskId } = await submitted.json();
  const api = `${site}/api/v1/tasks/${taskId}`;
  let finished;
  for (let attempt = 0; attempt < 180; attempt++) {
    const response = await page.request.get(api);
    assert.ok(response.ok());
    finished = await response.json();
    if (['COMPLETED', 'COMPLETED_WITH_ERRORS', 'FAILED', 'CANCELLED'].includes(finished.status)) break;
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  assert.equal(finished.status, 'COMPLETED', JSON.stringify(finished));
  return { taskId, api, finished };
}

(async () => {
  const evidence = { status: 'RUNNING', site, inputFormat: bed ? 'BED' : 'VCF', checks: [], errors: [], requests: [] };
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  let page;
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
    page = await context.newPage();
    page.setDefaultTimeout(45000);
    page.on('pageerror', error => evidence.errors.push(error.message));
    page.on('response', response => {
      if (response.url().includes('/api/v1/')) evidence.requests.push({ path: new URL(response.url()).pathname, status: response.status() });
    });
    const { taskId, api, finished } = await submitInput(page, process.env.SITE_INPUT || hostFixture(bed ? 'inputBed' : 'inputVcf'));
    evidence.taskId = taskId;
    await context.storageState({ path: path.join(output, 'browser-state.json') });
    fs.writeFileSync(path.join(output, 'task-id.txt'), taskId + '\n');
    evidence.checks.push(`Browser ${evidence.inputFormat} upload and submission completed against seven private resources`);
    const variants = await (await page.request.get(api + '/variants?page=1&pageSize=100')).json();
    const summary = await (await page.request.get(api + '/summary')).json();
    const annotated = await (await page.request.get(api + '/variants?page=1&pageSize=100&annotatedOnly=true')).json();
    assert.equal(variants.total, 3);
    assert.equal(summary.totalVariants, 3);
    assert.equal(annotated.total, 2);
    evidence.summary = summary;
    const positive = variants.items.find(item => item.id === 'POSITIVE_DEL');
    const negative = variants.items.find(item => item.id === 'NEGATIVE_DEL');
    assert.ok(positive && negative);
    if (bed) {
      const config = await (await page.request.get(site + '/api/v1/system/config')).json();
      assert.equal(config.retentionDays, 15);
      assert.equal(config.exportRetentionHours, 2);
      assert.equal(Date.parse(finished.expiresAt) - Date.parse(finished.completedAt), 15 * 86400000);
      assert.deepEqual([positive.start, positive.end, positive.length, positive.type], [120, 180, 61, 'UNKNOWN']);
      assert.ok(positive.af == null);
      assert.deepEqual([negative.start, negative.end, negative.length], [10000, 10060, 61]);
      evidence.checks.push('BED [119,180) becomes 120–180 inclusive (61 bp), untyped, without input AF; new task expiry is 15 days');
    }
    const resources = ['gene', 'interval', 'known_sv', 'clinical', 'regulatory', 'point', 'conservation'];
    const expectedCounts = [4, 1, 2, 1, 1, 1, 2];
    evidence.matches = {};
    for (const [index, name] of resources.entries()) {
      const suffix = `/variants/by-key/${positive.variantKey}/reference-records?resource=private_${name}&page=1&pageSize=100`;
      const response = await page.request.get(api + suffix);
      assert.ok(response.ok(), await response.text());
      const result = await response.json();
      assert.equal(result.total, expectedCounts[index], name);
      evidence.matches[name] = result;
      const zero = await (await page.request.get(api + suffix.replace(positive.variantKey, negative.variantKey))).json();
      assert.equal(zero.total, 0, name);
    }
    evidence.checks.push('All seven source families match their positive counts; all negative controls have zero matches');
    await page.goto(site + '/summary/' + taskId);
    await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
    const row = page.locator('tbody tr.ant-table-row').filter({ has: page.getByRole('button', { name: 'POSITIVE_DEL', exact: true }) });
    await row.getByRole('button', { name: 'PRIVATE_INTERVAL', exact: true }).click();
    const detail = page.getByRole('dialog').filter({ hasText: 'Genome locus · PRIVATE_INTERVAL' });
    await detail.getByRole('img', { name: 'Input SV and selected reference record overlap' }).waitFor();
    assert.match(await detail.innerText(), /61\s*bp/);
    await detail.screenshot({ path: path.join(output, 'interval-locus.png') });
    await detail.getByRole('button', { name: 'Close', exact: true }).click();
    evidence.checks.push('Lazy interval record dialog renders the expected 61 bp overlap');
    const gene = await page.request.get(api + '/genes/PRIVATE_G1/locus?source=private_gene&variantId=' + positive.variantKey);
    assert.ok(gene.ok(), await gene.text());
    evidence.geneLocus = await gene.json();
    const geneText = JSON.stringify(evidence.geneLocus);
    for (const term of ['PRIVATE_G1', 'PRIVATE_T1', '250', '300']) assert.ok(geneText.includes(term), term);
    evidence.checks.push('Gene locus API retrieves the complete model, including the distant second exon');
    await row.getByRole('button', { name: 'PRIVATE_GENE', exact: true }).click();
    const geneDialog = page.getByRole('dialog');
    await geneDialog.getByRole('button', { name: 'Fit gene + input', exact: true }).click();
    await geneDialog.getByText('PRIVATE_T1', { exact: true }).first().waitFor();
    await geneDialog.screenshot({ path: path.join(output, 'private-gene-locus.png') });
    await geneDialog.getByRole('button', { name: 'Close', exact: true }).click();
    evidence.checks.push('Browser gene dialog selects the actual private source and renders PRIVATE_T1');
    const exportResponse = await page.request.post(api + '/exports/stream', { data: {
      kind: 'variants', format: 'tsv', columns: ['id'], separator: ',', annotationColumns: [
        { resourceId: 'private_known_sv', attribute: 'ID' },
        { resourceId: 'private_known_sv', attribute: 'AF' },
        { resourceId: 'private_point', attribute: 'measurement' },
      ],
    }});
    assert.ok(exportResponse.ok(), await exportResponse.text());
    const compressed = await exportResponse.body();
    fs.writeFileSync(path.join(output, 'attributes.tsv.gz'), compressed);
    const rows = zlib.gunzipSync(compressed).toString('utf8').trimEnd().split('\n').map(line => line.split('\t'));
    assert.equal(rows.length, 4);
    assert.ok(rows.every(row => row.length === 4));
    const positiveRow = rows.find(row => row[0] === 'POSITIVE_DEL');
    assert.equal(positiveRow[2], '0.125,0.25');
    assert.equal(positiveRow[3], '1E-400');
    evidence.exportHeaders = rows[0];
    evidence.checks.push('Real streamed TSV.gz preserves ordered AF values and tiny source measurement text');
    await page.getByRole('button', { name: /Export 3 matching SVs$/ }).click();
    const exportDialog = page.getByRole('dialog', { name: 'Export annotation attributes', exact: true });
    await exportDialog.locator('.ant-spin-spinning').waitFor({ state: 'hidden' });
    await exportDialog.getByRole('button', { name: 'Select all columns', exact: true }).click();
    const downloadPromise = page.waitForEvent('download');
    await exportDialog.getByRole('button', { name: /Download TSV.gz/ }).click();
    const download = await downloadPromise;
    await download.saveAs(path.join(output, 'browser-all-attributes.tsv.gz'));
    const browserRows = zlib.gunzipSync(fs.readFileSync(path.join(output, 'browser-all-attributes.tsv.gz'))).toString('utf8').trimEnd().split('\n');
    assert.equal(browserRows.length, 4);
    await exportDialog.waitFor({ state: 'hidden' });
    const prepared = await page.request.post(api + '/exports', { data: { format: 'html', filters: {} } });
    assert.equal(prepared.status(), 202, await prepared.text());
    const exportId = (await prepared.json()).exportId;
    let artifact;
    for (let attempt = 0; attempt < 120; attempt++) {
      artifact = await (await page.request.get(api + '/exports/' + exportId)).json();
      if (['COMPLETED', 'FAILED', 'CANCELLED'].includes(artifact.status)) break;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    assert.equal(artifact.status, 'COMPLETED', JSON.stringify(artifact));
    if (bed) assert.equal(Date.parse(artifact.expiresAt) - Date.parse(artifact.completedAt), 2 * 3600000);
    const html = await page.request.get(api + '/exports/' + exportId + '/download');
    assert.ok(html.ok(), await html.text());
    const zip = await html.body();
    assert.equal(zip.subarray(0, 2).toString(), 'PK');
    fs.writeFileSync(path.join(output, 'report.zip'), zip);
    evidence.checks.push('Browser all-column TSV.gz and complete HTML archive downloads succeed');
    const portable = path.join(output, 'portable');
    fs.mkdirSync(portable, { recursive: true });
    execFileSync('unzip', ['-oq', path.join(output, 'report.zip'), '-d', portable]);
    const offlineContext = await browser.newContext({ offline: true });
    try {
      const offline = await offlineContext.newPage();
      const failures = [];
      offline.on('pageerror', error => failures.push(error.message));
      await offline.goto(pathToFileURL(path.join(portable, 'index.html')).href);
      await offline.locator('[data-view="variants"]').click();
      await offline.locator('#matching').getByText('3 matching SVs', { exact: false }).waitFor();
      const offlineRow = offline.locator('#variantTable tbody tr').filter({ has: offline.getByRole('button', { name: 'POSITIVE_DEL', exact: true }) });
      await offlineRow.getByRole('button', { name: 'PRIVATE_INTERVAL', exact: true }).click();
      await offline.locator('#modal').getByRole('img', { name: 'Input SV and selected reference record overlap' }).waitFor();
      assert.match(await offline.locator('#modal').innerText(), /61\s*bp/);
      await offline.locator('#modal').getByRole('button', { name: 'Close dialog', exact: true }).click();
      await offlineRow.getByRole('button', { name: 'PRIVATE_GENE', exact: true }).click();
      await offline.locator('#locus svg').waitFor();
      assert.match(await offline.locator('#locus').textContent(), /PRIVATE_T1/);
      await offline.screenshot({ path: path.join(output, 'offline-private-gene.png') });
      assert.deepEqual(failures, []);
      evidence.checks.push('Extracted HTML opens under file:// with network disabled, including reference overlap and private gene structure');
    } finally { await offlineContext.close(); }
    await page.screenshot({ path: path.join(output, 'variants-desktop.png'), fullPage: true });
    if (bed) {
      const boundary = await submitInput(page, hostFixture('boundaryBed'));
      evidence.boundaryTaskId = boundary.taskId;
      const cases = await (await page.request.get(boundary.api + '/variants?page=1&pageSize=100')).json();
      const overlaps = { POINT_HIT: 1, POINT_MISS: 1, LEFT_MISS: 0, LEFT_HIT: 1, RIGHT_HIT: 1, RIGHT_MISS: 0 };
      assert.equal(cases.total, 6);
      for (const variant of cases.items) {
        const references = `${boundary.api}/variants/by-key/${variant.variantKey}/reference-records`;
        const matches = async name => (await (await page.request.get(`${references}?resource=private_${name}`)).json()).total;
        assert.equal(await matches('interval'), overlaps[variant.id], variant.id);
        assert.equal(await matches('point'), variant.id === 'POINT_HIT' ? 1 : 0, variant.id);
      }
      evidence.checks.push('Six single-base BED cases verify both interval endpoints and an exact point hit');
    }
    await page.goto(site + '/help#help-deployment');
    await page.locator('.help-deployment-document h4').first().waitFor();
    assert.ok((await page.locator('.help-deployment-document').innerText()).includes('local_site.sh'));
    await page.screenshot({ path: path.join(output, 'help-english.png') });
    await page.locator('.help-language label').filter({ hasText: '中文' }).click();
    await page.locator('.help-deployment-document[lang="zh-CN"]').waitFor();
    assert.ok((await page.locator('.help-deployment-document').innerText()).includes('local_site.sh'));
    assert.equal(await page.locator('.help-deployment-downloads a[download]').count(), 4);
    await page.locator('.help-deployment-controls label').filter({ hasText: 'Docker' }).click();
    assert.equal(await page.getByRole('radio', { name: 'Docker', exact: true }).isChecked(), true);
    assert.ok((await page.locator('.help-deployment-document').innerText()).includes('compose.local.yml'));
    await page.setViewportSize({ width: 390, height: 844 });
    for (const table of await page.locator('.help-deployment-document table').all()) await table.scrollIntoViewIfNeeded();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.evaluate(() => scrollTo(0, 0));
    await page.screenshot({ path: path.join(output, 'help-chinese-mobile.png') });
    evidence.checks.push('Bilingual Conda/Docker overviews render with four complete-guide download links and contained mobile layout');
    assert.deepEqual(evidence.errors, []);
    assert.ok(evidence.requests.every(request => request.status < 400));
    evidence.status = 'PASSED';
  } catch (error) {
    evidence.status = 'FAILED'; evidence.error = String(error.stack || error);
    if (page) {
      evidence.pageText = (await page.locator('body').innerText()).slice(0, 18000);
      await page.screenshot({ path: path.join(output, 'failure.png') });
    }
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(evidence, null, 2));
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
