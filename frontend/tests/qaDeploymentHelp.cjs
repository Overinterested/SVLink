const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const site = (process.env.SITE_URL || 'http://127.0.0.1:8084/svlink').replace(/\/$/, '');
const output = path.resolve(process.env.HELP_QA_OUT || 'data/qa/local-deployment-20261105/help');
const source = path.resolve(__dirname, '../..');
fs.mkdirSync(output, { recursive: true });
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  const evidence = { status: 'RUNNING', site, checks: [], errors: [] };
  let page;
  try {
    page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.on('pageerror', error => evidence.errors.push(error.message));
    const entry = process.env.HELP_DEV_SERVER === '1' ? site + '/' : site;
    const redirect = await page.request.get(entry, { maxRedirects: 0 });
    evidence.entryUrl = entry;
    evidence.entryStatus = redirect.status();
    if (process.env.HELP_DEV_SERVER === '1') {
      assert.equal(redirect.status(), 200);
      assert.ok((await redirect.text()).includes('<html'));
    } else {
      assert.equal(redirect.status(), 301);
      assert.equal(redirect.headers().location, '/svlink/');
    }
    await page.goto(site + '/help#help-deployment');
    await page.locator('.help-deployment-document h4').waitFor();
    const links = page.locator('.help-deployment-downloads a[download]');
    assert.equal(await links.count(), 4);
    for (let index = 0; index < 4; index++) {
      const link = links.nth(index);
      const filename = await link.getAttribute('download');
      const match = /^SVLink-local-deployment-(conda|docker)\.(en|zh-CN)\.md$/.exec(filename);
      assert.ok(match, filename);
      const expected = path.join(source, 'env', `local_site${match[1] === 'docker' ? '.docker' : ''}.${match[2]}.md`);
      const pending = page.waitForEvent('download');
      await link.click();
      const download = await pending;
      assert.equal(download.suggestedFilename(), filename);
      const saved = path.join(output, filename);
      await download.saveAs(saved);
      assert.deepEqual(fs.readFileSync(saved), fs.readFileSync(expected));
      const markdown = fs.readFileSync(saved, 'utf8');
      assert.ok(markdown.length > 10000);
      for (const block of markdown.matchAll(/```bash\n([\s\S]*?)```/g)) {
        const parsed = spawnSync('bash', ['-n'], { input: block[1], encoding: 'utf8' });
        assert.equal(parsed.status, 0, filename + ': ' + parsed.stderr);
      }
    }
    evidence.checks.push('Four browser downloads have expected filenames and byte-identical complete guides; Bash blocks parse');
    for (const language of ['English', '中文']) {
      await page.locator('.help-language label').filter({ hasText: language }).click();
      assert.equal(await page.getByRole('radio', { name: language, exact: true }).isChecked(), true);
      for (const method of ['Conda', 'Docker']) {
        await page.locator('.help-deployment-controls label').filter({ hasText: method }).click();
        assert.equal(await page.getByRole('radio', { name: method, exact: true }).isChecked(), true);
        const body = await page.locator('.help-deployment-document').innerText();
        assert.ok(body.length < 4000, 'Help should be a concise overview');
        for (const term of ['GRCh37', 'GRCh38', 'T2T-CHM13v2.0']) assert.ok(body.includes(term), term);
        assert.ok(!body.includes('/Users/') && !body.includes('/home/'));
        await page.setViewportSize({ width: 390, height: 844 });
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
        await page.screenshot({ path: path.join(output, `${method}-${language === 'English' ? 'en' : 'zh'}-mobile.png`), fullPage: true });
        await page.setViewportSize({ width: 1440, height: 1000 });
      }
    }
    await page.goto(site + '/help#help-deployment');
    await page.locator('.help-deployment-document h4').waitFor();
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.locator('.svlink-help').count(), 1);
    await page.screenshot({ path: path.join(output, 'help-desktop.png'), fullPage: true });
    evidence.checks.push('Both methods and languages render at desktop/mobile widths, without assembly restriction or page overflow');
    assert.deepEqual(evidence.errors, []);
    evidence.status = 'PASSED';
  } catch (error) {
    evidence.status = 'FAILED'; evidence.error = String(error.stack || error);
    if (page) await page.screenshot({ path: path.join(output, 'failure.png'), fullPage: true });
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(evidence, null, 2) + '\n');
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
