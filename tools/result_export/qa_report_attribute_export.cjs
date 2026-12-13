const {chromium,webkit}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {spawnSync}=require('node:child_process');
const assert=require('node:assert/strict');

(async()=>{
  const root=path.resolve(process.argv[2]);
  const url=process.argv[3]||pathToFileURL(path.join(root,'annotation/export/index.html')).href;
  const database=path.resolve(process.argv[4]||path.join(root,'annotation/results.sqlite'));
  const output=path.join(root,'attribute-export-qa');fs.mkdirSync(output,{recursive:true});
  const columns=process.env.QA_ANNOTATION_COLUMNS?JSON.parse(process.env.QA_ANNOTATION_COLUMNS):[{resourceId:'gnomad_sv',attribute:'ID'},{resourceId:'gnomad_sv',attribute:'AF'},{resourceId:'clinvar',attribute:'CLNSIG'}];
  if(url.startsWith('http')&&!process.env.QA_ANNOTATION_COLUMNS)columns.push({resourceId:'phylop',attribute:'mean'},{resourceId:'phastcons',attribute:'coverage'});
  const checks=[];
  for(const [engineName,engine]of [['chromium',chromium],['webkit',webkit]]){
    const browser=await engine.launch(engineName==='chromium'&&process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{});
    try{
      for(const width of [1440,390]){
        const page=await browser.newPage({viewport:{width,height:950},acceptDownloads:true});page.setDefaultTimeout(30000);
        const errors=[];page.on('pageerror',e=>errors.push(e.message));
        await page.goto(url);
        await page.locator('[data-view="variants"]').click();
        await page.locator('#variantTable tbody tr').first().waitFor();
        let selectedKeys;
        if(url.startsWith('http')){
          await page.locator('#query').fill('DUP00123SUR');
          await page.waitForFunction(()=>document.querySelectorAll('#variantTable tbody tr').length===1);
          const first=page.locator('#variantTable [data-variant]').first();
          selectedKeys=[await first.getAttribute('data-variant')];
          const id=await first.innerText();
          await page.locator('#query').fill(id);
          await page.waitForFunction(()=>document.querySelectorAll('#variantTable tbody tr').length===1);
        }
        await page.locator('#export').click();
        const dialog=page.locator('#annotationExportDialog');await dialog.waitFor();
        for(const {resourceId,attribute} of columns){
          await page.locator('#annotationExportResource').selectOption(resourceId);
          await page.locator('#annotationExportSearch').fill(attribute);
          await page.locator('#annotationExportAttributes [data-attribute="'+attribute+'"]').check();
        }
        const separator=width===1440?',':'|';
        await page.locator('#annotationExportSeparator').fill(separator);
        assert.equal(await page.locator('#annotationExportColumns li').count(),columns.length);
        const bounds=await dialog.boundingBox();assert.ok(bounds.x>=0&&bounds.width<=width);
        await page.screenshot({path:path.join(output,engineName+'-'+width+'-dialog.png')});
        const started=performance.now();
        const downloaded=page.waitForEvent('download',{timeout:180000});
        await page.locator('#annotationExportPrepare').click();
        const download=await downloaded;
        assert.ok(download.suggestedFilename().endsWith('.tsv.gz'));
        const actual=path.join(output,engineName+'-'+width+'.tsv.gz');await download.saveAs(actual);
        const request={columns:['variantKey','id'],annotationColumns:columns,separator,...(selectedKeys?{variantKeys:selectedKeys}:{})};
        const script=`import sys,json,gzip,csv
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from export_results import export_table
actual,database,out,request,root=sys.argv[2:]
request=json.loads(request)
score_source=None
if (Path(root)/'conservation.sqlite').exists():
 manifest=json.loads((Path(root)/'export/data/manifest.json').read_text())
 score_source=dict(path=Path(root)/'conservation.sqlite',resources=manifest['specializedResources'])
expected=export_table(Path(database),Path(out),'tsv.gz',request,score_source=score_source)
with gzip.open(actual,'rt') as s: a=list(csv.DictReader(s,delimiter='\\t'))
with gzip.open(expected,'rt') as s: b=list(csv.DictReader(s,delimiter='\\t'))
fields=['Input record key',*list(a[0])[-len(request['annotationColumns']):]]
assert [[r[f] for f in fields] for r in a]==[[r[f] for f in fields] for r in b], 'Browser/exporter projection mismatch'
assert len(a)>0
first=a[0]
print(json.dumps(dict(rows=len(a),annotationColumns=fields[1:],gnomadRecords=len(first['gnomAD@ID'].split(request['separator'])),firstAF=first['gnomAD@AF'].split(request['separator'])[:3])))`;
        const result=spawnSync('python3',['-c',script,__dirname,actual,database,path.join(output,engineName+'-'+width+'-expected'),JSON.stringify(request),root],{encoding:'utf8',maxBuffer:1024*1024});
        assert.equal(result.status,0,result.stdout+result.stderr);
        const detail=JSON.parse(result.stdout.trim());
        if(selectedKeys){
          assert.equal(detail.rows,selectedKeys.length,'Export must preserve the selected input records');
          if(!process.env.QA_ANNOTATION_COLUMNS)assert.equal(detail.gnomadRecords,352,'Compact report must export all 352 gnomAD matches');
        }else assert.equal(detail.rows,1000,'Export must include all 1000 rows beyond current page');
        assert.deepEqual(errors,[]);
        checks.push({engine:engineName,width,separator,seconds:(performance.now()-started)/1000,...detail,errors,status:'PASSED'});
        console.log('PASS '+engineName+' '+width+' rows='+detail.rows+' separator='+separator);
        await page.close();
      }
    }finally{await browser.close();}
  }
  fs.writeFileSync(path.join(output,'validation.json'),JSON.stringify(checks,null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
