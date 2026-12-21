const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const url = process.env.SVLINK_QA_URL || 'http://127.0.0.1:5174/svlink/summary/caf12344-a93c-4425-9fbc-8a310f614bf6';
const out = path.resolve(__dirname, '../../data/qa/known-svs-20261030');
fs.mkdirSync(out, { recursive: true });

(async () => {
  const results = [];
  for (const [name, engine] of [['chromium', chromium], ['webkit', webkit]]) {
    const browser = await engine.launch(name === 'chromium' && process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {});
    try {
      const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
      const errors = [], requests = [];
      page.on('pageerror', error => errors.push(error.message));
      page.on('request', request => { if (request.url().includes('/known-svs')) requests.push(request.url()); });
      await page.goto(url);
      const tab = page.getByRole('tab', { name: /^Known SVs/ });
      await tab.waitFor();
      const expected = Number((await tab.innerText()).split('·')[1].trim().replaceAll(',', ''));
      assert.ok(expected > 0, 'Use an annotated task with Known SV records');
      assert.equal(requests.length, 0, 'Known SV lists must load only on click');
      const responsePromise = page.waitForResponse(response => /\/known-svs\?/.test(response.url()));
      await tab.click();
      const response = await responsePromise;
      assert.equal(response.status(), 200);
      const data = await response.json();
      assert.equal(data.total, expected, 'Known SV tab and API count must agree');
      assert.equal(data.items.length, Math.min(data.pageSize, expected));
      const table = page.getByRole('tabpanel').filter({ hasText: 'Known structural variants' });
      await table.getByRole('button', { name: data.items[0].recordId, exact: true }).waitFor();
      await table.locator('.ant-spin-blur').waitFor({ state: 'hidden' });
      assert.equal(await table.locator('tbody tr.ant-table-row').count(), data.items.length);
      await page.screenshot({ path: path.join(out, `${name}-table.png`), fullPage: true });
      for (const item of data.items) {
        assert.ok(item.id && item.recordId && item.resource && item.variantCount > 0);
        const detailPromise = page.waitForResponse(response => response.url().includes('/known-svs/') && response.status() === 200);
        await table.getByRole('button', { name: item.recordId, exact: true }).click();
        const detail = await (await detailPromise).json();
        assert.equal(detail.id, item.id);
        assert.equal(detail.recordId, item.recordId);
        assert.ok(detail.variantIds.length > 0 && Object.keys(detail.attributes).length > 0);
        const dialog = page.getByRole('dialog');
        await dialog.getByText('DEL0001', { exact: true }).waitFor();
        assert.match(await dialog.innerText(), /Original resource attributes/);
        await dialog.getByRole('button', { name: 'Close', exact: true }).click();
      }
      await page.setViewportSize({ width: 390, height: 844 });
      await table.getByRole('button', { name: data.items[0].recordId, exact: true }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true, 'Wide tables must scroll within their container');
      await page.screenshot({ path: path.join(out, `${name}-mobile.png`), fullPage: true });
      assert.deepEqual(errors, []);
      results.push({ engine: name, status: 'PASSED', records: data.total, detailsChecked: data.items.length, lazyList: true, mobile: true });
    } finally { await browser.close(); }
  }
  fs.writeFileSync(path.join(out, 'validation.json'), JSON.stringify(results, null, 2) + '\n');
  console.log(JSON.stringify(results, null, 2));
})().catch(error => { console.error(error); process.exitCode = 1; });
