const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const { gzipSync, gunzipSync } = require('node:zlib');
const out = path.resolve(__dirname, '../../data/qa/annotation-export-20261029');
fs.mkdirSync(out, { recursive: true });
const resources = [{id:'gnomad_sv',label:'gnomAD',category:'known_sv',exportAttributes:['AF']},{id:'encode',label:'ENCODE',category:'regulatory',exportAttributes:['class']}];
const hits = Array.from({length:4},(_,i)=>({recordKey:`g${i}`,recordId:`gnomAD-${i}`,resourceId:'gnomad_sv',resource:'gnomAD',referenceCoordinates:{chrom:'1',start:100+i,end:200+i},parsedAttributes:{AF:String((i+1)/10)}}));
for (const hit of hits) Object.assign(hit.parsedAttributes,Object.fromEntries(Array.from({length:20},(_,i)=>[`source_attribute_${i}`,String(i)])));
const variant = {variantKey:'v1',id:'SV-1',chrom:'1',start:100,end:200,length:101,type:'DEL',annotations:[...hits.slice(0,3),{recordKey:'e1',recordId:'ENCODE-1',resourceId:'encode',resource:'ENCODE'}],resourceSummaries:{gnomAD:{count:4,previewCount:3},ENCODE:{count:1,previewCount:1}}};

(async()=>{
  const checks=[];
  for (const [engineName, engine] of [['chromium',chromium],['webkit',webkit]]) {
    console.log('Checking',engineName);
    const browser=await engine.launch(engineName==='chromium' && process.env.CHROMIUM_EXECUTABLE ? {executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
    let server;
    try {
      const page=await browser.newPage({viewport:{width:1440,height:1000},acceptDownloads:true,reducedMotion:'reduce'});
      const errors=[],exports=[],recordRequests=[];let rejectDownload=false,zeroHits=false;
      page.on('pageerror',e=>errors.push(e.message));
      await page.route('**/fonts.googleapis.com/**',r=>r.abort());
      // Use a real HTTP attachment, including in WebKit, rather than an intercepted navigation.
      server=http.createServer(async (req,res)=>{
        const u=new URL(req.url,'http://127.0.0.1');let data;
        if(!u.pathname.startsWith('/svlink/api/v1/')) {
          const dist=path.resolve(__dirname,'../dist');
          let file=path.resolve(dist,'.'+u.pathname.replace(/^\/svlink/,''));
          if(!file.startsWith(dist+path.sep)||!fs.existsSync(file)||fs.statSync(file).isDirectory())file=path.join(dist,'index.html');
          res.setHeader('Content-Type',({'.js':'application/javascript','.css':'text/css','.html':'text/html','.svg':'image/svg+xml','.png':'image/png'})[path.extname(file)]||'application/octet-stream');
          return fs.createReadStream(file).pipe(res);
        }
        if(u.pathname.endsWith('/exports/stream')) {
          if(rejectDownload) { res.writeHead(429,{'Content-Type':'application/json'});return res.end(JSON.stringify({message:'Stream export capacity is full; retry shortly'})); }
          let body='';for await(const chunk of req)body+=chunk;
          const request=JSON.parse(new URLSearchParams(body).get('request')); exports.push(request);
          const text=request.kind==='references'?'recordId\tAF\ngnomAD-0\t0.1\ngnomAD-1\t0.2\ngnomAD-2\t0.3\ngnomAD-3\t0.4\n':`id\tgnomAD@AF\nSV-1\t0.1${request.separator}0.2${request.separator}0.3${request.separator}0.4\n`;
          console.log(engineName,'stream request',request.kind);
          res.writeHead(200,{'Content-Type':'application/gzip','Content-Disposition':'attachment; filename="annotation.tsv.gz"'});
          const gzip=gzipSync(text);res.write(gzip.subarray(0,10));return setImmediate(()=>res.end(gzip.subarray(10)));
        }
        if(u.pathname.endsWith('/exports') && req.method==='POST') { errors.push('Unexpected artifact export');res.writeHead(500);return res.end(); }
        if(u.pathname.endsWith('/overview')) data={variantCount:2,annotationHitCount:zeroHits?0:5,geneCount:0,knownSvCount:4,passCount:2,meanLength:101,annotationResources:['gnomad_sv','encode'],resourceCounts:{gnomAD:4,ENCODE:1},svTypeCounts:{DEL:2},chromosomeCounts:{'1':2},lengthBins:{small:2}};
        else if(u.pathname.endsWith('/manifest')) data={};
        else if(u.pathname.endsWith('/resource-runs')) data=resources.map(r=>({...r,status:'SUCCEEDED',selected:true,retainedHitCount:4}));
        else if(u.pathname.endsWith('/resources')) data=resources;
        else if(u.pathname.endsWith('/variants')) data={items:[variant],total:u.searchParams.get('annotatedOnly')==='true'?1:2};
        else if(u.pathname.endsWith('/exports/fields')) data=resources.map(r=>({resourceId:r.id,label:r.label,attributes:['ID',...r.exportAttributes],complete:true}));
        else if(u.pathname.endsWith('/reference-records')) { recordRequests.push(Object.fromEntries(u.searchParams)); data={items:hits,total:4,page:1,pageSize:25}; }
        else if(u.pathname.includes('/annotations/gnomad_sv/')) data=hits.find(h=>u.pathname.endsWith('/'+h.recordKey));
        else if(u.pathname.endsWith('/dbnsfp/fields')) data={available:false,status:'NOT_SELECTED',fields:[]};
        else if(u.pathname.endsWith('/dbnsfp/summary')) data={status:'NOT_SELECTED',items:[]};
        else data={taskId:'export-qa',status:'COMPLETED'};
        res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));
      });
      await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
      await page.goto(`http://127.0.0.1:${server.address().port}/svlink/summary/export-qa`);
      await page.getByRole('tab',{name:'Variant explorer',exact:true}).click();
      const initial=page.getByRole('button',{name:/Export 2 matching SVs/});await initial.waitFor().catch(async e=>{console.error(await page.locator('body').innerText(),errors);throw e;});
      assert.equal(await page.getByText('Input AF not reported',{exact:true}).count(),0);
      assert.equal(await page.getByText('Sites-only input evidence',{exact:true}).count(),0);
      assert.equal(await page.getByText('Standard annotation hits',{exact:true}).count(),0);
      assert.match(await page.locator('body').innerText(),/Annotation hits/);
      assert.equal(await page.getByRole('button',{name:'View all records',exact:true}).count(),0);
      assert.equal(recordRequests.length,0,'Reference lists must load only on click');
      assert.equal(await page.getByRole('columnheader',{name:'Genome locus',exact:true}).count(),0);
      assert.equal(await page.getByRole('columnheader',{name:'dbNSFP · reference background',exact:true}).count(),0);
      await page.getByRole('button',{name:'+1 more',exact:true}).click();
      let dialog=page.getByRole('dialog');await dialog.getByRole('button',{name:'gnomAD-3',exact:true}).waitFor();
      const tableBody=dialog.locator('.ant-table-body');
      assert.ok(await tableBody.evaluate(el=>el.scrollWidth>el.clientWidth),'Reference table must overflow horizontally');
      await tableBody.evaluate(el=>{el.scrollLeft=el.scrollWidth;});
      assert.ok(await tableBody.evaluate(el=>el.scrollLeft>0),'Reference table must scroll horizontally');
      assert.ok(recordRequests.length>0);
      for (const request of recordRequests) assert.deepEqual(request,{resource:'gnomad_sv',page:'1',pageSize:'25'});
      assert.equal(await dialog.getByText('ENCODE-1',{exact:true}).count(),0);
      let downloadPromise=page.waitForEvent('download');await dialog.getByRole('button',{name:'Export All · TSV.gz',exact:true}).click();
      let download=await downloadPromise.catch(async e=>{console.error(engineName,page.url(),exports,errors);await page.screenshot({path:path.join(out,engineName+'-failure.png')});throw e;});assert.equal(await download.failure(),null);
      assert.deepEqual(exports.at(-1).filters,{variantKey:'v1',resource:'gnomad_sv'});assert.equal(exports.at(-1).kind,'references');assert.deepEqual(exports.at(-1).columns,[]);
      assert.equal(gunzipSync(fs.readFileSync(await download.path())).toString().trim().split('\n').length,5);
      await dialog.getByRole('button',{name:'Close',exact:true}).click();
      await page.getByRole('switch').first().click();
      await page.getByRole('button',{name:/Export 1 matching SVs/}).click();
      dialog=page.getByRole('dialog');await dialog.getByRole('button',{name:'Select all columns',exact:true}).waitFor();
      await dialog.getByRole('button',{name:'Reset selection',exact:true}).click();
      assert.equal(await dialog.getByRole('button',{name:/Download TSV.gz/}).isDisabled(),true);
      await dialog.getByRole('button',{name:'Select all columns',exact:true}).click();
      await dialog.getByRole('combobox',{name:'Export annotation resource'}).press('ArrowDown');
      await page.locator('.ant-select-item-option').filter({hasText:'gnomAD'}).click();
      const resourceAll=dialog.getByRole('checkbox',{name:'Select all attributes for current resource'});
      assert.equal(await resourceAll.isChecked(),true);
      await resourceAll.uncheck();
      const selectedTags=dialog.getByLabel('Selected export columns').locator('.ant-tag');
      assert.equal(await selectedTags.count(),2,'Resource reset must preserve the other resource columns');
      for(const text of await selectedTags.allTextContents())assert.match(text,/ENCODE@/);
      await resourceAll.check();
      assert.equal(await selectedTags.count(),4,'Resource All must restore attributes without duplicates');
      await dialog.getByLabel('Selected export columns').locator('.ant-tag').filter({hasText:'gnomAD@ID'}).locator('.ant-tag-close-icon').click();
      assert.equal(await resourceAll.evaluate(el=>el.indeterminate),true);
      await resourceAll.check();
      assert.equal(await resourceAll.isChecked(),true);
      assert.equal(await selectedTags.count(),4);
      await page.waitForFunction(()=>Array.from(document.querySelectorAll('.ant-modal')).every(el=>getComputedStyle(el).opacity==='1' && getComputedStyle(el).transform==='none'));
      await page.screenshot({path:path.join(out,`${engineName}-columns.png`)});
      downloadPromise=page.waitForEvent('download');await dialog.getByRole('button',{name:/Download TSV.gz/}).click();download=await downloadPromise;
      assert.equal(await download.failure(),null);
      const full=exports.at(-1);assert.equal(full.kind,'variants');assert.equal(full.filters.annotatedOnly,true);assert.equal(full.separator,',');assert.equal(full.annotationColumns.length,4);assert.ok(full.columns.includes('genes'));
      await page.getByRole('button',{name:/Export 1 matching SVs/}).click();dialog=page.getByRole('dialog');
      await dialog.getByRole('button',{name:'Reset selection',exact:true}).click();
      await page.waitForFunction(()=>Array.from(document.querySelectorAll('.ant-modal')).every(el=>getComputedStyle(el).opacity==='1' && getComputedStyle(el).transform==='none'));
      await dialog.locator('label.ant-checkbox-wrapper').filter({hasText:/^SV ID$/}).click();
      await page.waitForFunction(()=>document.querySelector('.ant-modal input[value="id"]')?.checked);
      await dialog.getByRole('combobox',{name:'Export annotation resource'}).press('ArrowDown');
      await page.locator('.ant-select-item-option').filter({hasText:'gnomAD'}).click();
      await dialog.getByRole('combobox',{name:'Export annotation attributes'}).click();
      await page.locator('.ant-select-item-option').filter({hasText:/^AF$/}).click();
      await dialog.getByRole('textbox',{name:'Matched record separator'}).fill('|');
      downloadPromise=page.waitForEvent('download');await dialog.getByRole('button',{name:/Download TSV.gz/}).click();download=await downloadPromise;
      assert.equal(await download.failure(),null);
      assert.deepEqual(exports.at(-1).columns,['id']);assert.deepEqual(exports.at(-1).annotationColumns,[{resourceId:'gnomad_sv',attribute:'AF'}]);assert.equal(exports.at(-1).separator,'|');
      assert.equal(gunzipSync(fs.readFileSync(await download.path())).toString(),'id\tgnomAD@AF\nSV-1\t0.1|0.2|0.3|0.4\n');
      assert.equal(page.url().endsWith('/svlink/summary/export-qa'),true);
      rejectDownload=true;
      await page.getByRole('button',{name:/Export 1 matching SVs/}).click();
      await page.getByRole('dialog').getByRole('button',{name:/Download TSV.gz/}).click();
      await page.getByText('Stream export capacity is full; retry shortly',{exact:true}).waitFor();
      assert.equal(page.url().endsWith('/svlink/summary/export-qa'),true,'Rejected downloads must preserve the current page and filters');
      assert.equal(await page.getByText('File size will be available after preparation.',{exact:false}).count(),0);
      zeroHits=true;await page.reload();
      await page.getByText('No overlap annotation hits were reported for the selected resources.',{exact:false}).waitFor();
      assert.equal((await page.locator('body').innerText()).includes('dbNSFP'),false,'Unselected dbNSFP must not appear in zero-hit overview');
      await page.getByRole('tab',{name:'Conservation background',exact:true}).click();
      assert.equal((await page.locator('body').innerText()).includes('dbNSFP'),false,'Unselected dbNSFP must not appear in conservation copy');
      assert.deepEqual(errors,[]);
      checks.push({engine:engineName,status:'PASSED',checks:['AF controls removed','matching export count','all columns/reset','selected attribute stream','custom separator','resource-only lazy matches','resource Export All','no async artifact dialog','429 preserves page and reports error'],downloads:exports});
    }finally{await browser.close();if(server)await new Promise(resolve=>server.close(resolve));}
  }
  fs.writeFileSync(path.join(out,'validation.json'),JSON.stringify(checks,null,2));console.log(JSON.stringify(checks,null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
