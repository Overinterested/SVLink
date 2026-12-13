const { chromium, webkit } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
(async () => {
  const root = path.resolve(process.argv[2]);
  const url = pathToFileURL(path.join(root,'annotation/export/index.html')).href;
  const results = [];
  for(const [name,engine] of [['chromium',chromium],['webkit',webkit]]) {
    const browser = await engine.launch(name==='chromium'&&process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
    try {
      for(const width of [1440,390]) {
        const page=await browser.newPage({viewport:{width,height:900}});
        const errors=[];
        page.on('pageerror',e=>errors.push(e.message));
        await page.goto(url);
        await page.locator('#metrics').waitFor();
        await page.locator('[data-view="variants"]').click();
        await page.locator('#variantTable tbody tr').first().waitFor();
        await page.locator('#pageSize').selectOption('100');
        await page.waitForFunction(()=>document.querySelectorAll('#variantTable tbody tr').length===100);
        const link=page.locator('#variantTable tbody button[data-record], #variantTable tbody button[data-resource-record]').filter({hasText:'gnomAD-SV'}).first();
        const id=await link.innerText();
        assert.ok(id);
        await link.click();
        await page.locator('#modalContent').getByRole('heading',{name:/^(Original resource attributes|Resource attributes)$/}).waitFor();
        assert.ok((await page.locator('#modalContent').innerText()).includes(id));
        await page.getByRole('button',{name:'Close dialog'}).click();
        await page.locator('[data-gene]').first().click();
        await page.locator('#locus svg').waitFor();
        const segments=await page.locator('#locus svg rect').count();
        assert.ok(segments>0);
        await page.screenshot({path:path.join(root,`readiness-${name}-${width}.png`)});
        assert.deepEqual(errors,[]);
        results.push({engine:name,width,rows:100,clickedId:id,locusSegments:segments,errors,status:'PASSED'});
        await page.close();
      }
    } finally {await browser.close();}
  }
  fs.writeFileSync(path.join(root,'readiness-browser.json'),JSON.stringify(results,null,2));
  console.log(JSON.stringify(results));
})().catch(e=>{console.error(e);process.exitCode=1;});
