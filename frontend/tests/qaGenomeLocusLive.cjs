const { chromium, webkit } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '../..');
const config = JSON.parse(fs.readFileSync(path.join(root, 'data/performance/svlink-20261021/http-server-v2/benchmark-server.json'), 'utf8'));
const output = path.join(root, 'data/results/svlink-reference-pair-20261021/frontend-live-qa');
fs.mkdirSync(output, { recursive: true });

(async () => {
  const checks = [];
  for (const [engineName, engine, width] of [['chromium', chromium, 1440], ['webkit', webkit, 390]]) {
    const browser = await engine.launch(engineName === 'chromium' && process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {});
    try {
      const page = await browser.newPage({ viewport: { width, height: 950 }, reducedMotion: 'reduce' });
      page.setDefaultTimeout(30000);
      const errors = [], loci = [], statuses = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.route('**/fonts.googleapis.com/**', route => route.abort());
      await page.route('**/svlink/api/v1/**', async route => {
        const incoming = new URL(route.request().url());
        const prefix = `/svlink/api/v1/tasks/${config.taskId}`;
        if (!incoming.pathname.startsWith(prefix)) return route.abort();
        const url = config.baseUrl + incoming.pathname.slice(prefix.length) + incoming.search;
        const response = await route.fetch({ url, headers: { ...route.request().headers(), 'X-Task-Token': config.token }, timeout: 30000 });
        statuses.push(response.status());
        if (incoming.pathname.endsWith('/genome-locus')) loci.push(await response.json());
        await route.fulfill({ response });
      });
      await page.goto(`http://127.0.0.1:5191/summary/${config.taskId}`);
      await page.getByRole('heading', { name: 'Structural variant evidence' }).waitFor();
      await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
      if (await page.getByRole('tab', { name: 'Variant explorer', exact: true }).getAttribute('aria-selected') !== 'true') await page.getByRole('tab', { name: 'Variant explorer', exact: true }).press('Enter');
      const trigger = page.getByRole('button', { name: /^Open genome locus for / }).first();
      await trigger.waitFor().catch(async error => { console.error(engineName, await page.locator('body').innerText(), errors, statuses); throw error; });
      assert.equal(loci.length, 0);
      const variant = await trigger.getAttribute('aria-label');
      await trigger.click();
      const dialog = page.getByRole('dialog');
      await dialog.getByRole('img', { name: 'Genome locus annotation tracks' }).waitFor();
      await page.waitForFunction(() => !document.querySelector('.ant-modal').className.includes('ant-zoom-'));
      assert.equal(loci.length, 1);
      const first = loci[0];
      assert.equal(first.scope, 'task_retained_matches');
      assert.ok(first.total > 0);
      assert.ok(first.tracks.reduce((sum, track) => sum + track.intervals.length, 0) <= 100);
      const combo = dialog.getByRole('combobox', { name: 'Genome locus resource' });
      await combo.locator('xpath=ancestor::*[contains(@class,"ant-select-selector")]').click();
      await combo.fill('ENCODE');
      const filtered = page.waitForResponse(response => response.url().includes('/genome-locus?') && new URL(response.url()).searchParams.get('resource') === 'encode');
      await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({ hasText: /^ENCODE cCRE$/ }).click();
      await filtered;
      await page.waitForFunction(() => document.querySelector('.svlink-genome-locus .sdfa-locus-svg')?.textContent.includes('EH38E'));
      await dialog.locator('.ant-modal-title').click();
      await page.locator('.ant-select-dropdown:visible').waitFor({ state: 'hidden' });
      assert.ok(loci.at(-1).tracks.every(track => track.resourceId === 'encode'));
      const record = dialog.locator('svg rect[role="button"]').first();
      await record.focus();
      const recordId = loci.at(-1).tracks[0].intervals[0].recordId;
      await page.screenshot({ path: path.join(output, `${engineName}-${width}.png`) });
      await dialog.getByRole('button', { name: 'Open reference record' }).click();
      const detail = page.getByRole('dialog', { name: `Genome locus · ${recordId}`, exact: true });
      await detail.getByText('cCREClass', { exact: true }).waitFor();
      await detail.getByRole('img', { name: 'Input SV and selected reference record overlap' }).waitFor();
      assert.ok((await detail.innerText()).includes('POS anchor overlap: 1 bp'));
      await page.screenshot({ path: path.join(output, `${engineName}-${width}-reference-pair.png`) });
      assert.ok((await detail.innerText()).includes(recordId));
      assert.deepEqual(errors, []);
      assert.ok(statuses.every(status => status === 200));
      checks.push({ engine: engineName, width, scope: 'actual React + Spring HTTP + CN405 SQLite', variant, intervalRecords: first.total, sourceTrack: 'encode', recordId, lazyBeforeClick: true, intervalLimit: 100, details: 'cCREClass', status: 'PASSED' });
      await page.close();
    } finally { await browser.close(); }
  }
  fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(checks, null, 2));
  console.log(JSON.stringify(checks, null, 2));
})().catch(error => { console.error(error.message); process.exitCode = 1; });
