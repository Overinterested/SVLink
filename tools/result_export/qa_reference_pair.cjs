const {chromium,webkit}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
(async()=>{
 const output=path.resolve(process.argv[3]);fs.mkdirSync(output,{recursive:true});const results=[];
 for(const [name,engine]of [['chromium',chromium],['webkit',webkit]]){
  const browser=await engine.launch(name==='chromium'?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
  try{for(const width of [1440,390]){
   const page=await browser.newPage({viewport:{width,height:950}});page.setDefaultTimeout(30000);const errors=[],calls=[];
   page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().includes('/record?'))calls.push(r.url());});let recordResponseSettled=false;await page.route('**/export-api/record?**',async route=>{await new Promise(resolve=>setTimeout(resolve,500));const response=await route.fetch();recordResponseSettled=true;await route.fulfill({response});});
   await page.goto(process.argv[2]);await page.locator('[data-view="variants"]').click();await page.locator('#variantTable tbody tr').first().waitFor();
   assert.equal(calls.length,0);await page.locator('#query').fill('DEL0011SUR');
   const id='gnomAD-SV_v3_DUP_chr1_3d99dd1e:ALT1';await page.getByRole('button',{name:id,exact:true}).click();
   await page.getByRole('dialog').waitFor();assert.equal(recordResponseSettled,false,'Dialog must appear before delayed response');assert.ok((await page.locator('#modalContent').innerText()).includes('DEL0011SUR'));await page.locator('.reference-locus-svg').waitFor();assert.equal(await page.locator('#referenceOverlapBp').innerText(),'74 bp');await page.locator('#referenceAttributes h3').waitFor();assert.equal(calls.length,1);
   assert.equal(await page.locator('.reference-locus-svg .pair-interval').count(),2);assert.equal(await page.locator('.pair-overlap-band').count(),1);
   const text=await page.locator('#modalContent').innerText();assert.ok(text.includes(id));assert.ok(text.includes('DEL0011SUR'));assert.ok(!text.includes('Raw source attributes'));
   await page.screenshot({path:path.join(output,name+'-'+width+'-reference-pair.png')});
   const drawing=await page.locator('.reference-locus-svg').getAttribute('viewBox');await page.getByRole('button',{name:'Zoom in on reference overlap'}).click();assert.equal(await page.locator('.reference-locus-svg').getAttribute('viewBox'),drawing);
   await page.getByRole('button',{name:'Fit both intervals'}).click();await page.getByRole('button',{name:'Close dialog'}).click();
   await page.getByRole('button',{name:id,exact:true}).click();await page.locator('#referenceAttributes h3').waitFor();assert.equal(calls.length,1,'Repeated detail should reuse the bounded cache');await page.getByRole('button',{name:'Close dialog'}).click();
   await page.locator('[data-resource-summary="dbVar nstd102"]:not([data-resource-record])').click();await page.getByRole('dialog',{name:/dbVar nstd102/}).waitFor();const summary=page.getByRole('dialog');await page.waitForFunction(()=>document.querySelectorAll('#summaryRecordIds button').length===11);const moreId=await summary.locator('#summaryRecordIds button').nth(10).innerText();recordResponseSettled=false;await summary.locator('#summaryRecordIds button').nth(10).click();await page.locator('.reference-locus-svg').waitFor();assert.equal(recordResponseSettled,false,'Paged metadata should draw before the attributes arrive');assert.ok((await page.locator('#modalContent').innerText()).includes(moreId));await page.locator('#referenceAttributes h3').waitFor();await page.getByRole('button',{name:'Close dialog'}).click();
   await page.locator('#query').fill('INS000SUR');const anchorId=page.locator('[data-resource-summary="gnomAD"][data-resource-record]').first();await anchorId.click();await page.locator('.reference-locus-svg').waitFor();
   const anchor=await page.locator('#referenceLocus').innerText();assert.ok(anchor.includes('POS anchor overlap'));assert.equal(await page.locator('#referenceOverlapBp').innerText(),'1 bp');
   assert.deepEqual(errors,[]);results.push({engine:name,width,clickedReference:id,input:'DEL0011SUR',overlapBp:74,anchorBp:1,lazy:true,dialogBeforeDelayedResponse:true,repeatedDetailUsesCache:true,allElevenReferenceIdsClickable:true,diagramBeforeDelayedAttributes:true,status:'PASSED'});await page.close();
  }}finally{await browser.close();}
 }
 fs.writeFileSync(path.join(output,'validation.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results,null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
