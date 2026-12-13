const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium, webkit } = require('playwright');
const root = path.resolve(process.argv[2]);
const url = pathToFileURL(path.join(root, fs.existsSync(path.join(root,'export/index.html'))?'export/index.html':'annotation/export/index.html')).href;
const cases = JSON.parse(fs.readFileSync(path.join(root, 'browser-cases.json'), 'utf8'));
let activeBrowser;

(async () => {
  const results = [];
  for (const [name, engine] of [['Chromium', chromium], ['WebKit', webkit]]) {
    let browser;
    const executablePath = name === 'Chromium' ? process.env.CHROMIUM_EXECUTABLE : process.env.WEBKIT_EXECUTABLE;
    try { browser = await engine.launch({ headless: true, timeout: 20000, ...(executablePath ? { executablePath } : {}) }); }
    catch (error) { results.push({ engine: name, unavailable: error.message }); continue; }
    activeBrowser = browser;
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const started = performance.now();
    await page.goto(url);
    await page.locator('#metrics').waitFor();
    const summaryMs = performance.now() - started;
    if (process.env.TEST_CONSERVATION === '1') {
      await page.locator('[data-view="conservation"]').click();
      await page.locator('#conservationCharts svg').first().waitFor();
      if (await page.locator('#conservationCharts svg').count() !== 4) throw new Error('Expected four conservation charts');
      await page.screenshot({ path: path.join(root,name.toLowerCase()+'-conservation.png') });
      await page.locator('[data-view="summary"]').click();
    }
    await page.screenshot({ path: path.join(root, name.toLowerCase() + '-summary.png') });
    const explorerStart = performance.now();
    await page.locator('[data-view="variants"]').click();
    await page.locator('#variantTable tbody tr').first().waitFor({ timeout: 60000 });
    const explorerMs = performance.now() - explorerStart;
    await page.locator('#pageSize').selectOption('100');
    await page.waitForFunction(() => document.querySelectorAll('#variantTable tbody tr').length === 100);
    await page.screenshot({ path: path.join(root, name.toLowerCase() + '-explorer.png') });
    if (process.env.TEST_CONSERVATION === '1') {
      await page.locator('[data-score]').first().click();
      await page.locator('.score-detail-table').waitFor();
      const content=await page.locator('#modalContent').innerText();
      if(!content.includes('phyloP100way')||!content.includes('phastCons100way'))throw new Error('Missing score details');
      await page.screenshot({path:path.join(root,name.toLowerCase()+'-score-detail.png')});
      await page.getByRole('button',{name:'Close dialog'}).click();
      const input=page.locator('[data-search="score:phastcons"]');
      const scoreAlignment=await page.evaluate(()=>{
        const headers=[...document.querySelectorAll('#variantTable thead tr:last-child input')];
        const position=headers.findIndex(n=>n.dataset.search==='score:phastcons');
        return !!document.querySelectorAll('#variantTable tbody tr:first-child td')[position]?.querySelector('[data-score]');
      });
      if(!scoreAlignment)throw new Error('Conservation headers and cells are misaligned');
      await input.fill('>=0.9');
      await page.waitForTimeout(300);
      const means=await page.locator('tbody [data-score]').evaluateAll(nodes=>nodes.filter((_,i)=>i%2===1).map(n=>Number(n.textContent)));
      if(means.length===0||means.some(n=>n<0.9))throw new Error('Numeric score filter failed');
      await input.fill('');
    }
    const details = [];
    for (const item of cases) {
      await page.locator('#query').fill(item.variantId);
      await page.waitForFunction(id => document.querySelector('#variantTable tbody')?.textContent.includes(id), item.variantId);
      const resource = ({ clinvar: 'ClinVar SV', clingen_gene: 'ClinGen gene dosage', clingen_region: 'ClinGen region dosage',
        clingen_cnv: 'ClinGen recurrent CNV', enhancerdb2: 'EnhancerDB2', gnomad_sv: 'gnomAD' })[item.resourceId];
      const button = page.locator(`[data-resource-summary="${resource}"][data-resource-record]`).first();
      await button.waitFor();
      const clickedId = await button.getAttribute('data-resource-record');
      const detailStart = performance.now();
      await button.click();
      await page.locator('#modalContent').getByText('Original resource attributes', { exact: true }).waitFor({ timeout: 15000 });
      const content = await page.locator('#modalContent').innerText();
      if (!content.includes(clickedId)) throw new Error('Clicked record ID differs: ' + item.resourceId);
      if (item.resourceId === 'gnomad_sv' && content.includes('Raw source attributes')) throw new Error('gnomAD raw attributes should be hidden');
      details.push({ resource: item.resourceId, recordId: clickedId, milliseconds: performance.now() - detailStart });
      if (item.resourceId === 'clinvar') await page.screenshot({ path: path.join(root, name.toLowerCase() + '-clinvar-detail.png') });
      await page.getByRole('button', { name: 'Close dialog' }).click();
    }
    await page.locator('#reset').click();
    const gene = page.locator('[data-gene]').first();
    await gene.waitFor();
    await gene.click();
    await page.locator('#locus svg').waitFor({ timeout: 30000 });
    const locus = { source: 'GENCODE', segments: await page.locator('#locus svg rect').count(), status: await page.locator('#locusStatus').innerText(), geneEvidence: await page.locator('#geneEvidence').innerText() };
    if (locus.geneEvidence.startsWith('No matching')) throw new Error('Gene evidence missing from this tested gene');
    await page.screenshot({ path: path.join(root, name.toLowerCase() + '-locus.png') });
    await page.locator('#locusSource').selectOption('RefSeq');
    await page.waitForTimeout(1000);
    locus.refseqStatus = await page.locator('#locusStatus').innerText();
    await page.getByRole('button', { name: 'Close dialog' }).click();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(root, name.toLowerCase() + '-mobile.png') });
    results.push({ engine: name, summaryMs, explorerMs, details, locus, errors });
    fs.writeFileSync(path.join(root, 'browser-validation.json'), JSON.stringify(results, null, 2));
    await browser.close();
    activeBrowser = null;
  }
  fs.writeFileSync(path.join(root, 'browser-validation.json'), JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
  if (!results.some(r => !r.unavailable) || results.some(r => r.errors?.length)) process.exitCode = 1;
})().catch(async error => { console.error(error); if (activeBrowser) await activeBrowser.close(); process.exitCode = 1; });
