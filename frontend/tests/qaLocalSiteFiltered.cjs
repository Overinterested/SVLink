// Submit annotation-time known-SV filters and verify all three synthetic inputs.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const home = process.env.SITE_HOME;
const site = process.env.SITE_URL;
if (!home || !site) throw new Error('Set SITE_HOME and SITE_URL');
const output = path.join(home, 'browser-filtered-r3');
fs.mkdirSync(output, { recursive: true, mode: 0o700 });
const evidence = { status: 'RUNNING', site, counts: {}, started: new Date().toISOString() };
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.setDefaultTimeout(45000);
    await page.goto(site + '/submit/annotate');
    await page.getByText('7 selected / 7 available', { exact: false }).waitFor();
    await page.locator('input[type=file]').setInputFiles(process.env.SITE_INPUT || path.join(home, 'private-demo/sources/input.vcf'));
    await page.getByText('Uploaded and ready for analysis', { exact: true }).waitFor();
    await page.getByRole('switch').click();
    assert.equal(await page.getByRole('switch').getAttribute('aria-checked'), 'true');
    await page.getByRole('spinbutton', { name: 'Minimum reciprocal overlap', exact: true }).fill('0.5');
    await page.getByRole('spinbutton', { name: 'Minimum reciprocal overlap', exact: true }).press('Tab');
    await page.screenshot({ path: path.join(output, 'submission.png'), fullPage: true });
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/tasks/annotate') && r.request().method() === 'POST'),
      page.getByRole('button', { name: /Submit annotation task/ }).click(),
    ]);
    evidence.request = response.request().postDataJSON();
    delete evidence.request.uploadTokens;
    evidence.submissionStatus = response.status();
    assert.equal(response.status(), 201, await response.text());
    const taskId = (await response.json()).taskId;
    evidence.taskId = taskId;
    fs.writeFileSync(path.join(output, 'task-id.txt'), taskId + '\n', { mode: 0o600 });
    const api = site + '/api/v1/tasks/' + taskId;
    for (let attempt = 0; attempt < 120; attempt++) {
      evidence.task = await (await page.request.get(api)).json();
      if (evidence.task.status === 'COMPLETED') break;
      assert.ok(!['FAILED', 'CANCELLED', 'COMPLETED_WITH_ERRORS'].includes(evidence.task.status), JSON.stringify(evidence.task));
      assert.ok(attempt < 119, 'Task timed out');
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    const variants = await (await page.request.get(api + '/variants?page=1&pageSize=100')).json();
    assert.equal(variants.total, 3);
    const inputs = ['POSITIVE_DEL', 'TYPE_MISMATCH_DUP', 'NEGATIVE_DEL'];
    const expected = { private_known_sv: [1, 1, 0], private_clinical: [1, 0, 0], private_gene: [4, 4, 0], private_interval: [1, 1, 0], private_regulatory: [1, 1, 0], private_point: [1, 1, 0], private_conservation: [2, 2, 0] };
    for (const [resource, counts] of Object.entries(expected)) {
      evidence.counts[resource] = [];
      for (let index = 0; index < inputs.length; index++) {
        const variant = variants.items.find(item => item.id === inputs[index]);
        assert.ok(variant, inputs[index]);
        const result = await (await page.request.get(api + `/variants/by-key/${variant.variantKey}/reference-records?resource=${resource}&page=1&pageSize=100`)).json();
        evidence.counts[resource].push(result.total);
        assert.equal(result.total, counts[index], resource + '/' + inputs[index]);
      }
    }
    await page.goto(site + '/summary/' + taskId);
    await page.getByRole('tab', { name: 'Variant explorer', exact: true }).click();
    await page.getByRole('button', { name: 'POSITIVE_DEL', exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'result.png'), fullPage: true });
    evidence.status = 'PASSED';
  } catch (error) { evidence.status = 'FAILED'; evidence.error = String(error.stack || error); throw error; }
  finally {
    evidence.finished = new Date().toISOString();
    fs.writeFileSync(path.join(output, 'validation.json'), JSON.stringify(evidence, null, 2), { mode: 0o600 });
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
