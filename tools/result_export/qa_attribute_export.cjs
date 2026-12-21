// Run against Vite. API fixtures exercise UI requests; Python/Java tests exercise real exports.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const assert = require('node:assert/strict');

(async () => {
  const root = path.resolve(__dirname, '../../data/results/cn405-priority-20261012-v1/annotation/export/data');
  const output = path.resolve(__dirname, '../../data/results/cn405-attribute-export-20261016/qa');
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    for (const viewport of [{ width: 1440, height: 1000 }, { width: 390, height: 844 }]) {
      const page = await browser.newPage({ viewport });
      let request;
      const errors = [];
      page.on('pageerror', (error) => errors.push(error.message));
      await page.route('**/svlink/api/v1/**', async (route) => {
        const url = new URL(route.request().url());
        const name = url.pathname.split('/').at(-1);
        let body = {};
        if (['overview', 'resources', 'manifest', 'resource-runs'].includes(name)) body = JSON.parse(fs.readFileSync(path.join(root, name + '.json'), 'utf8'));
        else if (name === 'variants') body = { items: [], total: 50000, page: 1, pageSize: 25 };
        else if (name === 'fields') body = [
          { resourceId: 'gnomad_sv', label: 'gnomAD', complete: true, attributes: ['ID', 'AF', 'AF_eas'] },
          { resourceId: 'clinvar', label: 'ClinVar SV', complete: true, attributes: ['ID', 'CLNSIG'] },
        ];
        else if (name === 'exports') { request = route.request().postDataJSON(); body = { exportId: 'fixture', status: 'COMPLETED', format: 'tsv.gz', sizeBytes: 200, downloadUrl: null }; }
        else body = { taskId: 'export-qa', status: 'COMPLETED' };
        await route.fulfill({ json: body });
      });
      await page.goto(process.env.EXPORT_QA_URL || 'http://127.0.0.1:5188/summary/export-qa');
      await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
      await page.getByRole('button', { name: /Export 50,000 matching SVs/ }).click();
      const dialog = page.getByRole('dialog');
      const select = async (label, option) => {
        const input = dialog.getByRole('combobox', { name: label, exact: true });
        if (await input.getAttribute('aria-expanded') !== 'true') await input.locator('xpath=ancestor::*[contains(@class,"ant-select-selector")]').click();
        await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({ hasText: new RegExp('^' + option + '$') }).click();
      };
      await select('Export annotation resource', 'gnomAD');
      await select('Export annotation attributes', 'ID');
      await select('Export annotation attributes', 'AF');
      await page.keyboard.press('Escape');
      await select('Export annotation resource', 'ClinVar SV');
      await select('Export annotation attributes', 'CLNSIG');
      await page.keyboard.press('Escape');
      await dialog.getByLabel('Matched record separator').fill('|');
      await dialog.getByText('50,000 matching SVs', { exact: true }).click();
      await page.locator('.ant-select-dropdown:visible').waitFor({ state: 'hidden' });
      await page.screenshot({ path: path.join(output, 'export-' + viewport.width + '.png') });
      assert.equal(await dialog.locator('[aria-label="Selected export columns"] .ant-tag').count(), 3);
      const bounds = await dialog.boundingBox();
      assert.ok(bounds.width <= viewport.width && bounds.x >= 0);
      await Promise.all([page.waitForResponse((response) => response.url().endsWith('/exports')), dialog.getByRole('button', { name: 'Prepare TSV.gz' }).click()]);
      assert.equal(request.format, 'tsv.gz');
      assert.equal(request.separator, '|');
      assert.deepEqual(request.annotationColumns, [
        { resourceId: 'gnomad_sv', attribute: 'ID' }, { resourceId: 'gnomad_sv', attribute: 'AF' }, { resourceId: 'clinvar', attribute: 'CLNSIG' },
      ]);
      assert.ok(request.columns.every((column) => !column.startsWith('resource-')));
      assert.deepEqual(errors, []);
      console.log('PASS export UI ' + viewport.width);
      await page.close();
    }
  } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exit(1); });
