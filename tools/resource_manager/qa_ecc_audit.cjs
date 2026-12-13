const {chromium, webkit} = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
(async () => {
  const root = path.resolve(process.argv[2]);
  const results = [];
  for (const [name, engine] of [['chromium', chromium], ['webkit', webkit]]) {
    const browser = await engine.launch(name==='chromium' && process.env.CHROMIUM_EXECUTABLE ? {executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
    try {
      for (const width of [1440, 390]) {
        const page = await browser.newPage({viewport:{width,height:900}});
        const errors=[], requests=[];
        page.on('pageerror', e=>errors.push(e.message));
        page.on('request', r=>{if(r.url().startsWith('http')) requests.push(r.url());});
        await page.goto(pathToFileURL(path.join(root,'index.html')).href);
        assert.match(await page.locator('#metrics').innerText(), /原始文件总量/);
        assert.match(await page.locator('#metrics').innerText(), /ECC 文件总量/);
        assert.match(await page.locator('#table thead').innerText(), /官方发布时间/);
        await page.locator('#search').fill('clingen_dosage_gene');
        await page.locator('[data-key="clingen_dosage_gene@GRCh38"]').first().click();
        assert.match(await page.locator('#detailBody').innerText(), /审计与下一步/);
        assert.match(await page.locator('#detailBody').innerText(), /PASSED/);
        await page.getByRole('button',{name:'文件与校验',exact:true}).click();
        assert.match(await page.locator('#detailBody').innerText(), /ECC Options 范围/);
        assert.match(await page.locator('#detailBody').innerText(), /PASSED/);
        await page.getByText('ECC 全量审计',{exact:true}).first().scrollIntoViewIfNeeded();
        await page.screenshot({path:path.join(root,`audit-${name}-${width}.png`)});
        await page.locator('#closeDetail').click();
        await page.locator('#search').fill('gnomad_sv');
        const hasGnomad=await page.evaluate(()=>JSON.parse(document.getElementById('snapshotData').textContent).resources.some(r=>r.key==='gnomad_sv@GRCh38'&&r.files.some(f=>f.metadata?.records)));
        if(hasGnomad){
          const row=page.locator('tr').filter({has:page.locator('[data-key="gnomad_sv@GRCh38"]')});
          assert.doesNotMatch(await row.locator('td').nth(6).innerText(),/未采集/);
          assert.doesNotMatch(await row.locator('td').nth(7).innerText(),/legacy-source-identity-unverified/);
        }
        await page.locator('#search').fill('dbNSFP');
        assert.equal(await page.locator('[data-key^="dbnsfp@"]').count(),0);
        assert.equal(await page.evaluate(()=>JSON.parse(document.getElementById('snapshotData').textContent).resources.some(r=>r.resourceId==='dbnsfp')),false);
        const dimensions=await page.evaluate(()=>[document.documentElement.scrollWidth,document.documentElement.clientWidth]);
        assert.ok(dimensions[0]<=dimensions[1]+1);
        assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);
        results.push({engine:name,width,status:'PASSED',errors,requests});
        await page.close();
      }
    } finally {await browser.close();}
  }
  fs.writeFileSync(path.join(root,'audit-browser-validation.json'),JSON.stringify(results,null,2));
  console.log(JSON.stringify(results));
})().catch(e=>{console.error(e);process.exitCode=1;});
