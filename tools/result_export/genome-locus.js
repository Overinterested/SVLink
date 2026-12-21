'use strict';
(() => {
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function svg(payload,region){
    const v=payload.selectedSv,items=payload.items||[],same=c=>String(c).replace(/^chr/,'')===String(v.chrom).replace(/^chr/,'');
    const end=/^(INS|BND|TRA)$/.test(v.type)?v.start:v.end;
    const starts=[v.start,...items.filter(r=>same(r.chrom)).map(r=>r.start)],ends=[end,...items.filter(r=>same(r.chrom)).map(r=>/^(INS|BND|TRA)$/.test(r.type)?r.start:r.end)];
    const lo=Math.min(...starts),hi=Math.max(...ends),pad=Math.max(1,Math.round((hi-lo+1)*.03));
    const a=region?.start??Math.max(1,lo-pad),b=region?.end??hi+pad,W=1000,left=240,right=975,row=30,H=105+items.length*row,x=p=>left+(p-a)/Math.max(1,b-a+1)*(right-left);
    let out='<svg xmlns="http://www.w3.org/2000/svg" class="locus-svg" viewBox="0 0 '+W+' '+Math.max(150,H)+'" role="img" aria-label="Genome locus reference intervals"><text x="12" y="21">'+esc(v.chrom)+' · '+a.toLocaleString()+'–'+b.toLocaleString()+'</text>';
    for(let i=0;i<5;i++){const p=Math.round(a+(b-a)*i/4);out+='<text x="'+x(p)+'" y="43" font-size="11" text-anchor="'+(i===0?'start':i===4?'end':'middle')+'">'+p.toLocaleString()+'</text>';}
    const point=/^(INS|BND|TRA)$/.test(v.type),sx=x(Math.max(a,v.start)),ex=x(Math.min(b+1,end+1));
    out+='<text x="12" y="71">'+esc(v.id)+' · '+esc(v.type)+(point?' · anchor':'')+'</text><rect x="'+sx+'" y="56" width="'+Math.max(3,ex-sx)+'" height="18" fill="#cf687c"/><line x1="'+sx+'" x2="'+sx+'" y1="55" y2="'+H+'" stroke="#cf687c" stroke-dasharray="4 3"/>';
    items.forEach((r,i)=>{const y=94+i*row,title=r.recordId+'\n'+r.chrom+':'+r.start+'–'+r.end+'\n'+(r.type||r.feature||'Reference interval');out+='<g tabindex="0" data-genome-record="'+esc(r.recordKey)+'"><title>'+esc(title)+'</title><text x="12" y="'+(y+12)+'" font-size="11">'+esc(String(r.recordId).slice(0,30))+'</text>';
      if(same(r.chrom)&&r.end>=a&&r.start<=b){const start=Math.max(a,r.start),finish=/^(INS|BND|TRA)$/.test(r.type)?start:Math.min(b+1,r.end+1);out+='<rect x="'+x(start)+'" y="'+y+'" width="'+Math.max(3,x(finish)-x(start))+'" height="17" fill="'+(['DEL','DUP','INV'].includes(r.type)?{DEL:'#cf687c',DUP:'#9a78be',INV:'#648fba'}[r.type]:'#378f80')+'"/>';}
      else out+='<text x="'+left+'" y="'+(y+12)+'" font-size="11">'+esc(r.chrom+':'+r.start+'–'+r.end+' · outside this window')+'</text>';
      out+='</g>';});return out+'</svg>';
  }
  async function open(hooks){
    const v=hooks.variant;let page=1,resource=hooks.resource||'',payload=null,region=null,generation=0,detailGeneration=0,controller;
    const id=hooks.modal('Genome locus · '+v.id,'<p class="muted">Retained annotation matches for this input SV · 1-based inclusive. This is a task evidence view.</p><div class="locus-toolbar"><label>Resource <select id="genomeResource"></select></label><button id="genomePrev" aria-label="Previous reference intervals">←</button><span id="genomePage"></span><button id="genomeNext" aria-label="Next reference intervals">→</button><button id="genomeFit">Fit</button><button id="genomeIn" aria-label="Zoom in">+</button><button id="genomeOut" aria-label="Zoom out">−</button><button id="genomeSvg">Download SVG</button></div><p id="genomeStatus" role="status"></p><div id="genomeCanvas" class="locus-scroll"></div><div id="genomeRecord"></div>');
    const $=s=>document.getElementById(s),alive=()=>hooks.alive(id);
    const observer=new MutationObserver(()=>{if(!alive()){controller?.abort();observer.disconnect();}});
    observer.observe($('modal'),{attributes:true,childList:true});
    function draw(){if(!alive()||!payload)return;$('genomeCanvas').innerHTML=svg(payload,region);$('genomeCanvas').querySelectorAll('[data-genome-record]').forEach(n=>{n.onclick=()=>detail(n.dataset.genomeRecord);n.onkeydown=e=>{if(e.key==='Enter')detail(n.dataset.genomeRecord);};});}
    async function detail(key){const token=++detailGeneration,item=payload.items.find(r=>r.recordKey===key);if(!item)return;const name=payload.tracks.find(r=>r.resourceId===resource)?.label||resource;$('genomeRecord').textContent=item.recordId+' · '+item.chrom+':'+item.start+'–'+item.end;
      if(hooks.record){hooks.record(key,v.variantKey||v.id,name,item.recordId,item);return;}
      const config=window.__SVLINK_EXPORT_API__;if(!config){if(hooks.record)hooks.record(key,v.variantKey||v.id,name,item.recordId);return;}
      try{const response=await fetch(config.base+'/record?'+new URLSearchParams({recordKey:key}),{headers:{'X-SVLINK-Export-Token':config.token},signal:controller.signal});const r=await response.json();if(!response.ok)throw new Error(r.error||'Reference detail unavailable');if(!alive()||token!==detailGeneration||!payload.items.some(x=>x.recordKey===key))return;
        $('genomeRecord').innerHTML='<h3>'+esc(r.recordId)+'</h3><div class="table-wrap"><table><tbody>'+Object.entries(r.parsedAttributes||{}).map(([k,val])=>'<tr><th>'+esc(k)+'</th><td>'+esc(typeof val==='object'?JSON.stringify(val):val)+'</td></tr>').join('')+'</tbody></table></div>';
      }catch(e){if(alive()&&token===detailGeneration&&e.name!=='AbortError')$('genomeRecord').textContent=e.message;}}
    async function load(){const token=++generation;detailGeneration++;controller?.abort();controller=new AbortController();$('genomeRecord').textContent='';$('genomeStatus').textContent='Loading selected reference track…';
      try{const config=window.__SVLINK_EXPORT_API__;if(config){const q=new URLSearchParams({variantKey:v.variantKey||v.id,page:String(page),pageSize:'100',...(resource?{resource}:{})});const response=await fetch(config.base+'/genome-locus?'+q,{headers:{'X-SVLINK-Export-Token':config.token},signal:controller.signal});const body=await response.json();if(!response.ok)throw new Error(body.error||'Could not load genome locus');payload=body;}
        else payload=await hooks.offline(resource,page);
        if(!alive()||token!==generation)return;resource=payload.resourceId;region=null;$('genomeResource').innerHTML=payload.tracks.map(r=>'<option value="'+esc(r.resourceId)+'">'+esc(r.label)+' ('+r.total.toLocaleString()+')</option>').join('');$('genomeResource').value=resource;
        $('genomePrev').disabled=page<=1;$('genomeNext').disabled=!payload.hasNext;$('genomePage').textContent='Page '+page;
        $('genomeStatus').textContent=payload.total?payload.items.length+' of '+payload.total.toLocaleString()+' reference intervals'+(payload.truncated?' · paginated':''):'No retained interval match in this resource.';draw();
      }catch(e){if(alive()&&token===generation&&e.name!=='AbortError')$('genomeStatus').textContent=e.message;}}
    $('genomeResource').onchange=()=>{resource=$('genomeResource').value;page=1;load();};$('genomePrev').onclick=()=>{page--;load();};$('genomeNext').onclick=()=>{page++;load();};$('genomeFit').onclick=()=>{region=null;draw();};
    const zoom=f=>{if(!payload)return;const rows=payload.items.filter(r=>String(r.chrom).replace(/^chr/,'')===String(v.chrom).replace(/^chr/,''));const start=region?.start??Math.min(v.start,...rows.map(r=>r.start)),end=region?.end??Math.max(v.end,...rows.map(r=>r.end)),center=(start+end)/2,half=Math.max(5,(end-start+1)*f/2);region={start:Math.max(1,Math.floor(center-half)),end:Math.ceil(center+half)};draw();};
    $('genomeIn').onclick=()=>zoom(.5);$('genomeOut').onclick=()=>zoom(2);$('genomeSvg').onclick=()=>{if(payload)hooks.download(svg(payload,region),'SVLink-genome-locus.svg','image/svg+xml');};await load();
  }
  if(typeof module!=='undefined')module.exports={svg};
  if(typeof window!=='undefined')window.SVLinkGenomeLocus={open};
})();
