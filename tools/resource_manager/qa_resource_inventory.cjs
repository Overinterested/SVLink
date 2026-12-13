const { chromium, webkit } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');

(async () => {
  const root = path.resolve(process.argv[2] || 'data/resource-management/local-preview');
  const output = path.join(root, 'qa');
  fs.mkdirSync(output, { recursive: true });
  const results = [];
  for (const [name, engine] of [['chromium', chromium], ['webkit', webkit]]) {
    const browser = await engine.launch(name === 'chromium' && process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {});
    try {
      for (const width of [1440, 390]) {
        const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 1024 }, acceptDownloads: true });
        const errors = [], external = [];
        page.on('pageerror', e => errors.push(e.message));
        page.on('request', r => { if (r.url().startsWith('http')) external.push(r.url()); });
        await page.goto(pathToFileURL(path.join(root, 'index.html')).href);
        await page.getByRole('heading', { name: '注释资源管理台', exact: true }).waitFor();
        await page.locator('#assembly').selectOption('GRCh37');
        assert.ok(await page.locator('#table tbody tr').count() > 0);
        assert.match(await page.locator('#table tbody').innerText(), /GRCh37/);
        await page.locator('#search').fill('PGG.SV');
        assert.match(await page.locator('#table tbody').innerText(), /PGG/);
        await page.getByRole('button', { name: /组装对照/, exact: true }).click();
        assert.match(await page.locator('#table thead').innerText(), /GRCh37/);
        await page.getByRole('button', { name: /资源清单/ }).click();
        await page.locator('#clear').click();
        await page.locator('#assembly').selectOption('GRCh38');
        await page.locator('#search').fill('phyloP');
        await page.locator('#table [data-key="phylop@GRCh38"]').click();
        await page.getByRole('button', { name: '文件与校验', exact: true }).click();
        const detail = await page.locator('#detailBody').innerText();
        assert.match(detail, /2759465001/);
        assert.match(detail, /MD5/);
        await page.screenshot({ path: path.join(output, name + '-detail-' + width + '.png') });
        await page.getByRole('button', { name: '个人计划', exact: true }).click();
        await page.locator('#noteText').fill('检查 GRCh37 原生版本；不要替换坐标标签');
        await page.getByRole('button', { name: '保存个人计划', exact: true }).click();
        await page.getByRole('button', { name: '概览', exact: true }).click();
        await page.getByRole('button', { name: '个人计划', exact: true }).click();
        assert.match(await page.locator('#noteText').inputValue(), /原生版本/);
        await page.locator('#closeDetail').click();
        const downloadPromise = page.waitForEvent('download');
        await page.locator('#todoExport').click();
        const download = await downloadPromise;
        assert.equal(download.suggestedFilename(), 'resource-todo.tsv');
        const file = await download.path();
        assert.match(fs.readFileSync(file, 'utf8'), /phylop/);
        await page.locator('#importFile').setInputFiles(path.join(root, 'snapshot.json'));
        await page.locator('#clear').click();
        await page.screenshot({ path: path.join(output, name + '-overview-' + width + '.png'), fullPage: true });
        const dimensions = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
        assert.ok(dimensions.scroll <= dimensions.client + 1, JSON.stringify(dimensions));
        assert.deepEqual(errors, []);
        assert.deepEqual(external, []);
        results.push({ engine: name, width, fileProtocol: true, errors, external, status: 'PASSED' });
        console.log('PASS ' + name + ' ' + width + ' offline/filter/assembly/detail/notes/export/import');
        await page.close();
      }
    } finally { await browser.close(); }
  }
  fs.writeFileSync(path.join(output, 'browser-validation.json'), JSON.stringify(results, null, 2));
})().catch(e => { console.error(e); process.exitCode = 1; });
