// Run against a local SVLink web preview with cytoBand enabled for GRCh38.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const { gzipSync } = require('node:zlib');

const site = process.env.SITE_URL || 'http://127.0.0.1:5174/svlink';
const output = process.env.SITE_OUTPUT;
const alt = 'A' + 'CTGA'.repeat(82);
const records = [
  '1\t1200000\tvalid-del\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=1200100',
  '1\t0\tbad-pos\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=15',
  '1\t1300000\tbad-mate\tN\tN[2:0[\t.\tPASS\tSVTYPE=BND',
  `1\t1300001\tlong-ins\tA\t${alt}\t.\tPASS\tSVTYPE=INS;SVLEN=1200000`,
  ...Array.from({ length: 25 }, (_, i) => `1\t${1300100 + i}\tlong-del-${i + 1}\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=${2500100 + i}`),
];
const vcf = [
  '##fileformat=VCFv4.2',
  '##reference=GRCh38',
  '##contig=<ID=1,length=248956422>',
  '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO',
  ...records,
  '',
].join('\n');

async function verifyFilterAlignment(page, ...buttons) {
  const textLeft = locator => locator.evaluate(el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    return range.getBoundingClientRect().left;
  });
  const headingLeft = await textLeft(page.getByText('Filter SV Records', { exact: true }));
  for (const button of buttons) {
    assert.ok(Math.abs(await textLeft(button.locator('span')) - headingLeft) < 1, 'Filter links must align with their heading');
  }
}

async function verifyScrollableAlt(page, dialog) {
  const cell = dialog.getByRole('cell', { name: alt, exact: true });
  await cell.waitFor();
  assert.equal(await cell.textContent(), alt);
  assert.equal(await cell.evaluate(el => getComputedStyle(el).whiteSpace), 'nowrap');
  const scroller = dialog.locator('.ant-table-body');
  assert.ok(await scroller.evaluate(el => el.scrollWidth > el.clientWidth), 'Long ALT should overflow only inside the table');
  assert.ok(await scroller.evaluate(el => { el.scrollLeft = el.scrollWidth; return el.scrollLeft; }));
  const box = await dialog.boundingBox();
  assert.ok(box.x >= 0 && box.x + box.width <= page.viewportSize().width + 1, 'Dialog must fit the viewport');
  await scroller.evaluate(el => { el.scrollLeft = 0; });
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    let filteredRequests = 0;
    const filteredPages = [];
    page.on('request', (request) => {
      if (request.url().includes('/filtered-input-records?')) filteredRequests++;
    });
    page.on('response', (response) => {
      if (response.ok() && response.url().includes('/filtered-input-records?')) filteredPages.push(new URL(response.url()));
    });
    await page.goto(site + '/submit/annotate');
    await page.getByRole('button', { name: 'Select all available', exact: true }).waitFor();
    await page.getByText(/of [1-9]\d* resources selected for GRCh38/).waitFor();
    await page.getByRole('button', { name: 'Clear', exact: true }).click();
    await page.getByText('Interval Features', { exact: true }).click();
    await page.getByText('cytoBand', { exact: true }).click();
    await page.getByText(/^1 of \d+ resources selected for GRCh38$/).waitFor();
    await page.locator('input[type=file]').setInputFiles({
      name: 'filtered-input-preview.vcf.gz', mimeType: 'application/gzip', buffer: gzipSync(vcf),
    });
    await page.getByText('Uploaded and ready for analysis', { exact: true }).waitFor();
    const [submission] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/tasks/annotate') && r.request().method() === 'POST'),
      page.getByRole('button', { name: /Submit annotation task/ }).click({ timeout: 10000 }),
    ]);
    assert.equal(submission.status(), 201, await submission.text());
    const { taskId } = await submission.json();
    console.log('Submitted', taskId);
    const api = site + '/api/v1/tasks/' + taskId;
    for (let attempt = 0; attempt < 90; attempt++) {
      const task = await (await page.request.get(api)).json();
      if (task.status === 'COMPLETED') break;
      assert.ok(!['FAILED', 'COMPLETED_WITH_ERRORS', 'CANCELLED'].includes(task.status), JSON.stringify(task));
      assert.ok(attempt < 89, 'Local annotation timed out');
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    const resultUrl = site + '/summary/' + taskId;
    await page.goto(resultUrl);
    const lengthButton = page.getByRole('button', { name: '26 with length > 1M bp', exact: true });
    const invalidButton = page.getByRole('button', { name: 'Invalid Interval Count: 2', exact: true });
    await lengthButton.waitFor();
    await page.getByText('Analysis SV Records: 1', { exact: true }).waitFor();
    assert.equal(filteredRequests, 0, 'Filtered VCF rows should be fetched only on click');
    await verifyFilterAlignment(page, lengthButton, invalidButton);
    await lengthButton.click();
    const dialog = page.getByRole('dialog');
    await verifyScrollableAlt(page, dialog);
    assert.deepEqual(await dialog.getByRole('columnheader').allTextContents(), ['CHROM', 'POS', 'ID', 'REF', 'ALT']);
    const row = dialog.getByRole('row').filter({ hasText: 'long-ins' });
    assert.deepEqual(await row.getByRole('cell').allTextContents(), ['1', '1300001', 'long-ins', 'A', alt]);
    if (output) await dialog.screenshot({ path: path.join(output, 'excluded-by-length.png') });
    await dialog.getByTitle('Next Page', { exact: true }).click();
    await dialog.getByRole('cell', { name: 'long-del-25', exact: true }).waitFor();
    assert.equal(await dialog.getByRole('cell', { name: 'long-ins', exact: true }).count(), 0);
    await dialog.getByRole('button', { name: 'Close', exact: true }).click();
    await dialog.waitFor({ state: 'hidden' });
    assert.ok(await lengthButton.evaluate(el => el === document.activeElement), 'Closing should restore focus to the trigger');
    await invalidButton.click();
    for (const expected of [['1', '0', 'bad-pos', 'N', '<INS>'], ['1', '1300000', 'bad-mate', 'N', 'N[2:0[']]) {
      const cells = dialog.getByRole('row').filter({ hasText: expected[2] }).getByRole('cell');
      await cells.first().waitFor();
      assert.deepEqual(await cells.allTextContents(), expected);
    }
    if (output) await dialog.screenshot({ path: path.join(output, 'invalid-intervals.png') });
    await dialog.getByRole('button', { name: 'Close', exact: true }).press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    await page.setViewportSize({ width: 390, height: 844 });
    await verifyFilterAlignment(page, lengthButton, invalidButton);
    await lengthButton.click();
    await verifyScrollableAlt(page, dialog);
    assert.deepEqual(filteredPages.map(url => [url.searchParams.get('reason'), url.searchParams.get('page')]), [
      ['length', '1'], ['length', '2'], ['invalid_interval', '1'], ['length', '1'],
    ]);
    console.log('PASS', resultUrl, { input: records.length, annotated: 1, overlength: 26, invalid: 2, altChars: alt.length });
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
