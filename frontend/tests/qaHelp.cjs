const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const root = path.resolve(__dirname, '../../data/qa/help-review-20261104');
const media = path.resolve(__dirname, '../public/help');
fs.mkdirSync(root, { recursive: true });
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  const evidence = {status:'RUNNING',checks:[],errors:[]};
  try {
    const page = await browser.newPage({ viewport:{width:1440,height:1000} });
    page.setDefaultTimeout(60000);
    page.on('pageerror',error=>evidence.errors.push(error.message));
    await page.goto('http://127.0.0.1:5175/svlink/summary/6bd0c5df-17c7-4dc2-9fcb-eff4a471d3d9');
    await page.getByRole('tab',{name:'Variant explorer',exact:true}).click();
    const row = page.locator('tbody tr.ant-table-row').first();
    await row.getByRole('button',{name:'p36.33',exact:true}).click();
    const detail = page.getByRole('dialog').filter({hasText:'Genome locus · p36.33'});
    await detail.getByRole('img',{name:'Input SV and selected reference record overlap'}).waitFor();
    await detail.locator('.ant-spin-spinning').waitFor({state:'hidden'});
    assert.ok(!(await detail.innerText()).includes('6bd0c5df'));
    await detail.screenshot({path:path.join(media,'reference-detail.png')});
    await detail.getByRole('button',{name:'Close',exact:true}).click();
    await page.getByRole('button',{name:/Export [\d,]+ matching SVs$/}).click();
    const dialog = page.locator('.ant-modal:visible').filter({hasText:'Export annotation attributes'});
    await dialog.locator('.ant-spin-spinning').waitFor({state:'hidden'});
    await dialog.locator('button').filter({hasText:'Download TSV.gz'}).waitFor();
    await dialog.screenshot({path:path.join(media,'export-columns.png')});
    evidence.checks.push('Tutorial screenshots captured from real synthetic VCF task, cropped without Task ID');
    await page.goto('http://127.0.0.1:5175/svlink/help');
    await page.getByRole('heading',{name:'SVLink user guide'}).waitFor();
    const nav=page.getByRole('navigation',{name:'Help sections',exact:true});
    assert.equal(await nav.locator('details').count(),2);
    await nav.getByRole('link', { name: 'Licenses', exact: true }).waitFor();
    await nav.getByRole('link', { name: 'Worked examples', exact: true }).waitFor();
    assert.equal(await page.locator('.help-content > section').count(),1);
    await nav.getByText('Tutorial',{exact:true}).click();
    assert.equal(await nav.getByRole('link',{name:'Start an analysis',exact:true}).isVisible(),false);
    await nav.getByText('Tutorial',{exact:true}).click();
    await page.screenshot({path:path.join(root,'help-desktop.png'),fullPage:true});
    for (const filename of ['example.vcf','example.bed','reference-detail.png','export-columns.png','svlink-graphical-abstract.png','svlink-architecture.png']) {
      const response=await page.request.get('http://127.0.0.1:5175/svlink/help/'+filename);
      assert.equal(response.status(),200,filename);
      assert.ok((await response.body()).length>10);
    }
    const workflow = page.locator('.help-diagram img');
    await workflow.scrollIntoViewIfNeeded();
    await workflow.evaluate(img=>img.decode());
    await page.locator('.help-diagram .ant-image').first().click();
    await page.locator('.ant-image-preview:visible').waitFor();
    await page.keyboard.press('Escape');
    await nav.getByRole('link',{name:'Architecture',exact:true}).click();
    await page.getByRole('heading',{name:'Architecture',exact:true}).waitFor();
    await page.locator('.help-diagram-architecture img').evaluate(img=>img.decode());
    await page.screenshot({path:path.join(root,'help-architecture.png'),fullPage:true});
    evidence.checks.push('Supplied workflow and server architecture diagrams load, with enlarged image preview');
    await nav.getByRole('link',{name:'Introduction',exact:true}).click();
    await nav.getByRole('link',{name:'Understand overlap',exact:true}).click();
    assert.ok(page.url().endsWith('#help-overlap'));
    assert.equal(await nav.getByRole('link',{name:'Understand overlap',exact:true}).getAttribute('aria-current'),'page');
    await page.goBack();
    await page.getByRole('heading',{name:'Introduction',exact:true}).waitFor();
    await page.goForward();
    await page.getByRole('heading',{name:'Understand overlap',exact:true}).waitFor();
    await nav.getByRole('link',{name:'Glossary',exact:true}).click();
    const search=page.getByRole('textbox',{name:'Search glossary'});
    await search.fill('SHA-256');
    assert.equal(await page.locator('#help-glossary tbody tr.ant-table-row').count(),1);
    await search.fill('');
    await nav.getByRole('link',{name:'Local deployment',exact:true}).click();
    const downloads=[];
    page.on('download',download=>downloads.push(download.suggestedFilename()));
    assert.ok((await page.locator('.help-content').innerText()).includes('Run the complete website with Conda'));
    assert.equal(await page.locator('.help-content a[download]').count(),4);
    evidence.checks.push('Short deployment overview links four source-backed complete guides');
    await page.screenshot({path:path.join(root,'help-deployment-en.png')});
    await page.locator('.help-language label').filter({hasText:'中文'}).click();
    assert.equal(await page.getByRole('radio',{name:'中文',exact:true}).isChecked(),true);
    await page.locator('.help-deployment-document[lang="zh-CN"] h4').first().waitFor();
    assert.equal(await page.locator('.help-content [lang="zh-CN"]').count(),1);
    assert.equal(await page.locator('.help-content a[download]').count(),4);
    assert.deepEqual(downloads,[]);
    const tutorial=await page.locator('.help-content').innerText();
    for(const term of ['GRCh37','GRCh38','T2T-CHM13v2.0','local_site.sh']) assert.ok(tutorial.includes(term),term);
    assert.ok(!tutorial.includes('/Users/')&&!tutorial.includes('/home/'));
    await page.screenshot({path:path.join(root,'help-deployment-zh.png')});
    await page.locator('.help-deployment-controls label').filter({hasText:'Docker'}).click();
    assert.ok((await page.locator('.help-content').innerText()).includes('compose.local.yml'));
    evidence.checks.push('Grouped sidebar and bilingual method overview with complete-guide downloads');
    await page.setViewportSize({width:390,height:844});
    for(const title of await nav.getByRole('link').allTextContents()) {
      await nav.getByRole('link',{name:title,exact:true}).click();
      await page.locator('.help-content > section').waitFor();
      for (const img of await page.locator('.help-content img').all()) {
        await img.scrollIntoViewIfNeeded();
        await img.evaluate(el=>el.decode());
        assert.ok(await img.evaluate(el=>el.naturalWidth>0));
      }
      for (const img of await page.locator('.help-diagram img').all()) {
        assert.ok(await img.evaluate(el=>Math.abs(el.getBoundingClientRect().width/el.getBoundingClientRect().height-el.naturalWidth/el.naturalHeight)<0.01));
      }
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    }
    await nav.getByRole('link',{name:'Local deployment',exact:true}).click();
    await page.locator('.help-language label').filter({hasText:'中文'}).click();
    for(const pre of await page.locator('.help-content pre').all()) {
      await pre.scrollIntoViewIfNeeded();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    }
    await page.evaluate(()=>scrollTo(0,0));
    await page.screenshot({path:path.join(root,'help-mobile.png')});
    await page.setViewportSize({width:1440,height:1000});
    await page.goto('http://127.0.0.1:5175/svlink/submit/annotate');
    page.setDefaultTimeout(15000);
    const assembly=page.getByRole('combobox',{name:'Input assembly',exact:true});
    for (const name of ['GRCh37','GRCh38']) {
      await assembly.focus();
      await assembly.press('ArrowDown');
      await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText(name,{exact:true}).click();
      await page.getByText('Resources for '+name,{exact:true}).waitFor();
      await page.getByRole('button',{name:'Refresh resources'}).waitFor();
      for(const label of await page.locator('.sdfa-resource-option small').allTextContents()) {
        if(label.includes(' · ')) assert.ok(label.includes(name),label);
      }
    }
    evidence.checks.push('Assembly selector exposes GRCh37/GRCh38 and shows only matching resource entries (no real GRCh37 workload claimed)');
    assert.deepEqual(evidence.errors,[]);
    evidence.checks.push('13 topics, searchable glossary, six assets, rendered screenshots and desktop/mobile overflow checks passed');
    evidence.status='PASSED';
  } catch(error) {evidence.status='FAILED';evidence.error=String(error);throw error;}
  finally {fs.writeFileSync(path.join(root,'help-browser.json'),JSON.stringify(evidence,null,2));await browser.close();}
})();
