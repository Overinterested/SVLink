'use strict';
(() => {
  const virtual=['ID','CHROM','START','END','SVTYPE'];
  const escapeHtml=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function attributes(record){
    const result=Array.isArray(record.fields)?Object.fromEntries(record.fields.map(f=>[f.field,f.value])):{...(record.fields||{})};
    delete result.attributes;
    Object.assign(result,record.parsedAttributes||{});
    const c=record.referenceCoordinates||{};
    return {...result,ID:record.recordId,CHROM:c.chrom,START:c.start,END:c.end,SVTYPE:record.referenceType||result.SVTYPE};
  }
  function token(value,separator){
    if(value==null||value==='')return '.';
    const text=typeof value==='object'||typeof value==='boolean'?JSON.stringify(value):String(value);
    return [...text].map(c=>c==='\t'?'\\t':c==='\r'?'\\r':c==='\n'?'\\n':c==='\\'||separator.includes(c)?'\\'+c:c).join('');
  }
  function validSeparator(value){return typeof value==='string'&&[...value].length>=1&&[...value].length<=8&&!/[\x00-\x1f\x7f\\]/.test(value);}
  function order(a,b){
    const x=a.sourceEccRow??a.occurrence,y=b.sourceEccRow??b.occurrence;
    if(x==null&&y!=null)return 1;if(y==null&&x!=null)return -1;
    const ax=BigInt(x??0),by=BigInt(y??0);
    const ak=String(a.recordKey),bk=String(b.recordKey);
    return ax<by?-1:ax>by?1:ak<bk?-1:ak>bk?1:0;
  }
  function project(records,columns,separator){
    const unique=[...new Map(records.map(r=>[r.recordKey,r])).values()].sort(order);
    return columns.map(c=>{
      const matched=unique.filter(r=>r.resourceId===c.resourceId);
      return matched.length?matched.map(r=>token(attributes(r)[c.attribute],separator)).join(separator):'.';
    });
  }
  function cell(value){const text=String(value??'').replace(/[\t\r\n]/g,' ');return /^[=+@]/.test(text)?"'"+text:text;}
  function tsvRow(values){return values.map(v=>{const s=cell(v);return /["\t\r\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;}).join('\t')+'\n';}
  const api={attributes,token,validSeparator,project,order,tsvRow};
  if(typeof module!=='undefined')module.exports=api;
  if(typeof window==='undefined')return;
  let choices=[],separator=',',registry=[],hooks,rows=[],busy=false;
  const $=id=>document.getElementById(id),esc=escapeHtml;
  async function request(path,options={}){
    const config=window.__SVLINK_EXPORT_API__;
    const response=await fetch(config.base+path,{...options,headers:{'X-SVLINK-Export-Token':config.token,'Content-Type':'application/json',...(options.headers||{})}});
    if(!response.ok){const body=await response.json();throw new Error(body.error||'Export failed');}
    return response;
  }
  function message(value){$('annotationExportError').textContent=value||'';}
  function renderChoices(){
    $('annotationExportColumns').innerHTML=choices.map((c,i)=>'<li><span>'+esc((registry.find(r=>r.resourceId===c.resourceId)?.label||c.resourceId)+'@'+c.attribute)+'</span><button type="button" data-up="'+i+'" title="Move column up" aria-label="Move column up" '+(i===0?'disabled':'')+'>&#8593;</button><button type="button" data-down="'+i+'" title="Move column down" aria-label="Move column down" '+(i===choices.length-1?'disabled':'')+'>&#8595;</button><button type="button" data-remove="'+i+'" title="Remove column" aria-label="Remove column">&times;</button></li>').join('');
    $('annotationExportPrepare').disabled=busy||!choices.length||!validSeparator(separator)||(!hooks.complete&&!window.__SVLINK_EXPORT_API__);
    document.querySelectorAll('#annotationExportColumns [data-remove]').forEach(b=>b.onclick=()=>{choices.splice(Number(b.dataset.remove),1);renderChoices();renderAttributes();});
    for(const [attr,delta]of [['up',-1],['down',1]])document.querySelectorAll('#annotationExportColumns [data-'+attr+']').forEach(b=>b.onclick=()=>{const i=Number(b.dataset[attr]);[choices[i],choices[i+delta]]=[choices[i+delta],choices[i]];renderChoices();});
  }
  function add(resourceId,attribute){
    if(!attribute.trim()||attribute.length>256||/[\x00-\x1f\x7f]/.test(attribute))throw new Error('Enter a valid source attribute name');
    if(!choices.some(c=>c.resourceId===resourceId&&c.attribute===attribute)){
      if(choices.length>=100)throw new Error('Select at most 100 annotation attributes');
      choices.push({resourceId,attribute});
    }
    renderChoices();
  }
  function renderAttributes(){
    const r=registry.find(r=>r.resourceId===$('annotationExportResource').value);
    const q=$('annotationExportSearch').value.toLowerCase();
    $('annotationExportAttributes').innerHTML=(r?.attributes||[]).filter(a=>a.toLowerCase().includes(q)).map(a=>'<label><input type="checkbox" data-attribute="'+esc(a)+'" '+(choices.some(c=>c.resourceId===r.resourceId&&c.attribute===a)?'checked':'')+'> '+esc(a)+'</label>').join('')||'<p>No matching attributes</p>';
    $('annotationExportCustom').hidden=!r||r.complete;
    document.querySelectorAll('[data-attribute]').forEach(input=>input.onchange=()=>{
      try{if(input.checked)add(r.resourceId,input.dataset.attribute);else{choices=choices.filter(c=>c.resourceId!==r.resourceId||c.attribute!==input.dataset.attribute);renderChoices();}message('');}
      catch(error){input.checked=false;message(error.message);}
    });
  }
  async function localLines(columns){
    if(!hooks.complete)throw new Error('This compact report needs its complete task index. Open it through serve_report.py to export every match.');
    const base=hooks.inputColumns();
    let index=-1;
    return new ReadableStream({async pull(controller){
      try{
        if(index===-1){controller.enqueue(new TextEncoder().encode(tsvRow([...base.map(c=>c[1]),...columns.map(c=>(registry.find(r=>r.resourceId===c.resourceId)?.label||c.resourceId)+'@'+c.attribute)])));index=0;return;}
        if(index>=rows.length){controller.close();return;}
        const batch=rows.slice(index,index+25);
        await hooks.hydrate(batch);
        const lines=[];
        for(const v of batch){
          const matches=(v.annotations||[]).filter(h=>columns.some(c=>c.resourceId===h.resourceId));
          const records=[];
          for(const hit of matches){
            await hooks.loadScript(hit.detailAsset||'assets/annotation-details/'+hit.detailKey+'.js');
            const full=window.__SVLINK_ANNOTATION_DETAILS__?.[hit.detailKey];
            if(!full)throw new Error('Complete annotation detail is missing: '+hit.recordId);
            records.push(full);
          }
          lines.push(tsvRow([...base.map(([key])=>key==='variantKey'?v.variantKey:hooks.value(v,key)),...project(records,columns,separator)]));
        }
        index+=batch.length;
        $('annotationExportProgress').textContent='Preparing '+index.toLocaleString()+' / '+rows.length.toLocaleString()+' SVs';
        controller.enqueue(new TextEncoder().encode(lines.join('')));
      }catch(error){controller.error(error);}
    }});
  }
  function download(blob){
    const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;
    a.download=(hooks.taskId||'svlink')+'-filtered.tsv.gz';a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
  }
  async function prepare(){
    busy=true;renderChoices();message('');$('annotationExportProgress').textContent='Preparing export…';
    $('annotationExportDialog').querySelectorAll('input,select,button').forEach(el=>el.disabled=true);
    try{
      if(!validSeparator(separator))throw new Error('Use 1–8 printable characters, excluding backslash');
      if(window.__SVLINK_EXPORT_API__){
        const requestBody={columns:hooks.inputColumns().map(c=>c[0]),variantKeys:rows.map(v=>v.variantKey||v.id),annotationColumns:choices,separator};
        let job=await(await request('/exports',{method:'POST',body:JSON.stringify(requestBody)})).json();
        while(job.status==='QUEUED'||job.status==='RUNNING'){
          $('annotationExportProgress').textContent=job.status==='QUEUED'?'Export queued…':'Preparing all matched annotation records…';
          await new Promise(resolve=>setTimeout(resolve,500));job=await(await request('/exports/'+job.id)).json();
        }
        if(job.status!=='COMPLETED')throw new Error(job.error||'Export failed');
        download(await(await request('/exports/'+job.id+'/download')).blob());
      }else{
        if(typeof CompressionStream==='undefined')throw new Error('Gzip export requires a browser with CompressionStream, or the local export service.');
        const source=await localLines(choices);
        const blob=await new Response(source.pipeThrough(new CompressionStream('gzip'))).blob();
        download(blob);
      }
      $('annotationExportProgress').textContent='Exported '+rows.length.toLocaleString()+' SVs · '+choices.length+' annotation columns';
    }catch(error){message(error.message);$('annotationExportProgress').textContent='Export was not completed';}
    finally{busy=false;$('annotationExportDialog').querySelectorAll('input,select,button').forEach(el=>el.disabled=false);renderChoices();}
  }
  api.open=async options=>{
    if(busy)return;
    hooks=options;
    if(!$('annotationExportDialog')){
      const dialog=document.createElement('dialog');dialog.id='annotationExportDialog';dialog.setAttribute('aria-labelledby','annotationExportTitle');
      dialog.innerHTML='<form method="dialog"><h2 id="annotationExportTitle">Export annotation attributes</h2><button id="annotationExportClose" aria-label="Close export" title="Close export">&times;</button></form><p id="annotationExportScope"></p><div id="annotationExportError" role="alert"></div><div class="annotation-export-grid"><label>Annotation resource<select id="annotationExportResource" aria-label="Annotation resource"></select></label><label>Search attributes<input id="annotationExportSearch" type="search" aria-label="Search export attributes"></label></div><div id="annotationExportAttributes"></div><div id="annotationExportCustom" hidden><label>Source attribute<input id="annotationExportCustomName" aria-label="Source attribute"></label><button id="annotationExportAdd">Add attribute</button></div><label>Between matched records<input id="annotationExportSeparator" aria-label="Matched record separator" value="," maxlength="8"></label><h3>Output columns</h3><ol id="annotationExportColumns"></ol><p id="annotationExportProgress" role="status"></p><button id="annotationExportPrepare">Download TSV.gz</button>';
      document.body.append(dialog);
      dialog.addEventListener('cancel',event=>{if(busy)event.preventDefault();});
      $('annotationExportResource').onchange=()=>{$('annotationExportSearch').value='';renderAttributes();};
      $('annotationExportSearch').oninput=renderAttributes;
      $('annotationExportSeparator').oninput=event=>{separator=event.target.value;renderChoices();message(validSeparator(separator)?'':'Use 1–8 printable characters, excluding backslash');};
      $('annotationExportPrepare').onclick=prepare;
      $('annotationExportAdd').onclick=()=>{try{add($('annotationExportResource').value,$('annotationExportCustomName').value);$('annotationExportCustomName').value='';message('');}catch(error){message(error.message);}};
    }
    $('annotationExportDialog').showModal();message('');$('annotationExportProgress').textContent='Loading export attributes…';
    try{
      rows=await hooks.rows();
      registry=window.__SVLINK_EXPORT_API__?await(await request('/fields')).json():hooks.resources.map(r=>({resourceId:r.resourceId||r.id,label:r.label||r.name||r.id,
        attributes:[...new Set([...virtual,...(r.exportAttributes||[])])].sort(),complete:Array.isArray(r.exportAttributes)}));
      $('annotationExportScope').textContent=rows.length.toLocaleString()+' matching SVs · all matched records';
      $('annotationExportResource').innerHTML=registry.map(r=>'<option value="'+esc(r.resourceId)+'">'+esc(r.label)+'</option>').join('');
      choices=choices.filter(c=>registry.some(r=>r.resourceId===c.resourceId));
      $('annotationExportSeparator').value=separator;
      renderAttributes();renderChoices();$('annotationExportProgress').textContent='';
      if(!hooks.complete&&!window.__SVLINK_EXPORT_API__)message('This compact file contains representative records only. Open the local report service to export complete matches.');
    }catch(error){message(error.message);$('annotationExportPrepare').disabled=true;}
  };
  window.SVLINKAttributeExport=api;
})();
