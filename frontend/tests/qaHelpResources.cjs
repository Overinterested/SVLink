const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const output = path.resolve(process.env.QA_OUTPUT || '../data/qa/production-resource-review-20261111/browser');
fs.mkdirSync(output, { recursive: true });
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  const evidence = { status: 'RUNNING', checks: [], errors: [] };
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.on('pageerror', error => evidence.errors.push(error.message));
    let responseMode = 'failure';
    await page.route('**/api/v1/resources/annotation', route => {
      if (responseMode === 'failure') return route.fulfill({ status: 503, json: { message: 'test failure' } });
      if (responseMode === 'malformed') return route.fulfill({ status: 200, body: '<html>Wrong proxy fallback</html>', contentType: 'text/html' });
      return route.fulfill({ json: [
        { id: 'clinical37', label: 'Clinical 37', assembly: 'GRCh37', category: 'known_sv', release: 'freeze_V3-coordinate-v2-lifted-to-GRCh37', available: true, sourceUrl: 'https://example.org/source', downloadUrl: '/svlink/resources/clinical37.tar.gz', sha256: '1'.repeat(64), downloadSha256: '2'.repeat(64), sourceIdentityVerified: true, license: { name: 'Synthetic test license', redistribution: 'allowed' } },
        { id: 'clinical38', label: 'Clinical 38', assembly: 'GRCh38', category: 'known_sv', release: 'ENCSR800VNX-ENCFF420VPZ-coordinate-v2', available: false, unavailableReason: 'Pending query validation', sourceUrl: 'javascript:alert(1)' },
        { id: 'private37', label: 'Private 37', assembly: 'GRCh37', category: 'interval', available: true, downloadUrl: '/svlink/resources/private.ecc', license: { redistribution: 'local-only', name: 'Private research data' } },
        { id: 'unverified', label: 'Unverified source', assembly: 'GRCh38', category: 'interval', available: true, downloadUrl: '/svlink/resources/unverified.ecc', license: 'Test license', sourceIdentityVerified: false, provenance: 'validation bundle only' },
      ] });
    });
    await page.goto((process.env.SITE_URL || 'http://127.0.0.1:5191/svlink') + '/help#help-resources');
    await page.getByText('Resource catalog could not be loaded', { exact: true }).waitFor();
    responseMode = 'malformed';
    await Promise.all([
      page.waitForResponse(response => response.url().includes('/api/v1/resources/annotation') && response.status() === 200 && response.headers()['content-type']?.includes('text/html')),
      page.getByRole('button', { name: 'Retry', exact: true }).click(),
    ]);
    await page.getByText('Resource catalog could not be loaded', { exact: true }).waitFor();
    responseMode = 'success';
    await page.getByRole('button', { name: 'Retry', exact: true }).click();
    const list = page.getByLabel('Installed reference resources', { exact: true });
    await list.getByText('Clinical 37', { exact: true }).waitFor();
    await list.getByText('Source identity unverified', { exact: true }).waitFor();
    await list.getByText('validation bundle only', { exact: true }).waitFor();
    await list.getByText('Local use only', { exact: true }).waitFor();
    assert.equal(await list.locator('a[href$="/private.ecc"]').count(), 0);
    assert.equal(await list.locator('a[href$="/unverified.ecc"]').count(), 0);
    assert.equal(await list.getByRole('link', { name: 'Official source', exact: true }).count(), 1);
    assert.equal(await list.getByRole('link', { name: 'Download SVLink Format', exact: true }).count(), 1);
    assert.equal(await list.locator('a[href^="javascript:"]').count(), 0);
    await list.getByText('freeze V3 (LiftOver to GRCh37)', { exact: true }).waitFor();
    await list.getByText('ENCSR800VNX / ENCFF420VPZ', { exact: true }).waitFor();
    assert.equal(await list.getByRole('columnheader', { name: 'Status', exact: true }).count(), 0);
    await list.getByText('Archive SHA-256', { exact: true }).click();
    assert.ok((await list.innerText()).includes('2'.repeat(64)));
    assert.ok(!(await list.innerText()).includes('1'.repeat(64)), 'Archive links must not show source-file checksums');
    assert.ok(!/\bECC\b/.test(await page.locator('body').innerText()), 'Public Help copy uses SVLink Format');
    await list.locator('.ant-select-selector').click();
    await page.getByTitle('GRCh37', { exact: true }).click();
    assert.equal(await list.getByText('Clinical 38', { exact: true }).count(), 0);
    await page.screenshot({ path: path.join(output, 'resources-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForFunction(() => document.documentElement.scrollWidth <= innerWidth + 1);
    const scrolled = await list.locator('.ant-table-content').evaluate(element => {
      element.scrollLeft = element.scrollWidth;
      return element.scrollLeft > 0;
    });
    assert.equal(scrolled, true, 'Resource table must scroll horizontally on mobile');
    await list.getByRole('link', { name: 'Download SVLink Format', exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, 'resources-mobile.png'), fullPage: true });
    assert.deepEqual(evidence.errors, []);
    evidence.status = 'PASSED';
    evidence.checks = ['Failed API and retry', 'HTTP 200 HTML proxy fallback handled', 'Provider version and LiftOver labels', 'No redundant Status column', 'SVLink Downloads distinct from official source', 'Archive checksum, not source-file checksum', 'No public ECC copy', 'Unsafe URL excluded', 'Structured license and restricted downloads', 'GRCh37 filter', 'Desktop and mobile without page overflow', 'Mobile table horizontal scrolling'];
  } catch (error) { evidence.status = 'FAILED'; evidence.error = String(error.stack || error); throw error; }
  finally {
    fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(evidence, null, 2));
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
