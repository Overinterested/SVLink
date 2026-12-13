const {chromium,webkit}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');

(async()=>{
  const root=path.resolve(process.argv[2]);
  const output=path.join(root,'attribute-fix-browser');fs.mkdirSync(output,{recursive:true});
  const results=[];
  for(const [name,engine]of [['chromium',chromium],['webkit',webkit]]){
    const browser=await engine.launch(name==='chromium'&&process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
    try{
      for(const width of [1440,390]){
        const page=await browser.newPage({viewport:{width,height:950}});page.setDefaultTimeout(30000);
        const errors=[];page.on('pageerror',e=>errors.push(e.message));
        await page.goto(pathToFileURL(path.join(root,'annotation/export/index.html')).href);
        await page.locator('[data-view="variants"]').click();
        await page.locator('#variantTable tbody tr').first().waitFor();
        await page.locator('#pageSize').selectOption('100');
        await page.waitForFunction(()=>document.querySelectorAll('#variantTable tbody tr').length===100);
        for(const [label,field]of [['ENCODE cCRE','cCREClass'],['1000G SV','POPMAX_AF'],['HGSVC3 INS/DEL','REF_TRF']]){
          await page.locator('#resource').selectOption(label);
          const column=page.locator('[data-search="resource:'+label+'"]').locator('..');
          const index=await column.evaluate(n=>[...n.parentElement.children].indexOf(n));
          const button=page.locator('#variantTable tbody tr').locator('td').nth(index).locator('[data-record],[data-resource-record]').first();
          await button.waitFor();const id=await button.innerText();await button.click();
          await page.locator('#modalContent th').filter({hasText:new RegExp('^'+field+'$')}).waitFor({state:'attached'});
          const text=await page.locator('#modalContent').innerText();assert.ok(text.includes(id));
          const original=await page.locator('#modalContent pre').allTextContents();
          assert.ok(original.every(s=>!s.includes('GT:')&&!/\s[0-9.]\|[0-9.]/.test(s)));
          await page.locator('#modalContent details').evaluateAll(nodes=>nodes.forEach(n=>n.open=true));
          await page.screenshot({path:path.join(output,name+'-'+width+'-'+field+'.png')});
          await page.getByRole('button',{name:'Close dialog'}).click();
          results.push({engine:name,width,resource:label,field,recordId:id,status:'PASSED'});
        }
        assert.deepEqual(errors,[]);await page.close();
      }
    }finally{await browser.close();}
  }
  fs.writeFileSync(path.join(output,'validation.json'),JSON.stringify(results,null,2));
  console.log('PASS '+results.length+' actual record detail checks');
})().catch(e=>{console.error(e);process.exitCode=1;});
