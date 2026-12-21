const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const output = path.resolve(__dirname, '../../data/results/svlink-genome-locus-20261021/frontend-qa');
fs.mkdirSync(output, { recursive: true });
const variant = { variantKey: 'v000000001', id: 'TEST-DEL', chrom: '1', start: 1000, end: 2000, length: 1001, type: 'DEL', af: null, annotations: [], filter: 'PASS' };
const resources = [{ id: 'encode', label: 'ENCODE cCRE', category: 'regulatory' }, { id: 'gnomad_sv', label: 'gnomAD', category: 'known_sv' }];
const checks = [];

(async () => {
  for (const [name, engine] of [['chromium', chromium], ['webkit', webkit]]) {
    const browser = await engine.launch(name === 'chromium' && process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {});
    try {
      for (const width of [1440, 390]) {
        const page = await browser.newPage({ viewport: { width, height: 950 }, reducedMotion: 'reduce' });
        page.setDefaultTimeout(15000);
        await page.route('**/fonts.googleapis.com/**', route => route.abort());
        const errors = [], locusRequests = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.route('**/svlink/api/v1/**', async route => {
          const url = new URL(route.request().url());
          let data;
          if (url.pathname.endsWith('/overview')) data = { variantCount: 1, genomeBuild: 'GRCh38', annotationHitCount: 201, geneCount: 0, knownSvCount: 1, passCount: 1, meanLength: 1001, annotationResources: resources.map(x => x.id), resourceCounts: { encode: 200, gnomad_sv: 1 }, svTypeCounts: { DEL: 1 }, chromosomeCounts: { '1': 1 }, lengthBins: { '<10kb': 1 } };
          else if (url.pathname.endsWith('/manifest')) data = {};
          else if (url.pathname.endsWith('/resource-runs')) data = resources.map(r => ({ ...r, status: 'SUCCEEDED', selected: true, retainedHitCount: 201 }));
          else if (url.pathname.endsWith('/resources')) data = resources;
          else if (url.pathname.endsWith('/variants')) data = { items: [variant], total: 1 };
          else if (url.pathname.endsWith('/genome-locus')) {
            locusRequests.push(url.search);
            const current = Number(url.searchParams.get('page')) || 1, resource = url.searchParams.get('resource') || 'encode';
            const intervals = Array.from({ length: current === 1 ? 100 : 1 }, (_, i) => ({ recordKey: `ref-${current}-${i}`, recordId: `${resource}-record-${current}-${i}`, resourceId: resource, chrom: 'chr1', start: 900 + i * 5, end: 1500 + i * 5, type: 'REGULATORY' }));
            data = { selectedSv: variant, region: { chrom: '1', start: 900, end: 2100 }, tracks: [{ resourceId: resource, label: resource === 'encode' ? 'ENCODE cCRE' : 'gnomAD', category: 'regulatory', intervals }], scope: 'task_retained_matches', coordinateSystem: '1-based-inclusive', total: 101, page: current, pageSize: 100, hasNext: current === 1, truncated: true };
          } else data = { taskId: 'locus-qa', status: 'COMPLETED' };
          await route.fulfill({ json: data });
        });
        await page.goto((process.env.SVLINK_QA_URL || 'http://127.0.0.1:5191') + '/summary/locus-qa');
        await page.getByRole('heading', { name: 'Structural variant evidence' }).waitFor();
        assert.equal(await page.locator('.sdfa-header-logo').innerText(), 'SV\nSVLink');
        assert.equal(await page.evaluate(() => getComputedStyle(document.body).backgroundColor), 'rgb(255, 255, 255)');
        await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
        if (await page.getByRole('tab', { name: 'Variant explorer', exact: true }).getAttribute('aria-selected') !== 'true') await page.getByRole('tab', { name: 'Variant explorer', exact: true }).press('Enter');
        await page.getByRole('button', { name: 'Open genome locus for TEST-DEL' }).waitFor().catch(async error => { console.error(await page.locator('body').innerText(), errors); throw error; });
        assert.equal(locusRequests.length, 0, 'No locus request before user action');
        await page.getByRole('button', { name: 'Open genome locus for TEST-DEL' }).click();
        const dialog = page.getByRole('dialog');
        await dialog.getByRole('img', { name: 'Genome locus annotation tracks' }).waitFor();
        await page.waitForFunction(() => !document.querySelector('.ant-modal').className.includes('ant-zoom-'));
        assert.equal(locusRequests.length, 1);
        assert.equal(await dialog.locator('svg rect[role="button"]').count(), 100);
        await dialog.locator('svg rect[role="button"]').first().focus();
        await dialog.getByRole('status').getByText('encode-record-1-0', { exact: true }).waitFor();
        await page.screenshot({ path: path.join(output, `${name}-${width}.png`) });
        await dialog.locator('.ant-pagination-next').click();
        await page.waitForFunction(() => document.querySelectorAll('.svlink-genome-locus svg rect[role="button"]').length === 1);
        assert.equal(locusRequests.length, 2);
        const bounds = await dialog.boundingBox();
        assert.ok(bounds.x >= 0 && bounds.width <= width);
        await dialog.getByRole('button', { name: 'Close', exact: true }).click();
        assert.deepEqual(errors, []);
        checks.push({ engine: name, width, lazyRequests: true, maxIntervals: 100, pagination: true, whiteBackground: true, status: 'PASSED' });
        await page.close();
      }
    } finally { await browser.close(); }
  }
  fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(checks, null, 2));
  console.log(JSON.stringify(checks, null, 2));
})().catch(error => { console.error(error); process.exitCode = 1; });
