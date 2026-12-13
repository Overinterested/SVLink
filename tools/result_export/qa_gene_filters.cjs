const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const { gunzipSync } = require('node:zlib');
const { chromium } = require('playwright');

async function verifyExample(page, url) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(url);
  await page.getByRole('button', { name: 'Variant explorer', exact: true }).click();
  await page.locator('#matching').getByText('of 2,000 matching SVs').waitFor();

  await page.getByRole('textbox', { name: 'Search SV ID', exact: true }).fill('DEL00325SUR');
  const row = page.locator('#variantTable tbody tr').filter({ hasText: 'DEL00325SUR' });
  const gene = row.getByRole('button', { name: 'LINC01342', exact: true });
  await gene.waitFor();
  assert.equal(await gene.count(), 1);
  assert.equal(await row.getByRole('button', { name: 'LOC124903820', exact: true }).count(), 1);
  const modal = page.locator('#modal');
  await row.getByRole('button', { name: 'DEL00325SUR', exact: true }).click();
  assert.equal(await modal.getByRole('button', { name: 'LINC01342', exact: true }).count(), 1);
  await page.keyboard.press('Escape');
  await modal.waitFor({ state: 'hidden' });
  for (const [source, id] of [['GENCODE', 'ENSG00000223823'], ['RefSeq', 'LINC01342']]) {
    await gene.click();
    await modal.getByRole('button', { name: source + ' · ' + id, exact: true }).click();
    await modal.getByText(id, { exact: true }).first().waitFor();
    assert.equal(await modal.locator('#locusSource').inputValue(), source);
    await modal.locator('#locus svg').waitFor();
    await page.keyboard.press('Escape');
    await modal.waitFor({ state: 'hidden' });
  }

  await page.getByRole('button', { name: 'Reset filters', exact: true }).click();
  const selector = page.getByLabel('Gene evidence', { exact: true });
  for (const [kind, count] of [['protein_coding', 934], ['open_targets_disease', 328]]) {
    await selector.selectOption(kind);
    await page.locator('#matching').getByText('of ' + count + ' matching SVs').waitFor();
  }
  await page.locator('#geneFilterNote').getByText(/Open Targets 26\.09/).waitFor();
  const requests = [];
  const api = 'https://api.platform.opentargets.org/api/v4/graphql';
  page.on('request', request => {
    if (request.url() === api) requests.push(request.postDataJSON().variables);
  });
  if (!process.env.LIVE_OPEN_TARGETS) await page.route(api, async route => {
    if (requests.length === 1) return route.abort('failed');
    const id = requests.length === 2 ? 'ENSG00000222222' : 'ENSG00000142609';
    await route.fulfill({ json: { data: { target: { id, approvedName: 'Mock CFAP74', associatedDiseases: { count: 0, rows: [] } } } } });
  });
  const search = page.getByRole('textbox', { name: 'Search SV ID', exact: true });
  await search.fill('DEL00526SUR');
  await page.locator('#variantTable tbody tr').filter({ hasText: 'DEL00526SUR' })
    .getByRole('button', { name: 'CFAP74', exact: true }).click();
  await modal.getByRole('button', { name: 'RefSeq · CFAP74', exact: true }).click();
  const button = modal.getByRole('button', { name: 'Load OpenTargets evidence', exact: true });
  await button.waitFor();
  assert.equal(await button.isEnabled(), true);
  assert.equal(requests.length, 0);
  assert.match(await modal.locator('#openTargets').getAttribute('href'), /ENSG00000142609$/);
  await button.click();
  if (!process.env.LIVE_OPEN_TARGETS) {
    await modal.locator('#openTargetsStatus').getByText(/UNAVAILABLE/).waitFor();
    await button.click();
    await modal.locator('#openTargetsStatus').getByText(/No exact target returned/).waitFor();
    await button.click();
  }
  await modal.locator('#openTargetsBody').getByText('ENSG00000142609', { exact: true }).waitFor();
  assert.deepEqual(requests, Array.from({ length: process.env.LIVE_OPEN_TARGETS ? 1 : 3 }, () => ({ id: 'ENSG00000142609' })));
  await page.keyboard.press('Escape');
  await search.clear();
  await page.locator('#matching').getByText('of 328 matching SVs').waitFor();

  await page.getByRole('button', { name: 'Export TSV.gz', exact: true }).click();
  await page.locator('#annotationExportResource').selectOption('clingen_gene');
  await page.locator('#annotationExportAttributes [data-attribute="ID"]').check();
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: 'Download TSV.gz', exact: true }).click(),
  ]);
  const lines = gunzipSync(await fs.readFile(await download.path())).toString('utf8').trimEnd().split('\n');
  assert.equal(lines.length, 329);

  await page.keyboard.press('Escape');
  await page.locator('#annotationExportDialog').waitFor({ state: 'hidden' });
  await page.getByRole('button', { name: 'Reset filters', exact: true }).click();
  await page.locator('#matching').getByText('of 2,000 matching SVs').waitFor();
  assert.deepEqual(errors, []);
}

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_EXECUTABLE || undefined,
    headless: true,
  });
  try {
    for (const url of process.argv.slice(2)) {
      const page = await browser.newPage({ acceptDownloads: true });
      await verifyExample(page, url);
      console.log('PASS ' + url + ' · grouped IDs, both locus models, Open Targets gene evidence and filtered download');
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
