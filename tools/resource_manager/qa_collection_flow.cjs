const { chromium, webkit } = require('playwright');
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
(async () => {
  const root=path.resolve('data/resource-management/pipeline-validation/management/report');
  fs.mkdirSync(path.join(root,'qa'),{recursive:true});
  for(const [name,engine] of [['chromium',chromium],['webkit',webkit]]) {
    const browser=await engine.launch(name==='chromium'?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
    try {
      const page=await browser.newPage({viewport:{width:1440,height:1000}});
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      await page.goto(pathToFileURL(path.join(root,'index.html')).href);
      await page.locator('#search').fill('cytoband');
      await page.locator('#assembly').selectOption('GRCh38');
      await page.locator('#table button[data-key="cytoband@GRCh38"]').click();
      await page.locator('[data-detail="builds"]').click();
      assert.match(await page.locator('#detailBody').innerText(),/SUCCEEDED/);
      assert.match(await page.locator('#detailBody').innerText(),/FAILED/);
      assert.match(await page.locator('#detailBody').innerText(),/1547/);
      await page.screenshot({path:path.join(root,'qa',name+'-build-history.png')});
      await page.locator('[data-detail="files"]').click();
      assert.match(await page.locator('#detailBody').innerText(),/[a-f0-9]{32}/);
      await page.locator('#closeDetail').click();
      await page.locator('#clear').click();
      await page.screenshot({path:path.join(root,'qa',name+'-collection-overview.png'),fullPage:true});
      assert.deepEqual(errors,[]);
      console.log('PASS '+name+' collection history, failure retention, real metric and checksum display');
    }finally{await browser.close();}
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
