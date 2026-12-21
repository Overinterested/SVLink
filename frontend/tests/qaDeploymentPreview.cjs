const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const site = process.env.SITE_URL || 'http://127.0.0.1:5200/svlink';
const output = process.env.QA_OUTPUT;
if (!output) throw new Error('Set QA_OUTPUT to an output directory');
fs.mkdirSync(output, { recursive: true });

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const config = await (await page.request.get(site + '/api/v1/system/config')).json();
    assert.deepEqual([config.retentionDays, config.exportRetentionHours], [15, 2]);
    await page.goto(site + '/help#help-limits');
    await page.getByText('1 million rows; 2 GiB uncompressed; 900 seconds', { exact: true }).waitFor();
    await page.getByText('Less than 500 MB', { exact: true }).waitFor();
    await page.getByText('15 days', { exact: true }).waitFor();
    await page.getByText('1 Mb', { exact: true }).waitFor();
    await page.getByText('2 hours', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'help-limits.png'), fullPage: true });
    await page.goto(site + '/submit/annotate');
    await page.getByText(/Results expire after 15 days/).waitFor();
    assert.equal((await page.request.post(site + '/api/v1/tasks/annotate')).status(), 405);

    const catalog = await (await page.request.get(site + '/api/v1/resources/annotation')).json();
    const published = catalog.filter(item => item.downloadUrl);
    assert.equal(published.length, 11);
    const expected = new Map(published.map(item => [new URL(item.downloadUrl, site).href, item.downloadSha256]));
    await page.goto(site + '/help#help-resources');
    const list = page.getByLabel('Installed reference resources', { exact: true });
    const filter = list.getByRole('checkbox', { name: 'Downloads only (11)', exact: true });
    await filter.waitFor();
    await filter.check();
    const downloads = list.getByRole('link', { name: 'Download SVLink Format', exact: true });
    const urls = () => downloads.evaluateAll(links => links.map(link => link.href));
    await downloads.first().waitFor();
    const first = await urls();
    assert.equal(first.length, 10);
    await downloads.first().scrollIntoViewIfNeeded();
    const box = await downloads.first().boundingBox();
    assert.ok(box.x >= 0 && box.x + box.width <= 1440);
    await page.screenshot({ path: path.join(output, 'help-downloads.png'), fullPage: true });
    const [download] = await Promise.all([page.waitForEvent('download'), downloads.first().click()]);
    const file = await download.path();
    assert.match(download.suggestedFilename(), /\.tar\.gz$/);
    const sha256 = createHash('sha256').update(fs.readFileSync(file)).digest('hex');
    assert.equal(sha256, expected.get(first[0]));
    await list.getByTitle('2', { exact: true }).click();
    assert.deepEqual(new Set([...first, ...await urls()]), new Set(expected.keys()));
    for (const [url, checksum] of expected) {
      const response = await page.request.get(url);
      assert.ok(response.ok(), url);
      assert.equal(createHash('sha256').update(await response.body()).digest('hex'), checksum, url);
      await response.dispose();
    }

    await filter.uncheck();
    await list.getByTitle(String(Math.ceil(catalog.length / 10)), { exact: true }).click();
    const dbnsfp = list.getByRole('row').filter({ hasText: 'dbNSFP reference background' });
    assert.equal(await dbnsfp.count(), 2);
    assert.equal(await dbnsfp.getByText('License required. Obtain from the official source.', { exact: true }).count(), 2);
    assert.equal(await dbnsfp.getByRole('link', { name: 'Official source', exact: true }).count(), 2);
    assert.equal(await dbnsfp.getByRole('link', { name: 'Download SVLink Format', exact: true }).count(), 0);
    await page.setViewportSize({ width: 390, height: 844 });
    await filter.check();
    await downloads.first().scrollIntoViewIfNeeded();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.screenshot({ path: path.join(output, 'help-downloads-mobile.png'), fullPage: true });
    assert.deepEqual(errors, []);
    const result = { status: 'PASSED', site, retentionDays: 15, exportRetentionHours: 2,
      verifiedDownloads: expected.size, browserDownloadSha256: sha256, restrictedDbnsfpRows: 2 };
    fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(result);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
