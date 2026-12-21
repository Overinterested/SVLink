const {chromium,webkit}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
(async()=>{
 const url=process.argv[2],output=path.resolve(process.argv[3]);fs.mkdirSync(output,{recursive:true});const results=[];
 for(const [name,engine]of [['chromium',chromium],['webkit',webkit]]){
  const browser=await engine.launch(name==='chromium'?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
  try{for(const width of [1440,390]){
   const page=await browser.newPage({viewport:{width,height:950}});page.setDefaultTimeout(30000);let requests=0;const errors=[];
   page.on('request',r=>{if(r.url().includes('/genome-locus?'))requests++;});page.on('pageerror',e=>errors.push(e.message));
   await page.goto(url);assert.equal(await page.locator('header h1').innerText(),'SVLink');
   assert.equal(await page.evaluate(()=>getComputedStyle(document.body).backgroundColor),'rgb(255, 255, 255)');
   await page.locator('[data-view="variants"]').click();await page.locator('[data-genome]').first().waitFor();
   assert.equal(requests,0,'No locus data request before click');
   const started=performance.now();await page.locator('[data-genome]').first().click();await page.locator('#genomeCanvas svg').waitFor();assert.equal(requests,1);
   const tracks=await page.locator('#genomeResource option').evaluateAll(n=>n.map(x=>({id:x.value,label:x.textContent})));
   for(const rid of ['gene','refseq','ucsc_segdup','ucsc_rmsk','gnomad_sv','1000g_sv','hgsvc3_insdel','encode'])assert.ok(tracks.some(t=>t.id===rid),'Missing interval track '+rid);
   await page.locator('#genomeResource').selectOption('encode');await page.waitForFunction(()=>document.querySelector('#genomeCanvas svg')?.textContent.includes('EH38E'));
   assert.ok(await page.locator('#genomeCanvas [data-genome-record]').count()<=100);
   await page.locator('#genomeCanvas [data-genome-record]').first().click();await page.locator('.reference-locus-svg').waitFor();await page.locator('#modalContent th').filter({hasText:'cCREClass'}).waitFor({state:'attached'});await page.locator('#modalContent details').first().evaluate(n=>{n.open=true;});
   await page.screenshot({path:path.join(output,name+'-'+width+'-genome.png')});
   await page.getByRole('button',{name:'Close dialog'}).click();await page.locator('[data-genome]').first().click();await page.locator('#genomeCanvas svg').waitFor();
   await page.locator('#genomeResource').selectOption('hgsvc3_inv');await page.waitForFunction(()=>document.querySelector('#genomeStatus')?.textContent.includes('No retained'));
   assert.deepEqual(errors,[]);results.push({engine:name,width,tracks:tracks.length,lazy:true,cCREDetails:true,zeroHit:true,milliseconds:performance.now()-started,status:'PASSED'});await page.close();
  }}finally{await browser.close();}
 }
 fs.writeFileSync(path.join(output,'validation.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results,null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
