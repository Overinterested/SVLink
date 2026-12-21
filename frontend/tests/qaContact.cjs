const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const site = process.env.CONTACT_QA_SITE || 'http://127.0.0.1:5186/svlink';
const output = path.resolve(process.env.CONTACT_QA_OUT || '../data/qa/contact-20261106');
fs.mkdirSync(output, { recursive: true });

(async () => {
  const browser = process.env.CONTACT_QA_BROWSER === 'webkit' ? await webkit.launch() : await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  const evidence = { site, checks: [], errors: [] };
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
  if (process.env.CONTACT_QA_NO_RANDOM_UUID === '1')
    await page.addInitScript(() => Object.defineProperty(crypto, 'randomUUID', { value: undefined, configurable: true }));
  page.on('pageerror', error => evidence.errors.push(error.message));
  try {
    await page.goto(site + '/contact');
    await page.getByRole('button', { name: 'Send feedback', exact: true }).waitFor();
    assert.equal(await page.getByRole('heading', { level: 1 }).innerText(), 'CONTACT & FEEDBACK');
    assert.equal(await page.locator('.svlink-contact > header, .svlink-contact .ant-breadcrumb').count(), 0);
    assert.equal(await page.locator('.contact-website img').count(), 1);
    assert.equal(await page.locator('.contact-group-logo').evaluate(image => image.getBoundingClientRect().width), 92);
    assert.equal(await page.locator('.contact-member img').first().evaluate(image => image.getBoundingClientRect().width), 144);
    assert.deepEqual(await page.locator('.contact-member h3').allTextContents(), ['Prof. Shuhua Xu', 'Prof. Yan Lu', 'Wenjie Peng', 'Jia Wen', 'Baonan Wang']);
    assert.equal(await page.locator('.sdfa-header-nav a.active').innerText(), 'Contact');
    assert.equal(await page.locator('.contact-details a[href^="mailto:"]').getAttribute('href'), 'mailto:overinterested.sysu@gmail.com');
    await page.locator('.contact-team').scrollIntoViewIfNeeded();
    await page.waitForFunction(() => [...document.querySelectorAll('.contact-member img')].every(image => image.complete && image.naturalWidth > 0));
    await page.evaluate(() => scrollTo(0, 0));
    await page.screenshot({ path: path.join(output, 'contact-desktop.png'), fullPage: true });
    evidence.checks.push('Five ordered members, loaded images, accurate contact links, active navbar and desktop layout');

    await page.getByRole('button', { name: 'Send feedback', exact: true }).click();
    await page.getByText('Enter a subject.', { exact: true }).waitFor();
    await page.getByLabel('Subject', { exact: true }).fill('Contact QA: isolated test');
    await page.getByLabel('Message', { exact: true }).fill('Automated local Contact form check. No real user data.');
    let failingKey;
    await page.route('**/api/v1/contact/feedback', async route => {
      failingKey = route.request().postDataJSON().submissionKey;
      assert.equal(route.request().method(), 'POST');
      assert.ok(!route.request().url().includes('Automated'));
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ message: 'Simulated storage outage; please retry.' }) });
    });
    await page.getByRole('button', { name: 'Send feedback', exact: true }).click();
    await page.getByText('Simulated storage outage; please retry.', { exact: true }).waitFor();
    assert.equal(await page.getByLabel('Subject', { exact: true }).inputValue(), 'Contact QA: isolated test');
    assert.ok(await page.getByLabel('Message', { exact: true }).inputValue());
    await page.screenshot({ path: path.join(output, 'contact-retry.png'), fullPage: true });
    await page.unroute('**/api/v1/contact/feedback');
    const request = page.waitForRequest('**/api/v1/contact/feedback');
    await page.getByRole('button', { name: 'Send feedback', exact: true }).click();
    assert.equal((await request).postDataJSON().submissionKey, failingKey);
    await page.getByText('Feedback received', { exact: true }).waitFor();
    await page.getByText('No reply email was provided, so the team cannot reply directly.', { exact: true }).waitFor();
    assert.match(await page.locator('.contact-feedback').innerText(), /SVLink-[a-f0-9-]{36}/);
    evidence.checks.push('Required validation, failed POST retains message, retry reuses idempotency key, real backend saves and returns receipt');

    await page.getByRole('button', { name: 'Send another message' }).click();
    await page.getByLabel('Feedback type').focus();
    await page.getByLabel('Feedback type').press('ArrowDown');
    await page.getByText('Annotation or resource question', { exact: true }).click();
    await page.getByLabel('Input assembly').focus();
    await page.getByLabel('Input assembly').press('ArrowDown');
    for (const assembly of ['GRCh37', 'GRCh38', 'T2T-CHM13v2.0', 'Other'])
      assert.ok(await page.getByText(assembly, { exact: true }).count());
    await page.keyboard.press('Escape');
    await page.getByLabel(/^Annotation resource/).fill('gnomAD');
    await page.getByLabel(/^Reference record ID/).fill('QA-record');
    await page.getByRole('heading', { name: 'Feedback', exact: true }).click();
    await page.locator('.ant-select-dropdown:visible').first().waitFor({ state: 'hidden' });
    evidence.checks.push('Annotation questions offer all assemblies and per-resource record context');

    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `Page overflow at ${width}`);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.locator('.contact-member img').first().evaluate(image => image.getBoundingClientRect().width), 120);
    await page.screenshot({ path: path.join(output, 'contact-mobile.png'), fullPage: true });
    await page.getByRole('button', { name: 'Open navigation' }).click();
    await page.locator('.sdfa-mobile-drawer').getByRole('link', { name: /Contact/ }).click();
    assert.ok(page.url().endsWith('/contact'));
    evidence.checks.push('320–1440 px layouts have no horizontal overflow; mobile Contact navigation works');

    await page.route('**/api/v1/contact/config', route => route.fulfill({ json: { enabled: false, retentionDays: 90 } }));
    await page.reload();
    await page.getByText('Online feedback is disabled in this deployment', { exact: true }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Send feedback', exact: true }).count(), 0);
    assert.ok(await page.locator('.contact-feedback a[href^="mailto:"]').count());
    await page.screenshot({ path: path.join(output, 'contact-disabled-mobile.png'), fullPage: true });
    await page.unroute('**/api/v1/contact/config');
    await page.route('**/api/v1/contact/config', route => route.fulfill({ status: 500, json: { message: 'test' } }));
    await page.reload();
    await page.getByText('Feedback service is unavailable', { exact: true }).waitFor();
    await page.unroute('**/api/v1/contact/config');
    await page.getByRole('button', { name: 'retry', exact: true }).click();
    await page.getByRole('button', { name: 'Send feedback', exact: true }).waitFor();
    evidence.checks.push('Disabled local installation uses email fallback; config failure has working retry');
    assert.deepEqual(evidence.errors, []);
    evidence.status = 'PASSED';
  } catch (error) {
    evidence.status = 'FAILED'; evidence.error = String(error.stack || error);
    await page.screenshot({ path: path.join(output, 'failure.png'), fullPage: true });
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'browser-validation.json'), JSON.stringify(evidence, null, 2) + '\n');
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
