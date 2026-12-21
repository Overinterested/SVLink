'use strict';
const colors=['#a9d8c4','#efb4bd','#aecfe5','#cec1e2','#f2d39f','#bddbcf','#e3c4d3','#b8dce0'];
const escapeHtml=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=x=>x===null||x===undefined||x===''?'Not reported':Number.isFinite(Number(x))?Number(x).toLocaleString('en-US'):String(x);
const stableGeneId=value=>String(value||'').replace(/\.\d+$/,'');
function groupGeneLabels(refs) {
  const groups = new Map();
  for (const { id, symbol } of refs) {
    const label = symbol?.trim() || id;
    if (!label || !id) continue;
    if (!groups.has(label)) groups.set(label, new Set());
    groups.get(label).add(id);
  }
  return Array.from(groups, ([symbol, ids]) => ({ symbol, ids: Array.from(ids) }));
}
function publicManifest(manifest) {
  if (!manifest?.savedExample) return manifest;
  const result = { ...manifest };
  delete result.taskId;
  if (result.resultWriter) {
    result.resultWriter = { ...result.resultWriter };
    delete result.resultWriter.taskId;
  }
  return result;
}
const overlapLabel=status=>({calculated:'Calculated for the two reported intervals',interval_metric_not_applicable:'Not applicable to insertion / breakend anchors',reference_coordinates_unavailable:'Reference coordinates unavailable; no overlap ratio calculated',different_contig:'Reference and input are on different contigs'}[status]||'Not evaluated');
function carrierGroups(bins){const out={'0':0,'1':0,'2–5':0,'6–20':0,'21–100':0,'101–200':0,'201+':0,'Not calculable':0};Object.entries(bins||{}).forEach(([k,n])=>{const x=Number(k);out[!Number.isFinite(x)?'Not calculable':x===0?'0':x===1?'1':x<=5?'2–5':x<=20?'6–20':x<=100?'21–100':x<=200?'101–200':'201+']+=Number(n);});return out;}
function fullCategories(values,limit=8){const items=Object.entries(values||{}).sort((a,b)=>b[1]-a[1]);return items.length<=limit?items:[...items.slice(0,limit-1),['Other',items.slice(limit-1).reduce((s,x)=>s+Number(x[1]),0)]];}
function numericMatch(value,query){if(!query.trim())return true;if(value===null||value===undefined||value==='')return false;const m=query.trim().match(/^(>=|<=|>|<|=)?\s*(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)$/i);if(!m)throw new Error('Invalid numeric filter: '+query+'. Use a number or a comparison such as >=10000.');const x=Number(value),n=Number(m[2]);return ({'>=':x>=n,'<=':x<=n,'>':x>n,'<':x<n,'=':x===n})[m[1]||'='];}
function overlapFor(v,d){const r=d.referenceCoordinates;if(!r||r.start==null||r.end==null)return {status:'reference_coordinates_unavailable',bp:null,reciprocal:null};if(!['DEL','DUP','INV','CNV'].includes(v.type)||!['DEL','DUP','INV','CNV'].includes(d.referenceType))return {status:'interval_metric_not_applicable',bp:null,reciprocal:null};const same=String(v.chrom).replace(/^chr/,'')===String(r.chrom).replace(/^chr/,''),bp=same?Math.max(0,Math.min(v.end,r.end)-Math.max(v.start,r.start)+1):0;return {status:same?'calculated':'different_contig',bp,reciprocal:Math.round(Math.min(bp/(v.end-v.start+1),bp/(r.end-r.start+1))*1e6)/1e6};}
function makeTsv(rows,columns,getValue){return [columns.map(c=>c[1]),...rows.map(v=>columns.map(([k])=>String(getValue(v,k)??'').replace(/[\t\r\n]/g,' ')))].map(row=>row.join('\t')).join('\n')+'\n';}
function hasResource(v,name,registry){return Array.isArray(v.resourceMask)?v.resourceMask.includes(name):!!(v.resourceMask&(1<<registry.findIndex(r=>(r.name||r.label)===name)));}
function hasAnyResource(v){return Array.isArray(v.resourceMask)?v.resourceMask.length>0:!!v.resourceMask;}
function isPointResource(r){const kind=String(r?.annotationKind||r?.recordKind||'').toLowerCase();return kind?['point','snp','snv'].includes(kind):['gwas','snp','snv','point'].includes(String(r?.category||'').toLowerCase())||/gwas|dbnsfp|dbsnp/i.test(r?.id||r?.resourceId||r?.label||'');}
function pointFields(r){return /gwas/i.test((r?.id||'')+(r?.category||''))?[['SNPS','SNP / rsID'],['chrom','Contig'],['position','Position'],['DISEASE/TRAIT','Trait'],['P-VALUE','P value'],['OR or BETA','OR / BETA'],['MAPPED_GENE','Mapped gene'],['STUDY ACCESSION','Study'],['recordId','Source record']]:[['recordId','Source record'],['chrom','Contig'],['position','Position'],...(r?.pointTableFields||[]).map(k=>[k,k])];}
function pointLabel(r){return String(r?.parsedAttributes?.SNPS||r?.parsedAttributes?.rsid||r?.recordId||'SNP');}
function pointValue(r,k){return k==='recordId'?r.recordId:k==='chrom'?r.referenceCoordinates?.chrom:k==='position'?r.referenceCoordinates?.start:r.parsedAttributes?.[k];}
function referenceKey(hit){return hit.recordKey||hit.detailKey||hit.recordId;}
function groupReferenceHits(hits){
 const groups=new Map();
 for(const hit of hits){
  const key=referenceKey(hit);
  if(!groups.has(key))groups.set(key,{record:hit,matches:[]});
  if(hit.subEvent!=null||hit.inputCoordinates)groups.get(key).matches.push(hit);
 }
 return [...groups.values()];
}
function matchedVariant(variant,match){
 const coordinates=match?.inputCoordinates||(match?.subEvent!=null?
  variant.subEvents?.find(event=>String(event.subEvent)===String(match.subEvent)):null);
 if(coordinates)return {...variant,...coordinates};
 if(match?.subEvent!=null||/^(BND|TRA)$/.test(variant.type)||variant.subEvents?.length>1)return null;
 return variant;
}
function geneSources(manifest,registry){const sources=[...new Set([...Object.entries(manifest?.locusSources||{}).filter(([,count])=>count>0).map(([name])=>name),...(registry||[]).filter(r=>r.category==='gene').map(r=>r.name||r.label||r.id)])].filter(Boolean);return sources.length?sources:['GENCODE','RefSeq'];}
if(typeof module!=='undefined')module.exports={carrierGroups,fullCategories,numericMatch,overlapFor,makeTsv,stableGeneId,hasResource,hasAnyResource,isPointResource,pointFields,pointLabel,pointValue,geneSources,groupGeneLabels,publicManifest,groupReferenceHits,matchedVariant};
if(typeof document!=='undefined'){
const $=id=>document.getElementById(id), esc=escapeHtml, data=window.__SVLINK_DATA__, overview=data.overview||{};
const state={variants:null,genes:[],page:1,size:25,columns:[],search:{},sort:'',direction:1,geneEvidence:'',
  geneEvidenceIndex:Object.fromEntries(Object.entries(window.__SVLINK_GENE_EVIDENCE__||{}).map(([kind,keys])=>[kind,new Set(keys)]))};
const scripts=new Map();let loadPromise=null,modalGeneration=0,locusGeneration=0,returnFocus=null,tableGeneration=0;
const resourceRegistry=data.resources||[];
const resourceInfo=name=>resourceRegistry.find(r=>[r.id,r.name,r.label].includes(name))||{id:name};
const pointResource=name=>isPointResource(resourceInfo(name));
const geneResource=name=>resourceInfo(name).category==='gene'||/gencode|refseq|^gene$/i.test(name);
const resources=[...new Set([...(overview.annotationResources||[]),...resourceRegistry.map(r=>r.name||r.id)])].filter(r=>r&&!geneResource(r));
const columns=[['id','SV ID'],['chrom','Contig'],['start','Start'],['end','End'],['type','Type'],['length','Length (bp)'],['genes','Reference gene'],...resources.map(r=>['resource:'+r,r])];
const scoreRegistry=(data.manifest?.specializedResources||[]).filter(r=>r.kind==='CONSERVATION_SCORE'&&r.status==='SUCCEEDED');
columns.splice(7,0,...scoreRegistry.map(r=>['score:'+r.id,r.label+' mean']));
state.columns=columns.map(c=>c[0]);
function loadScript(path){if(scripts.has(path))return scripts.get(path);const promise=new Promise((resolve,reject)=>{const el=document.createElement('script');el.src=path;el.onload=resolve;el.onerror=()=>{el.remove();scripts.delete(path);reject(new Error('Could not load local asset: '+path));};document.head.append(el);});scripts.set(path,promise);return promise;}
async function ensureVariants(){if(data.manifest?.offlineExplorerAvailable===false&&!data.manifest?.offlineVariantIndexAvailable)throw new Error('This report contains a lightweight variant index only. Use the web workspace or request a filtered interactive HTML package for full annotation record details. No input records were truncated.');if(state.variants)return;if(!loadPromise)loadPromise=Promise.all([loadScript(data.manifest?.reportSchemaVersion===2||data.manifest?.offlineVariantIndexAvailable?'assets/variant-index.js':'assets/variants-data.js'),loadScript('assets/entities-data.js'),ensureScores()]).then(()=>{state.variants=data.manifest?.reportSchemaVersion===2||data.manifest?.offlineVariantIndexAvailable?(window.__SVLINK_VARIANT_INDEX__||[]).map(r=>({variantKey:r[0],ordinal:r[1],id:r[2],chrom:r[3],start:r[4],end:r[5],type:r[6],length:r[7],af:r[8],carrierCount:r[9],resourceMask:r[10],geneRefs:r[11],resourceSummary:r[12]||{},annotations:[],_full:false})):window.__SVLINK_VARIANTS__||[];state.genes=window.__SVLINK_ENTITIES__?.genes||[];state.byKey=new Map(state.variants.map(v=>[v.variantKey||v.id,v]));}).catch(e=>{loadPromise=null;throw e;});await loadPromise;}
async function hydrateVariants(rows){if(data.manifest?.offlineVariantIndexAvailable&&!data.manifest?.offlineExplorerAvailable)return;if(data.manifest?.reportSchemaVersion!==2)return;const chunks=[...new Set(rows.filter(v=>!v._full).map(v=>Math.floor((v.ordinal-1)/250)))];await Promise.all(chunks.map(n=>loadScript('assets/variants/'+String(n).padStart(6,'0')+'.js')));for(const n of chunks){const chunk=window.__SVLINK_VARIANT_CHUNKS__?.[n];if(!chunk)throw new Error('Variant chunk missing: '+n);for(const [key,value]of Object.entries(chunk)){const row=state.byKey.get(key);if(row)Object.assign(row,value,{_full:true});}}}
async function ensureResourceSearch(){if(data.manifest?.reportSchemaVersion!==2||data.manifest?.offlineVariantIndexAvailable&&!data.manifest?.offlineExplorerAvailable)return;const required=Object.entries(state.search).filter(([key,q])=>key.startsWith('resource:')&&q.trim()).map(([key])=>key.slice(9));for(const name of required){const source=resourceRegistry.find(r=>(r.name||r.label)===name);if(!source)continue;await loadScript('assets/resource-search/'+source.id+'.js');}state.resourceMatches={};for(const name of required){const text=state.search['resource:'+name].toLowerCase(),matches=new Set();for(const [id,ordinals]of window.__SVLINK_RESOURCE_SEARCH__?.[name]||[]){if(String(id).toLowerCase().includes(text))for(const ordinal of ordinals)matches.add(ordinal);}state.resourceMatches[name]=matches;}}
const pairs=rows=>'<dl class="detail-grid">'+rows.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v??'Not reported')+'</dd>').join('')+'</dl>';
const coordinate=c=>c&&c.start!=null?c.chrom+':'+fmt(c.start)+'–'+fmt(c.end):'Not reported by resource';
function hitList(v,resource){return groupReferenceHits((v.annotations||[]).filter(h=>h.resource===resource)).map(group=>group.record);}
function geneList(v){
 if(v.geneRefs)return v.geneRefs;
 const found=new Map();
 for(const hit of (v.annotations||[]).filter(h=>geneResource(h.resource))){
  const fields=(hit.fields||[]).filter(f=>['gene','gene_id','gene_name','gene_symbol','symbol'].includes(f.field.toLowerCase()));
  const ids=[hit.geneId,...fields.filter(f=>f.field.toLowerCase()==='gene_id').map(f=>f.value),hit.recordId];
  const exact=ids.filter(Boolean).map(id=>state.genes.find(g=>stableGeneId(g.id)===stableGeneId(id))).find(Boolean);
  if(exact){found.set(exact.id,{id:exact.id,symbol:exact.symbol});continue;}
  for(const field of fields){
   const value=String(field.value);
   if(!value||['.','nan'].includes(value))continue;
   const matches=state.genes.filter(g=>g.symbol===value);
   for(const gene of matches)found.set(gene.id,{id:gene.id,symbol:gene.symbol});
  }
 }
 return [...found.values()];
}
function resolveOpenTargetsGeneId(gene) {
 if(gene.openTargetsGeneIdStatus==='ambiguous')return {status:'ambiguous'};
 const direct=String(gene.id||'').replace(/\.\d+$/,'');
 if(/^ENSG\d+$/.test(direct))return {id:direct};
 if(/^ENSG\d+$/.test(gene.openTargetsGeneId||''))return {id:gene.openTargetsGeneId};
 return {status:'unmapped'};
}
function geneButtons(variant) {
  return groupGeneLabels(geneList(variant)).map(({ symbol }) =>
    '<button class="link" data-gene-label="'+esc(symbol)+'" data-context="'+esc(variant.variantKey||variant.id)+'">'+esc(symbol)+'</button>'
  ).join('<span class="record-separator">, </span>');
}

function openGeneLabel(variantKey, label) {
  const variant = state.byKey.get(variantKey);
  const group = variant && groupGeneLabels(geneList(variant)).find(item => item.symbol === label);
  if (!group) return;
  if (group.ids.length === 1) return openGene(group.ids[0], variantKey);
  modal('Gene · '+label, '<h3>Source gene records</h3><ul>'+group.ids.map(id => {
    const sources = state.genes.find(gene => gene.id === id)?.resources || [];
    return '<li><button class="link" data-gene="'+esc(id)+'" data-context="'+esc(variantKey)+'">'
      +esc([...sources, id].join(' · '))+'</button></li>';
  }).join('')+'</ul>');
  bindLinks($('modal'));
}
function value(v,key){if(key.startsWith('score:'))return scoreDetails(v,key.slice(6))?.mean??'';if(key==='genes')return geneList(v).map(g=>g.symbol+' '+g.id).join('; ');if(key.startsWith('resource:')){const name=key.slice(9);if(data.manifest?.offlineVariantIndexAvailable&&!data.manifest?.offlineExplorerAvailable){return (v.resourceSummary?.[name]?.records||[]).map(item=>item.recordId).join('; ');}return hitList(v,name).map(h=>h.recordId).join('; ');}return v[key]??'';}
function scoreDetails(v,id){return window.__SVLINK_SCORES__?.[v.variantKey||v.id]?.[id];}
function scoreTable(v){return '<div class="table-wrap"><table class="score-detail-table"><thead><tr><th>Track</th><th>Reference query</th><th>Coverage</th><th>Mean</th><th>Min</th><th>Max</th></tr></thead><tbody>'+scoreRegistry.map(r=>{const s=scoreDetails(v,r.id);return '<tr><th>'+esc(r.label)+'</th><td>'+esc(s?v.chrom+':'+fmt(s.start)+'–'+fmt(s.end):'Not available')+'</td><td>'+esc(s?fmt(s.coveredBases)+' bp · '+(s.coverage*100).toFixed(2)+'%':'Not available')+'</td><td>'+esc(s?.mean==null?'Missing':Number(s.mean).toPrecision(6))+'</td><td>'+esc(s?.min==null?'Missing':Number(s.min).toPrecision(6))+'</td><td>'+esc(s?.max==null?'Missing':Number(s.max).toPrecision(6))+'</td></tr>';}).join('')+'</tbody></table></div><p class="muted">Reference context only. '+esc(scoreDetails(v,scoreRegistry[0]?.id)?.rule==='primary_reference_anchor'?'This SV uses its primary POS anchor.':'Scores are weighted by overlapping covered bases.')+' Missing bases are excluded from the mean.</p>';}
function openScore(key){const v=state.byKey.get(key);modal('Reference conservation · '+v.id,pairs([['Input SV',v.id],['SV coordinates',coordinate(v)],['SV type',v.type],['SV length',fmt(v.length)+' bp']])+scoreTable(v)+'<button id="scoreDownload">Download score JSON</button>');$('scoreDownload').onclick=()=>download(JSON.stringify({variant:v.id,assembly:overview.genomeBuild,scores:window.__SVLINK_SCORES__[key]},null,2),v.id+'-conservation.json','application/json');}
async function ensureScores(){if(scoreRegistry.length)await loadScript('assets/conservation-scores.js');}
function filtered(){const min=$('minLength').value,max=$('maxLength').value;if((min!==''&&Number(min)<0)||(max!==''&&Number(max)<0)||(min!==''&&max!==''&&Number(min)>Number(max)))throw new Error('Length bounds must be non-negative and minimum must not exceed maximum.');let rows=(state.variants||[]).filter(v=>{
if(state.geneEvidence&&!state.geneEvidenceIndex[state.geneEvidence]?.has(v.variantKey||v.id))return false;
if($('type').value!=='all'&&v.type!==$('type').value)return false;if($('resource').value!=='all'&&(data.manifest?.reportSchemaVersion===2?!hasResource(v,$('resource').value,resourceRegistry):!(v.annotations||[]).some(h=>h.resource===$('resource').value)))return false;
if($('annotatedOnly').checked&&(data.manifest?.reportSchemaVersion===2?!hasAnyResource(v):!(v.annotations||[]).length))return false;if(min!==''&&(v.length==null||Number(v.length)<Number(min)))return false;if(max!==''&&(v.length==null||Number(v.length)>Number(max)))return false;
const missing=v.af==null||v.af==='';if($('afStatus').value==='missing'&&!missing||$('afStatus').value==='reported'&&missing)return false;
if($('query').value){const needle=$('query').value.toLowerCase();const resourceMatch=resources.some(name=>name.toLowerCase().includes(needle)&&hasResource(v,name,resourceRegistry));if(!resourceMatch&&!columns.some(([k])=>String(value(v,k)).toLowerCase().includes(needle)))return false;}
return Object.entries(state.search).every(([k,q])=>!q.trim()?true:k.startsWith('resource:')&&data.manifest?.reportSchemaVersion===2&&!data.manifest?.offlineVariantIndexAvailable?state.resourceMatches?.[k.slice(9)]?.has(v.ordinal):(['start','end','length','af','carrierCount'].includes(k)||k.startsWith('score:'))?numericMatch(value(v,k),q):String(value(v,k)).toLowerCase().includes(q.toLowerCase()));});
if(state.sort)rows.sort((a,b)=>{const x=value(a,state.sort),y=value(b,state.sort);if(x===''||y==='')return x===''?(y===''?0:1):-1;return state.direction*(Number.isFinite(Number(x))&&Number.isFinite(Number(y))?Number(x)-Number(y):String(x).localeCompare(String(y),undefined,{numeric:true}));});return rows;}
function renderHeader(){const visible=columns.filter(([k])=>state.columns.includes(k)),base=visible.filter(([k])=>!k.startsWith('resource:')),refs=visible.filter(([k])=>k.startsWith('resource:'));
$('variantTable').querySelector('thead').innerHTML='<tr>'+base.map(([k,label])=>'<th rowspan="2"><button class="sort" data-sort="'+esc(k)+'">'+esc(label)+(state.sort===k?(state.direction===1?' ↑':' ↓'):' ↕')+'</button></th>').join('')+(refs.length?'<th class="group" colspan="'+refs.length+'">Annotation</th>':'')+'</tr><tr>'+refs.map(([k,label])=>'<th>'+esc(label)+'</th>').join('')+'</tr><tr>'+visible.map(([k,label])=>'<th><input class="column-search" aria-label="Search '+esc(label)+'" data-search="'+esc(k)+'" value="'+esc(state.search[k]||'')+'" placeholder="'+((['start','end','length','af','carrierCount'].includes(k)||k.startsWith('score:'))?'e.g. >=100':'Search')+'"></th>').join('')+'</tr>';
document.querySelectorAll('[data-sort]').forEach(b=>b.onclick=()=>{state.direction=state.sort===b.dataset.sort?-state.direction:1;state.sort=b.dataset.sort;renderHeader();renderRows();});document.querySelectorAll('[data-search]').forEach(i=>i.oninput=()=>{state.search[i.dataset.search]=i.value;state.page=1;renderRows();});}
async function renderRows(){const generation=++tableGeneration;try{await ensureResourceSearch();if(generation!==tableGeneration)return;const rows=filtered(),pages=Math.max(1,Math.ceil(rows.length/state.size));state.page=Math.max(1,Math.min(state.page,pages));const offset=(state.page-1)*state.size,visible=columns.filter(([k])=>state.columns.includes(k));$('tableStatus').textContent='Loading this page’s local annotation…';await hydrateVariants(rows.slice(offset,offset+state.size));if(generation!==tableGeneration)return;
$('variantTable').querySelector('tbody').innerHTML=rows.slice(offset,offset+state.size).map(v=>'<tr>'+visible.map(([k])=>{
let content=esc(fmt(value(v,k))),cls='';if(k==='id')content='<button class="link" data-variant="'+esc(v.variantKey||v.id)+'">'+esc(v.id)+'</button>';
if(k==='genes')content=geneButtons(v)||'—';
if(k==='af')content=v.af==null||v.af===''?'<span class="muted">Not reported</span>':esc(v.af);
if(k.startsWith('score:')){const s=scoreDetails(v,k.slice(6));content='<button class="link" data-score="'+esc(v.variantKey||v.id)+'">'+esc(s?.mean==null?'Missing':Number(s.mean).toPrecision(5))+'</button>';}
if(k==='carrierCount'&&v.genotypeSummary?.calledAlleleCount===0)content='Not calculable';
if(k.startsWith('resource:')){cls='resource-cell';const name=k.slice(9),separator='<span class="record-separator">, </span>';if(data.manifest?.offlineVariantIndexAvailable&&!data.manifest?.offlineExplorerAvailable){const summary=v.resourceSummary?.[name],records=summary?.records||[];content=records.length?'<div class="record-list">'+records.map(record=>'<button class="link" data-resource-record="'+esc(record.recordId)+'" data-resource-summary="'+esc(name)+'" data-context="'+esc(v.variantKey||v.id)+'">'+esc(record.recordId)+'</button>').join(separator)+(summary.count>records.length?separator+'<button class="link" data-resource-summary="'+esc(name)+'" data-context="'+esc(v.variantKey||v.id)+'">+'+fmt(summary.count-records.length)+' more</button>':'')+'</div>':'—';}else{const hits=hitList(v,name);const buttons=hits.map(h=>'<button class="link" data-record="'+esc(h.detailKey)+'" data-context="'+esc(v.variantKey||v.id)+'">'+esc(h.recordId)+'</button>');content='<div class="record-list">'+buttons.slice(0,3).join(separator)+(buttons.length>3?(pointResource(name)?'<button class="link" data-point-table="'+esc(name)+'" data-context="'+esc(v.variantKey||v.id)+'">+'+fmt(buttons.length-3)+' more</button>':'<details><summary>+'+(buttons.length-3)+' records</summary>'+buttons.slice(3).join(separator)+'</details>'):'')+'</div>';if(!hits.length)content='—';}}
return '<td class="'+cls+'">'+content+'</td>';}).join('')+'</tr>').join('')||'<tr><td colspan="'+visible.length+'">No SVs match these filters. Use Reset filters to restore the input records.</td></tr>';
$('matching').textContent=rows.length?fmt(offset+1)+'–'+fmt(Math.min(offset+state.size,rows.length))+' of '+fmt(rows.length)+' matching SVs':'0 matching SVs';$('pageLabel').textContent='Page '+state.page+' of '+pages;$('pageJump').value=state.page;$('pageJump').max=pages;$('prev').disabled=state.page<=1;$('next').disabled=state.page>=pages;
const active=Object.entries(state.search).filter(([,q])=>q).map(([k,q])=>(columns.find(c=>c[0]===k)?.[1]||k)+': '+q+(state.columns.includes(k)?'':' (hidden column)'));$('activeFilters').textContent=active.length?'Column filters · '+active.join(' · '):'';$('tableStatus').textContent='';bindLinks($('variantTable'));}catch(e){$('tableStatus').innerHTML='<span class="error">'+esc(e.message)+'</span>';$('variantTable').querySelector('tbody').innerHTML='';$('matching').textContent='Invalid filters';$('pageLabel').textContent='—';$('prev').disabled=true;$('next').disabled=true;}}
function visibility(){ $('columnOptions').innerHTML=columns.map(([k,l])=>'<label><input type="checkbox" data-column="'+esc(k)+'" '+(state.columns.includes(k)?'checked':'')+'> '+esc(l)+'</label>').join('');document.querySelectorAll('[data-column]').forEach(i=>i.onchange=()=>{if(!i.checked&&state.columns.length===1){i.checked=true;return;}state.columns=i.checked?[...state.columns,i.dataset.column]:state.columns.filter(k=>k!==i.dataset.column);renderHeader();renderRows();});}
function download(text,name,type){const url=URL.createObjectURL(new Blob([text],{type:type||'text/plain;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function attributeTable(attrs){const table=entries=>'<table><tbody>'+entries.map(([key,value])=>'<tr><th>'+esc(key)+'</th><td>'+esc(typeof value==='object'?JSON.stringify(value):value)+'</td></tr>').join('')+'</tbody></table>';const primary=new Set(['SVTYPE','SVLEN','END','AF','AC','AN','NCR','CLNSIG','CLNREVSTAT','CLNDN','SNPS','DISEASE/TRAIT','P-VALUE','OR or BETA','MAPPED_GENE','STUDY ACCESSION','gene_id','gene_name','transcript_id','transcript_name','exon_number','gene_type','transcript_type']);const main=Object.entries(attrs).filter(([key])=>primary.has(key));const rest=Object.entries(attrs).filter(([key])=>!primary.has(key));return table(main)+(rest.length?'<details><summary>All additional attributes · '+rest.length+' fields</summary>'+table(rest)+'</details>':'');}
function resourceAuditHtml(){const audit=data.manifest?.resourceAudit;if(!audit)return '';const labels={ANNOTATION_HITS_CONFIRMED:'Used for SV annotation',LOCUS_ONLY:'Transcript visualization only',NOT_SELECTED_FOR_THIS_PREVIEW:'Not selected for this task',CONFIGURED_NO_HITS:'Configured; no hit rows recorded',UNAVAILABLE:'Unavailable for this task',FAILED:'Failed; inspect task log'};return '<h3>Resource usage audit</h3><p>'+fmt(audit.annotationEccCount)+' of '+fmt(audit.eccCount)+' configured reference resources have confirmed annotation hits in this task. Unavailable or failed resources are not zero-hit results.</p><div class="table-wrap"><table><thead><tr><th>Resource file</th><th>Task usage</th><th>Annotation rows</th></tr></thead><tbody>'+(audit.entries||[]).map(e=>'<tr><th>'+esc(e.relativePath)+'</th><td>'+esc(labels[e.status]||e.status)+'</td><td>'+(['ANNOTATION_HITS_CONFIRMED','CONFIGURED_NO_HITS'].includes(e.status)?fmt(e.annotationHits):'Not run')+'</td></tr>').join('')+'</tbody></table></div><h3>Transcript model coverage</h3>'+Object.entries(data.manifest.locusCoverage||{}).map(([s,c])=>'<p>'+esc(s)+': '+fmt(c.availableTaskGenes)+' of '+fmt(c.taskGeneCount)+' task genes have transcript features; '+fmt(c.unavailableTaskGenes)+' lack a mapped transcript model.</p>').join('')+'<h3>Resources used by annotation</h3>';}
async function exportTsv(){try{await ensureVariants();await window.SVLINKAttributeExport.open({
taskId:data.manifest?.taskId,resources:resourceRegistry,complete:data.manifest?.offlineExplorerAvailable!==false,
rows:async()=>{await ensureResourceSearch();return filtered().slice();},hydrate:hydrateVariants,loadScript,value,
inputColumns:()=>[['variantKey','Input record key'],...columns.filter(([key])=>state.columns.includes(key)&&!key.startsWith('resource:')&&!key.startsWith('score:'))]
});}catch(error){$('tableStatus').textContent=error.message;}}
async function view(name){document.querySelectorAll('main>section').forEach(s=>s.hidden=s.id!==name);document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===name);b.setAttribute('aria-current',b.dataset.view===name?'page':'false');});if(name==='variants'){try{$('tableStatus').textContent='Loading local variant index…';await ensureVariants();visibility();renderHeader();renderRows();}catch(e){$('tableStatus').innerHTML='<div class="error">'+esc(e.message)+' <button id="retryVariants">Retry</button></div>';$('retryVariants').onclick=()=>view('variants');}}}
function bindLinks(root){root.querySelectorAll('[data-point-table]').forEach(b=>b.onclick=()=>openPointTable(b.dataset.context,b.dataset.pointTable));const mark=(button,action)=>button.onclick=event=>{button.classList.add('visited');action(event);};root.querySelectorAll('[data-score]').forEach(b=>mark(b,()=>openScore(b.dataset.score)));root.querySelectorAll('[data-variant]').forEach(b=>{mark(b,()=>openVariant(b.dataset.variant));if(resourceRegistry.some(r=>!isPointResource(r)&&r.kind!=='score'&&r.assembly!=='Independent')&&!b.parentElement.querySelector('[data-genome]')){const action=document.createElement('button');action.className='link genome-action';action.dataset.genome=b.dataset.variant;action.textContent='Genome locus';action.setAttribute('aria-label','Genome locus for '+b.textContent);b.parentElement.append(document.createElement('br'),action);}});root.querySelectorAll('[data-genome]').forEach(b=>mark(b,()=>openGenome(b.dataset.genome)));root.querySelectorAll('[data-gene-label]').forEach(b=>mark(b,()=>openGeneLabel(b.dataset.context,b.dataset.geneLabel)));root.querySelectorAll('[data-gene]').forEach(b=>mark(b,()=>openGene(b.dataset.gene,b.dataset.context)));root.querySelectorAll('[data-record]').forEach(b=>mark(b,()=>{const v=state.byKey?.get(b.dataset.context),group=groupReferenceHits((v?.annotations||[]).filter(h=>referenceKey(h)===b.dataset.record))[0];if(group)openReferenceMatches(v,group.record.resource,group.record,group.matches);}));root.querySelectorAll('[data-resource-summary][data-resource-record]').forEach(b=>mark(b,()=>openReferencePair(b.dataset.context,b.dataset.resourceSummary,b.dataset.resourceRecord,b.dataset.recordKey)));root.querySelectorAll('[data-resource-summary]:not([data-resource-record])').forEach(b=>mark(b,()=>openResourceSummary(b.dataset.context,b.dataset.resourceSummary)));}

function openReferenceMatches(variant,resource,record,matches=record.matches||[],tableContext){
 const key=variant.variantKey||variant.id;
 if(matches.length<=1)return openReferencePair(key,resource,record.recordId,referenceKey(record),{...record,...matches[0]},tableContext);
 modal('Matched input events · '+record.recordId,'<ul>'+matches.map((match,index)=>{
  const event=matchedVariant(variant,match);
  const label=String(match.subEvent??'Event')+' · '+(event?coordinate(event):'Coordinates unavailable');
  return '<li><button class="link" data-match-event="'+index+'">'+esc(label)+'</button></li>';
 }).join('')+'</ul>');
 $('modal').querySelectorAll('[data-match-event]').forEach(button=>button.onclick=()=>{
  const match=matches[Number(button.dataset.matchEvent)];
  openReferencePair(key,resource,record.recordId,referenceKey(record),{...record,...match},tableContext);
 });
}

const referenceCache=new Map();let referenceCacheBytes=0;
function cacheReference(key,record){const size=JSON.stringify(record).length*2;if(size>16*1024*1024)return;if(referenceCache.has(key)){referenceCacheBytes-=referenceCache.get(key).size;referenceCache.delete(key);}while(referenceCache.size&&(referenceCacheBytes+size>16*1024*1024||referenceCache.size>=256)){const old=referenceCache.keys().next().value;referenceCacheBytes-=referenceCache.get(old).size;referenceCache.delete(old);}referenceCache.set(key,{record,size});referenceCacheBytes+=size;}
async function openReferencePair(variantKey,resource,recordId,recordKey,hint,tableContext){
const v=state.byKey?.get(variantKey);if(!v)return;
hint=hint||v.resourceSummary?.[resource]?.records?.find(r=>r.recordId===recordId);
if(!recordKey&&hint?.recordKey)recordKey=hint.recordKey;
const identity=JSON.stringify([variantKey,resource,recordId,recordKey||null,hint?.subEvent??null]),cached=referenceCache.get(identity)?.record;
hint=hint||cached;
const inputEvent=matchedVariant(v,hint);
const contextKind=hint?.associationKind || (resourceInfo(resource).kind==='lookup'?'identifier_join':resourceInfo(resource).kind==='score'?'reference_background':null);
const point=pointResource(resource)||['SNP','SNV'].includes(String(hint?.referenceType||'').toUpperCase());
const referenceSummary=(record,event)=>pairs([['Input SV',v.id+' · '+coordinate(v)],
 ...(record?.subEvent!=null||record?.inputCoordinates||!event?[['Matched input event',
  (record?.subEvent!=null?String(record.subEvent)+' · ':'')+(event?coordinate(event):'Coordinates unavailable')]]:[]),
 ['Reference record',recordId+(record?.referenceCoordinates?' · '+coordinate(record.referenceCoordinates):'')],
 ...(!contextKind&&!point&&record?.overlap?[['Recorded overlap',record.overlap.bp==null?overlapLabel(record.overlap.status):fmt(record.overlap.bp)+' bp']]:[])]);
const associationNote=contextKind==='identifier_join'?'Linked through the stated gene or transcript identifier policy; this is not an interval overlap.':contextKind==='reference_background'?'Length-weighted reference score over covered bases; missing coverage is not zero. This does not measure an SV allele effect.':'Reference overlap alone does not establish allele identity or clinical significance.';
const generation=modal((contextKind==='identifier_join'?'Identifier context · ':contextKind==='reference_background'?'Reference score summary · ':point?'SNP annotation · ':'Genome locus · ')+(point?pointLabel(hint||{recordId}):recordId),'<div id="referenceSummary">'+referenceSummary(hint,inputEvent)+'</div>'+(point||contextKind?'':'<section id="referenceLocus"></section>')+'<div id="referenceAttributes" class="notice" role="status">Loading this record’s attributes…</div><p class="muted">'+esc(associationNote)+'</p>'),controller=new AbortController();
const observer=new MutationObserver(()=>{if(generation!==modalGeneration||$('modal').hidden){controller.abort();observer.disconnect();}});observer.observe($('modal'),{attributes:true,childList:true});
let timedOut=false;const timeout=setTimeout(()=>{timedOut=true;controller.abort();},12000);
try{
if(!point&&!contextKind)await loadScript('assets/reference-locus.js');if(generation!==modalGeneration)return;
if(!point&&!contextKind&&inputEvent&&hint?.referenceCoordinates){
 window.SVLinkReferenceLocus.mount($('referenceLocus'),inputEvent,{...hint,recordId},{download});
 $('referenceAttributes').textContent='Reference record attributes are loading.';
}
let d=cached;const config=window.__SVLINK_EXPORT_API__;
if(!d&&config){const resourceId=resourceInfo(resource).id||resource,q=new URLSearchParams({variantKey,resource:resourceId,recordId});
 if(recordKey&&recordKey!==recordId&&!recordKey.includes('|'))q.set('recordKey',recordKey);
 if(hint?.subEvent!=null)q.set('subEvent',hint.subEvent);
const response=await fetch(config.base+'/record?'+q,{headers:{'X-SVLINK-Export-Token':config.token},signal:controller.signal});d=await response.json();if(!response.ok)throw new Error(d.error||'Reference record unavailable');}
else if(!d){const hit=(v.annotations||[]).find(h=>h.detailKey===recordKey);if(hit){await loadScript(hit.detailAsset||'assets/annotation-details/'+recordKey+'.js');d=window.__SVLINK_ANNOTATION_DETAILS__?.[recordKey];}else{const key=variantKey+'|'+resource+'|'+recordId;await loadScript('assets/resource-details/'+String(Math.floor((v.ordinal-1)/250)).padStart(6,'0')+'.js');d=window.__SVLINK_RESOURCE_DETAILS__?.[key];}}
if(generation!==modalGeneration)return;if(!d)throw new Error('Selected reference record is unavailable in this package');
cacheReference(identity,d);
const match={subEvent:hint?.subEvent??d.subEvent,inputCoordinates:hint?.inputCoordinates??d.inputCoordinates,overlap:hint?.overlap??d.overlap};
const event=matchedVariant(v,match);
$('referenceSummary').innerHTML=referenceSummary({...d,...match},event);
if(!point&&!contextKind&&!d.associationKind){
 if(event)window.SVLinkReferenceLocus.mount($('referenceLocus'),event,d,{download});
 else $('referenceLocus').replaceChildren();
}
if(point)$('modalTitle').textContent='SNP annotation · '+pointLabel(d);const attributes=Object.entries(d.parsedAttributes||{}).filter(([,value])=>value!=null);$('referenceAttributes').outerHTML='<section id="referenceAttributes">'+pairs([['Resource',d.resourceLabel||d.resource||resource],['Release',d.release],['Assembly',d.assembly],...(point?[['SNP / rsID',pointLabel(d)],['Reference position',d.referenceCoordinates?d.referenceCoordinates.chrom+':'+fmt(d.referenceCoordinates.start):'Not reported']]:[['Frequency',d.frequency?.value??'Not reported']])])+(tableContext?'<button id="backToPointTable">Back to association table</button>':'')+'<h3>Original resource attributes</h3>'+(attributes.length?attributeTable(Object.fromEntries(attributes)):'<p class="muted">No parsed source attributes were reported.</p>')+(!/gnomad/i.test(d.resourceId||resource)&&d.rawAttributes?'<details><summary>Raw source attributes</summary><pre>'+esc(d.rawAttributes)+'</pre></details>':'')+'</section>';
if(tableContext)$('backToPointTable').onclick=()=>openPointTable(variantKey,resource,tableContext.page,tableContext.size);
}catch(error){if(generation===modalGeneration&&(timedOut||error.name!=='AbortError')){$('referenceAttributes').innerHTML='<div class="error">'+esc(timedOut?'The reference record request timed out. Retry when the connection is available.':error.message)+'</div><button id="retryReference">Retry</button>';$('retryReference').onclick=()=>openReferencePair(variantKey,resource,recordId,recordKey,hint,tableContext);}}finally{clearTimeout(timeout);}
}

async function openGenome(key){
const v=state.byKey?.get(key);if(!v)return;await loadScript('assets/genome-locus.js');
await window.SVLinkGenomeLocus.open({variant:v,modal,alive:g=>g===modalGeneration&&!$('modal').hidden,download,
record:(recordKey,context,label,recordId,interval)=>openReferenceMatches(v,label,{
 ...interval,recordKey,recordId,referenceCoordinates:{chrom:interval.chrom,start:interval.start,end:interval.end},
 referenceType:interval.type
}),
offline:async(resource,page)=>{
if(data.manifest?.offlineExplorerAvailable===false)throw new Error('Open this report through its local SVLink server to load complete interval tracks.');
await hydrateVariants([v]);
const counts=new Map(),all=groupReferenceHits(v.annotations||[]);
for(const {record} of all)counts.set(record.resourceId,(counts.get(record.resourceId)||0)+1);
const tracks=resourceRegistry.filter(r=>r.assembly!=='Independent'&&r.kind!=='score'&&!isPointResource(r)).map(r=>({resourceId:r.id,label:r.label||r.name||r.id,total:counts.get(r.id)||0})),rid=resource||tracks.find(r=>r.total)?.resourceId||tracks[0]?.resourceId,selected=all.filter(({record})=>record.resourceId===rid),total=selected.length;
const items=[];
for(const {record, matches} of selected.slice((page-1)*100,page*100)){
 const key=referenceKey(record);
 await loadScript(record.detailAsset||'assets/annotation-details/'+key+'.js');
 const r=window.__SVLINK_ANNOTATION_DETAILS__?.[key],c=r?.referenceCoordinates;
 if(c?.start==null||c.end==null)continue;
 items.push({recordKey:key,recordId:record.recordId,resourceId:record.resourceId,chrom:c.chrom,start:c.start,end:c.end,
  type:r.referenceType,feature:r.feature,matches});
}
return {selectedSv:v,tracks,resourceId:rid,items,page,pageSize:100,total,hasNext:page*100<total,truncated:total>100,scope:'task_retained_matches'};
}});
}
function renameGenomeHeading(){document.querySelectorAll('#modalContent h3').forEach(n=>{if(n.textContent==='Gene / SV locus')n.textContent='Genome locus';});}
async function openResourceRecord(variantKey,resource,recordId){const v=state.byKey?.get(variantKey)||state.variants.find(item=>item.id===variantKey),record=v?.resourceSummary?.[resource]?.records?.find(item=>item.recordId===recordId);if(!record)return;record.detailKey=variantKey+'|'+resource+'|'+recordId;record.detailAsset='assets/resource-details/'+String(Math.floor((v.ordinal-1)/250)).padStart(6,'0')+'.js';const generation=modal(resource+' · '+record.recordId,'<p role="status">Loading local annotation record…</p>');try{if(record.detailAsset){await loadScript(record.detailAsset);const loaded=window.__SVLINK_RESOURCE_DETAILS__?.[record.detailKey];if(loaded)Object.assign(record,loaded);}if(generation!==modalGeneration)return;if(/gnomad/i.test(record.resourceId||record.resource||resource))record.rawAttributes=null;const attrs=record.parsedAttributes||{},extra=Object.keys(attrs).length?'<h3>Original resource attributes</h3>'+attributeTable(attrs)+(record.rawAttributes?'<details><summary>Raw source attributes</summary><pre>'+esc(record.rawAttributes)+'</pre></details>':''):'';$('modalContent').innerHTML='<div class="notice">Local annotation record detail. The displayed fields are preserved from the source resource.</div>'+pairs([['Input SV',v.id],['Input coordinates',coordinate(v)],['Resource',record.resourceLabel||record.resource||resource],['Record ID',record.recordId],['Reference coordinates',coordinate(record.referenceCoordinates)],['Reference SV type',record.referenceType],['Release',record.release],['Assembly',record.assembly],['Frequency',record.frequency?.value??'Not reported'],['Source record row',record.sourceEccRow],['Gene',record.geneSymbol||record.geneId||'Not reported']])+extra+'<p class="muted">This is a coordinate annotation record; it does not establish allele identity or clinical significance.</p>';}catch(error){if(generation===modalGeneration)$('modalContent').innerHTML='<div class="error">'+esc(error.message)+'</div>';}}
async function openPointTable(variantKey,resource,page=1,size=25){
 const v=state.byKey?.get(variantKey);if(!v)return;
 const info=resourceInfo(resource),fields=pointFields(info),generation=modal((info.label||resource)+' · SNP associations',pairs([['Input SV',v.id],['SV coordinates',coordinate(v)]])+'<p class="muted">One row per source association. The same SNP may occur in multiple traits or studies.</p><div class="toolbar"><label>Rows per page <select id="pointSize" aria-label="Association rows per page"><option>25</option><option>50</option><option>100</option></select></label><button id="pointExport" disabled>Export current page TSV</button></div><p id="pointStatus" role="status">Loading this page’s associations…</p><p class="muted">Scroll horizontally to view all columns.</p><div class="table-wrap point-table-wrap" tabindex="0" role="region" aria-label="SNP association table; scroll horizontally for more columns"><table id="pointTable"><thead><tr>'+fields.map(([,label])=>'<th>'+esc(label)+'</th>').join('')+'</tr></thead><tbody></tbody></table></div><div class="toolbar"><button id="pointPrev" disabled>Previous</button><span id="pointPage"></span><button id="pointNext" disabled>Next</button><button id="pointRetry" hidden>Retry</button></div>');
 const controller=new AbortController(),alive=()=>generation===modalGeneration&&!$('modal').hidden;
 const observer=new MutationObserver(()=>{if(!alive()){controller.abort();observer.disconnect();}});observer.observe($('modal'),{attributes:true,childList:true});
 const timer=setTimeout(()=>controller.abort(),12000);let items=[];
 $('pointTable').closest('.modal-panel').classList.add('point-modal');
 $('pointSize').value=String(size);$('pointSize').onchange=()=>openPointTable(variantKey,resource,1,Number($('pointSize').value));
 try{
  let result;const config=window.__SVLINK_EXPORT_API__;
  if(config){const query=new URLSearchParams({variantKey,resource:info.id||resource,page:String(page),pageSize:String(size)}),response=await fetch(config.base+'/point-records?'+query,{headers:{'X-SVLINK-Export-Token':config.token},signal:controller.signal});result=await response.json();if(!response.ok)throw new Error(result.error||'Associations unavailable');}
  else{
   if(!data.manifest?.offlineExplorerAvailable)throw new Error('The complete association table requires the local SVLink report server or a full interactive export.');
   await hydrateVariants([v]);if(!alive())return;
   const all=groupReferenceHits((v.annotations||[]).filter(h=>h.resource===resource||h.resourceId===info.id));
   const selected=all.slice((page-1)*size,page*size);
   const paths=[...new Set(selected.map(({record})=>info.pointTableAvailable?record.detailAsset.replace('annotation-details/','point-records/'):record.detailAsset))];
   // Limit simultaneous loads; complete source attributes are not needed for the table.
   for(let i=0;i<paths.length;i+=4){if(!alive())return;await Promise.all(paths.slice(i,i+4).map(loadScript));}
   items=selected.map(({record,matches})=>{
    const key=referenceKey(record),row=(info.pointTableAvailable?window.__SVLINK_POINT_RECORDS__:window.__SVLINK_ANNOTATION_DETAILS__)?.[key];
    if(!row)throw new Error('Missing association: '+record.recordId);
    return {...row,recordKey:key,recordId:record.recordId,matches};
   });
   result={items,total:all.length,hasNext:page*size<all.length};
  }
  if(!alive())return;items=result.items||[];
  const body=$('pointTable').querySelector('tbody');body.innerHTML=items.map((r,index)=>'<tr>'+fields.map(([key],col)=>'<td>'+(col===0?'<button class="link" data-point-row="'+index+'">'+esc(pointLabel(r))+'</button>':esc(pointValue(r,key)??'Not reported'))+'</td>').join('')+'</tr>').join('');
  body.querySelectorAll('[data-point-row]').forEach(b=>b.onclick=()=>{
   const record=items[Number(b.dataset.pointRow)];
   openReferenceMatches(v,resource,record,record.matches,{page,size});
  });
  $('pointStatus').textContent=result.total?fmt((page-1)*size+1)+'–'+fmt(Math.min(page*size,result.total))+' of '+fmt(result.total)+' source associations':'No source associations';
  $('pointPage').textContent='Page '+page+' of '+Math.max(1,Math.ceil(result.total/size));$('pointPrev').disabled=page<=1;$('pointNext').disabled=!result.hasNext;
  $('pointPrev').onclick=()=>openPointTable(variantKey,resource,page-1,size);$('pointNext').onclick=()=>openPointTable(variantKey,resource,page+1,size);
  $('pointExport').disabled=!items.length;$('pointExport').onclick=()=>download(makeTsv(items,fields,pointValue),v.id+'-'+(info.id||resource)+'-page-'+page+'.tsv');
 }catch(error){if(alive()){$('pointStatus').textContent=error.name==='AbortError'?'Association request timed out. Retry to load this page.':error.message;$('pointRetry').hidden=false;$('pointRetry').onclick=()=>openPointTable(variantKey,resource,page,size);}}
 finally{clearTimeout(timer);}
}
function openResourceSummary(variantKey,resource){
 if(pointResource(resource))return openPointTable(variantKey,resource);
 const v=state.byKey?.get(variantKey)||state.variants.find(item=>item.id===variantKey),summary=v?.resourceSummary?.[resource];if(!summary)return;
 const records=summary.records||[],resourceId=resourceRegistry.find(r=>[r.id,r.label,r.name].includes(resource))?.id||resource;
 const generation=modal(resource+' · reference records',pairs([['Input SV',v.id],['Coordinates',coordinate(v)],['Resource',resource]])+'<p id="summaryRecordsStatus" role="status">Loading matched record IDs…</p><div id="summaryRecordIds" class="record-list"></div><div class="toolbar"><button id="summaryPrev" disabled>Previous</button><span id="summaryPage">Page 1</span><button id="summaryNext" disabled>Next</button><button id="summaryRetry" hidden>Retry</button></div>');
 const list=$('summaryRecordIds'),status=$('summaryRecordsStatus'),prev=$('summaryPrev'),next=$('summaryNext'),label=$('summaryPage'),retry=$('summaryRetry');let page=1,request=0,controller;
 const alive=()=>generation===modalGeneration&&!$('modal').hidden;
 const observer=new MutationObserver(()=>{if(!alive()){controller?.abort();observer.disconnect();}});observer.observe($('modal'),{attributes:true,childList:true});
 const render=items=>{list.replaceChildren();for(const item of items){const b=document.createElement('button');b.className='link';b.textContent=item.recordId||'Record ID not reported';b.dataset.summaryRecord=item.recordKey||'';b.onclick=()=>openReferenceMatches(v,resource,item);list.append(b);}};
 render(records);
 const load=async()=>{const config=window.__SVLINK_EXPORT_API__;if(!config){status.textContent=records.length+' representative records available offline; use the online report for the complete list.';return;}const token=++request;controller?.abort();controller=new AbortController();prev.disabled=next.disabled=true;retry.hidden=true;status.textContent='Loading matched record IDs…';try{const q=new URLSearchParams({variantKey,resource:resourceId,page:String(page),pageSize:'100'}),response=await fetch(config.base+'/records?'+q,{headers:{'X-SVLINK-Export-Token':config.token},signal:controller.signal}),body=await response.json();if(!response.ok)throw new Error(body.error||'Record IDs unavailable');if(!alive()||token!==request)return;render(body.items||[]);status.textContent=body.total?((page-1)*100+1).toLocaleString()+'–'+Math.min(page*100,body.total).toLocaleString()+' of '+body.total.toLocaleString()+' distinct matched records':'No retained matches';label.textContent='Page '+page;prev.disabled=page<=1;next.disabled=!body.hasNext;}catch(error){if(alive()&&token===request&&error.name!=='AbortError'){status.textContent=error.message;retry.hidden=false;}}};
 prev.onclick=()=>{page--;load();};next.onclick=()=>{page++;load();};retry.onclick=load;load();
}
function modal(title,content){modalGeneration++;locusGeneration++;if($('modal').hidden)returnFocus=document.activeElement;$('modal').hidden=false;document.body.classList.add('modal-open');$('modal').innerHTML='<div class="modal-overlay"><div class="modal-panel" role="dialog" aria-modal="true" aria-labelledby="modalTitle"><div class="modal-head"><h2 id="modalTitle">'+esc(title)+'</h2><button class="close" aria-label="Close dialog">×</button></div><div id="modalContent">'+content+'</div></div></div>';renameGenomeHeading();$('modal').querySelector('.close').onclick=closeModal;$('modal').querySelector('.modal-overlay').onclick=e=>{if(e.target.classList.contains('modal-overlay'))closeModal();};$('modal').querySelector('.close').focus();return modalGeneration;}
function closeModal(){modalGeneration++;locusGeneration++;$('modal').hidden=true;document.body.classList.remove('modal-open');$('tooltip').hidden=true;if(returnFocus?.isConnected)returnFocus.focus();}
const externalCache=new Map();
async function loadOpenTargets(targetId){const generation=modalGeneration;
const button=$('loadOpenTargets'),status=$('openTargetsStatus'),body=$('openTargetsBody'),controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),10000);button.disabled=true;status.textContent='Loading external gene evidence…';
try{const response=await fetch('https://api.platform.opentargets.org/api/v4/graphql',{method:'POST',headers:{'content-type':'application/json'},signal:controller.signal,body:JSON.stringify({query:'query GeneEvidence($id:String!){target(ensemblId:$id){id approvedSymbol approvedName biotype associatedDiseases(page:{index:0,size:5}){count rows{score disease{id name}}}}}',variables:{id:targetId}})}),result=await response.json(),target=result.data?.target;if(!response.ok||result.errors||target?.id!==targetId)throw new Error(result.errors?.[0]?.message||'No exact target returned.');const cached={target,retrievedAt:new Date().toISOString()};externalCache.set(targetId,cached);if(generation!==modalGeneration)return;status.textContent='LIVE · '+cached.retrievedAt;body.innerHTML=pairs([['Matched gene ID',target.id],['Approved name',target.approvedName],['Biotype',target.biotype],['Associated diseases',target.associatedDiseases?.count]])+'<p class="muted">Target-level association scores do not classify this input SV. Showing the first five associations.</p><table><thead><tr><th>Disease / phenotype</th><th>Association score</th></tr></thead><tbody>'+(target.associatedDiseases?.rows||[]).map(r=>'<tr><td>'+esc(r.disease.name)+'</td><td>'+Number(r.score).toFixed(3)+'</td></tr>').join('')+'</tbody></table>';}
catch(e){if(generation!==modalGeneration)return;const cached=externalCache.get(targetId);status.textContent=cached?'CACHED · '+cached.retrievedAt:'UNAVAILABLE · '+(e.name==='AbortError'?'Request timed out':e.message);body.textContent=cached?JSON.stringify(cached.target):'Local gene and SV features remain available offline.';}
finally{clearTimeout(timeout);if(generation===modalGeneration)button.disabled=false;}}
document.addEventListener('keydown',e=>{if($('modal').hidden)return;if(e.key==='Escape'){closeModal();e.preventDefault();}if(e.key==='Tab'){const nodes=[...$('modal').querySelectorAll('button,a[href],input,select,summary,[tabindex="0"]')].filter(el=>el.getClientRects().length&&!el.disabled),first=nodes[0],last=nodes.at(-1);if(e.shiftKey&&document.activeElement===first){last.focus();e.preventDefault();}else if(!e.shiftKey&&document.activeElement===last){first.focus();e.preventDefault();}}});
function openVariant(id){const v=state.byKey?.get(id)||state.variants.find(v=>v.id===id);const summary=data.manifest?.offlineVariantIndexAvailable&&!data.manifest?.offlineExplorerAvailable?'<div class=\"notice\">This large report includes the complete input SV index and resource hit presence. Individual annotation records are available in the web workspace or a filtered interactive HTML export.</div>':'';modal('Input SV · '+id,summary+pairs([['Coordinates',coordinate(v)],['SV type',v.type],['Length (VCF SVLEN when available)',fmt(v.length)+' bp'],['Input AF',v.af??'Not reported; not equivalent to AF=0'],['Associated reference resources',(v.resourceMask||[]).join(', ')||'None']])+'<h3>Reference genes</h3>'+geneButtons(v)+'<h3>Annotation records</h3>'+(summary?'<p class=\"muted\">Record IDs are deferred for this large offline package.</p>':resources.map(r=>'<details><summary>'+esc(r)+' · '+hitList(v,r).length+' records</summary>'+hitList(v,r).map(h=>'<button class=\"link\" data-record=\"'+esc(h.detailKey)+'\" data-context=\"'+esc(v.variantKey||v.id)+'\">'+esc(h.recordId)+'</button><br>').join('')+'</details>').join('')));if(scoreRegistry.length)$('modalContent').insertAdjacentHTML('beforeend','<h3>Reference conservation</h3>'+scoreTable(v));bindLinks($('modal'));}

async function openRecord(id,key){const v=state.byKey?.get(id)||state.variants.find(v=>v.id===id),hit=v.annotations.find(h=>h.detailKey===key);const generation=modal('Annotation record · '+hit.resource,'<p role="status">Loading local reference record…</p>');try{await loadScript(hit.detailAsset||'assets/annotation-details/'+key+'.js');if(generation!==modalGeneration)return;const d=window.__SVLINK_ANNOTATION_DETAILS__?.[key];if(!d)throw new Error('Local annotation record is missing: '+key);const attrs=d.parsedAttributes||{},overlap=hit.overlap||overlapFor(v,d);
$('modalContent').innerHTML='<div class="notice">Interval overlap only. SV allele identity and clinical significance were not determined by this annotation.</div>'+pairs([['Resource',d.resourceLabel||d.resource],['Reference ID',d.recordId],['Input SV',v.id+' · '+coordinate(v)+' · '+v.type],['Reference coordinates',coordinate(d.referenceCoordinates)],['Reference SV type',d.referenceType],['Type comparison',v.type===d.referenceType?'Same type; identity not established':'Different or unavailable reference type'],['Input AF',v.af??'Not reported'],['Reference population AF',d.frequency?.value??attrs.AF??'Not reported'],['Overlap',overlapLabel(overlap.status)],['Overlap bp',overlap.bp],['Reciprocal overlap',overlap.reciprocal],['Resource release',resourceRegistry.find(r=>(r.name||r.id)===d.resource)?.releaseLabel||resourceRegistry.find(r=>(r.name||r.id)===d.resource)?.version||'Not supplied in this task']])+'<h3>Resource attributes</h3>'+attributeTable(attrs)+( /gnomad/i.test(d.resourceId||d.resource)?'':'<details><summary>Original annotation record</summary><pre>'+esc(d.rawAttributes||JSON.stringify(d.fields,null,2))+'</pre></details>')+'<button id="saveRecord">Download reference record JSON</button>';$('saveRecord').onclick=()=>download(JSON.stringify({...d,selectedInputSv:v.id,inputCoordinates:{chrom:v.chrom,start:v.start,end:v.end,type:v.type},overlap},null,2),'svlink-reference-record.json','application/json');}catch(e){if(generation!==modalGeneration)return;$('modalContent').innerHTML='<div class="error">'+esc(e.message)+'</div><button id="retryRecord">Retry</button>';$('retryRecord').onclick=()=>openRecord(id,key);}}
function tooltip(node){const show=e=>{const text=node.getAttribute('data-tip');$('tooltip').textContent=text;$('tooltip').hidden=false;const rect=node.getBoundingClientRect();$('tooltip').style.left=Math.max(8,Math.min(window.innerWidth-300,e.clientX||rect.left))+'px';$('tooltip').style.top=Math.min(window.innerHeight-$('tooltip').offsetHeight-10,(e.clientY||rect.top)+18)+'px';};node.onpointerenter=show;node.onpointermove=show;node.onfocus=show;node.onclick=show;node.onpointerleave=()=>$('tooltip').hidden=true;node.onblur=()=>$('tooltip').hidden=true;}
function locusSvg(g,v,region){
const W=1000,left=240,right=980,top=110,row=46,txs=g.transcripts||[],H=top+txs.length*row+18,span=Math.max(1,region.end-region.start+1),x=p=>left+(p-region.start)/span*(right-left),tip=t=>' tabindex="0" data-tip="'+esc(t)+'"';
let svg='<svg xmlns="http://www.w3.org/2000/svg" class="locus-svg" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="'+esc(g.source+' transcripts for '+g.symbol+'; selected '+(v?.id||'no SV'))+'"><text x="12" y="20" class="tx-label">'+esc(g.symbol)+' · '+esc(g.source)+'</text><text x="12" y="38" class="tx-meta">'+txs.length+' transcripts · '+esc(g.strand)+' strand</text><line x1="'+left+'" y1="43" x2="'+right+'" y2="43" stroke="#879aa2"/>';
for(let i=0;i<6;i++){const p=Math.round(region.start+(region.end-region.start)*i/5);svg+='<line x1="'+x(p)+'" x2="'+x(p)+'" y1="38" y2="47" stroke="#879aa2"/><text class="tick" x="'+x(p)+'" y="30" text-anchor="'+(i===0?'start':i===5?'end':'middle')+'">'+esc(fmt(p))+'</text>';}
let foreground='';
if(v&&String(v.chrom).replace(/^chr/,'')===String(g.chrom).replace(/^chr/,'')){
const point=/INS|BND|TRA/.test(v.type),inside=point?v.start>=region.start&&v.start<=region.end:v.start<=region.end&&v.end>=region.start;
if(inside){
const a=Math.max(v.start,region.start),b=Math.min(v.end+1,region.end+1),color={DEL:'#cf687c',DUP:'#9a78be',INV:'#648fba'}[v.type]||'#8b7aa5',markerX=point?x(v.start):(x(a)+x(b))/2,rangeX=point?x(v.start)-3:x(a),rangeWidth=point?6:Math.max(.65,x(b)-x(a)),text='Selected SV\nVariant: '+v.id+'\nChromosome: '+v.chrom+'\nPOS: '+fmt(v.start)+'\nEND: '+fmt(v.end)+'\nType: '+v.type+'\nLength: '+fmt(v.length)+' bp\nFILTER: '+v.filter+'\nInput AF: '+fmt(v.af);
svg+='<rect class="sv-region" x="'+rangeX+'" y="'+(top-2)+'" width="'+rangeWidth+'" height="'+(txs.length*row+4)+'" fill="'+color+'" fill-opacity=".16" stroke="'+color+'" stroke-width="1.4" stroke-dasharray="5 3" pointer-events="none"/>';
foreground='<g class="sv-marker"'+tip(text)+'><title>'+esc(text)+'</title><text class="tick" x="'+left+'" y="65">'+esc(v.type+' · '+v.id)+' · '+esc(fmt(v.length))+' bp'+(point?' · anchor':'')+'</text><line x1="'+rangeX+'" x2="'+(rangeX+rangeWidth)+'" y1="79" y2="79" stroke="'+color+'" stroke-width="3"/><line x1="'+markerX+'" x2="'+markerX+'" y1="72" y2="88" stroke="'+color+'" stroke-width="2"/><polygon class="sv-marker-arrow" points="'+(markerX-6)+',86 '+(markerX+6)+',86 '+markerX+',98" fill="'+color+'"/></g>';
}}
txs.forEach((tx,i)=>{const y=top+i*row;
svg+='<text class="tx-label" x="12" y="'+(y+10)+'">'+esc(tx.transcriptId)+'</text><text class="tx-meta" x="12" y="'+(y+25)+'">'+esc(tx.strand)+' · '+esc(fmt(tx.start))+'–'+esc(fmt(tx.end))+'</text>';
if(tx.end>=region.start&&tx.start<=region.end)svg+='<line x1="'+x(Math.max(tx.start,region.start))+'" x2="'+x(Math.min(tx.end,region.end))+'" y1="'+(y+12)+'" y2="'+(y+12)+'" stroke="#b5c4ca"/>';
(tx.segments||[]).forEach(s=>{if(s.end<region.start||s.start>region.end)return;const a=Math.max(s.start,region.start),b=Math.min(s.end+1,region.end+1),width=Math.max(.45,x(b)-x(a)),fill={UTR5:'#efb4bd',EXON:'#a9d8c4',UTR3:'#aecfe5'}[s.kind]||'#cec1e2',text=g.symbol+'\nTranscript: '+tx.transcriptId+'\nFeature: '+s.kind+'\nExon: '+(s.exonNumber||'not reported')+'\nStart: '+fmt(s.start)+'\nEnd: '+fmt(s.end)+'\nLength: '+fmt(s.end-s.start+1)+' bp\nStrand: '+tx.strand+'\nSource: '+g.source;
svg+='<rect x="'+x(a)+'" y="'+y+'" width="'+width+'" height="24" fill="'+fill+'" stroke="#78939b" stroke-width=".5"'+tip(text)+'><title>'+esc(text)+'</title></rect>';
});});
return svg+foreground+'</svg>';
}
async function openGene(id,variantId){const v=state.byKey?.get(variantId)||state.variants.find(v=>v.id===variantId),gene=state.genes.find(g=>g.id===id)||{id,symbol:id},sources=geneSources(data.manifest,resourceRegistry).sort((a,b)=>Number((gene.resources||[]).includes(b))-Number((gene.resources||[]).includes(a)));modal('Gene · '+gene.symbol,pairs([['Gene ID',gene.id],['Selected input SV',v?v.id+' · '+coordinate(v)+' · '+v.type:'No SV selected']])+'<h3>Gene / SV locus</h3><div class="locus-toolbar"><label>Transcript source <select id="locusSource">'+sources.map(s=>'<option>'+esc(s)+'</option>').join('')+'</select></label><button id="fitGene">Fit gene + SV</button><button id="zoomIn" aria-label="Zoom in">+</button><button id="zoomOut" aria-label="Zoom out">−</button><button id="saveSvg" disabled>Download SVG</button></div><p id="locusStatus" role="status"></p><div id="locus" class="locus-scroll"></div><p class="legend"><i class="swatch" style="background:#efb4bd"></i>5′ UTR · <i class="swatch" style="background:#a9d8c4"></i>Exon · <i class="swatch" style="background:#aecfe5"></i>3′ UTR · dashed overlay: selected SV. INS uses a fixed-width anchor marker.</p><h3>Local resource evidence</h3><p id="geneEvidence"></p><h3>OpenTargets</h3><p class="muted">External gene–disease associations are separate from SV annotation. Local features remain available offline.</p><button id="loadOpenTargets">Load OpenTargets evidence</button><p id="openTargetsStatus">Not loaded · No automatic network request</p><div id="openTargetsBody"></div><a id="openTargets" target="_blank" rel="noopener noreferrer">Open official OpenTargets record</a>');
const geneHits=(v?.annotations||[]).filter(h=>geneResource(h.resource)&&stableGeneId(h.recordId)===stableGeneId(gene.id));if(!geneHits.length&&v?.resourceSummary){for(const [resource,summary]of Object.entries(v.resourceSummary)){if(geneResource(resource))for(const record of summary.records||[]){if(stableGeneId(record.recordId)===stableGeneId(gene.id))geneHits.push({...record,resource,compact:true});}}}$('geneEvidence').textContent=[...new Set(geneHits.map(h=>h.resource+' · '+h.recordId))].join(' | ')||'No matching gene record is included in this offline view.';$('geneEvidence').insertAdjacentHTML('afterend','<details><summary>Original gene annotation records</summary>'+(geneHits.map(h=>'<button class="link" '+(h.compact?'data-resource-summary="'+esc(h.resource)+'" data-resource-record="'+esc(h.recordId)+'"':'data-record="'+esc(h.detailKey)+'"')+' data-context="'+esc(v.variantKey||v.id)+'">'+esc(h.resource+' · '+(h.feature||'record')+' · '+h.recordId)+'</button><br>').join('')||'<p>No matching gene records are included in this offline view.</p>')+'</details>');bindLinks($('modal'));
const resolution=resolveOpenTargetsGeneId(gene),openTargetsButton=$('loadOpenTargets');
if(resolution.id){
 $('openTargets').href='https://platform.opentargets.org/target/'+encodeURIComponent(resolution.id);
 openTargetsButton.onclick=()=>loadOpenTargets(resolution.id);
}else{
 openTargetsButton.disabled=true;
 $('openTargetsStatus').textContent=resolution.status==='ambiguous'?'Unavailable: conflicting gene identifiers.':'Unavailable: no exact Ensembl gene ID is available for this record.';
 $('openTargets').href='https://platform.opentargets.org/search?q='+encodeURIComponent(gene.symbol);
 $('openTargets').textContent='Search Open Targets by gene symbol';
}
let current=null,region=null,full=null;function draw(){if(!current)return;$('locus').innerHTML=locusSvg(current,v,region);$('locus').querySelectorAll('[data-tip]').forEach(tooltip);}
async function load(){
const token=++locusGeneration,generation=modalGeneration,source=$('locusSource').value;
$('saveSvg').disabled=true;$('locus').innerHTML='';current=null;$('locusStatus').textContent='Loading local '+source+' transcript index…';
try{
await loadScript('assets/loci-index.js');
if(token!==locusGeneration||generation!==modalGeneration)return;
const key=source+'|'+stableGeneId(gene.id),path=window.__SVLINK_LOCUS_INDEX__?.[key];
if(!path){
const status=window.__SVLINK_LOCUS_STATUS__?.[key]?.status,alternative=sources.find(s=>s!==source&&(window.__SVLINK_LOCUS_INDEX__?.[s+'|'+stableGeneId(gene.id)]));
const reason=status==='SOURCE_NOT_CONFIGURED'?'No '+source+' transcript source was configured for this report.':status==='NO_TRANSCRIPT_FEATURES'?'The local '+source+' record has no exon/transcript features.':'No matching '+source+' model was found for '+gene.id+' in this report’s local index. GENCODE and RefSeq use different identifiers and may contain different gene models; this does not prove absence from the full RefSeq database.';
$('locusStatus').innerHTML='<span class="muted">'+esc(reason)+'</span>'+(alternative?' <button id="availableSource">Show '+esc(alternative)+' model</button>':'');
if(alternative)$('availableSource').onclick=()=>{$('locusSource').value=alternative;load();};
return;
}
await loadScript(path);
if(token!==locusGeneration||generation!==modalGeneration)return;
current=window.__SVLINK_LOCI__?.[path];
if(!current)throw new Error('Missing locus data in '+path);
const same=v&&String(v.chrom).replace(/^chr/,'')===String(current.chrom).replace(/^chr/,''),start=Math.min(current.start,same?v.start:current.start),end=Math.max(current.end,same?v.end:current.end),pad=Math.max(1,Math.round((end-start+1)*.05));
full={start:Math.max(1,start-pad),end:end+pad};region={...full};
$('locusStatus').textContent=current.transcripts.length+' real '+source+' transcripts · '+current.chrom+' · 1-based inclusive coordinates'+(same?'':' · Selected SV is on another contig or unavailable');
draw();$('saveSvg').disabled=!$('locus').querySelector('svg');
}catch(e){if(token!==locusGeneration||generation!==modalGeneration)return;$('locusStatus').innerHTML='<span class="error">'+esc(e.message)+'</span> <button id="retryLocus">Retry loading file</button>';$('retryLocus').onclick=load;}
}
$('locusSource').onchange=load;$('fitGene').onclick=()=>{region={...full};draw();};function zoom(factor){if(!region)return;const center=(region.start+region.end)/2,half=Math.max(10,(region.end-region.start)*factor/2);region={start:Math.max(1,Math.round(center-half)),end:Math.round(center+half)};draw();}$('zoomIn').onclick=()=>zoom(.5);$('zoomOut').onclick=()=>zoom(2);$('saveSvg').onclick=()=>{if(current)download(locusSvg(current,v,region),gene.id+'-'+current.source+'.svg','image/svg+xml');};await load();}
function chart(title,values,kind){let entries=Object.entries(values||{}),total=entries.reduce((s,x)=>s+Number(x[1]),0);if(kind==='donut')entries=fullCategories(values);let drawing='';if(kind==='donut'&&total){let angle=0;drawing='<svg viewBox="0 0 500 170" aria-label="'+esc(title)+'"><circle cx="90" cy="85" r="58" fill="none" stroke="#e8eef0" stroke-width="24"/>';entries.forEach(([label,n],i)=>{const portion=Number(n)/total*364.424;drawing+='<circle cx="90" cy="85" r="58" fill="none" stroke="'+colors[i%colors.length]+'" stroke-width="24" stroke-dasharray="'+portion+' '+(364.424-portion)+'" stroke-dashoffset="'+(-angle)+'" transform="rotate(-90 90 85)"><title>'+esc(label)+': '+fmt(n)+'</title></circle><rect x="185" y="'+(18+i*19)+'" width="10" height="10" fill="'+colors[i%colors.length]+'"/><text x="203" y="'+(28+i*19)+'">'+esc(label)+' · '+fmt(n)+'</text>';angle+=portion;});drawing+='<text x="90" y="90" text-anchor="middle">'+fmt(total)+'</text></svg>';}else if(entries.length){const max=Math.max(1,...entries.map(x=>Number(x[1]))),h=entries.length*27+20;drawing='<svg viewBox="0 0 500 '+h+'" aria-label="'+esc(title)+'">'+entries.map(([label,n],i)=>'<text x="0" y="'+(i*27+17)+'">'+esc(label)+'</text><rect x="140" y="'+(i*27+4)+'" height="17" width="'+Math.max(0,Number(n)/max*285)+'" fill="'+colors[i%colors.length]+'"><title>'+esc(label)+': '+fmt(n)+'</title></rect><text x="'+(150+Number(n)/max*285)+'" y="'+(i*27+17)+'">'+fmt(n)+'</text>').join('')+'</svg>';}else drawing='<p>Not reported</p>';
return '<article class="chart"><h3>'+esc(title)+'</h3>'+drawing+'<details><summary>Counts · '+fmt(total)+' SVs</summary><table><tbody>'+Object.entries(values||{}).map(([label,n])=>'<tr><th>'+esc(label)+'</th><td>'+fmt(n)+'</td></tr>').join('')+'</tbody></table></details></article>';}
function orderedBins(values,order){return Object.fromEntries([...order.filter(k=>Object.hasOwn(values||{},k)),...Object.keys(values||{}).filter(k=>!order.includes(k))].map(k=>[k,values[k]]));}
function nativeConservationSummary(){
const stats=data.manifest?.conservationSummary||{},entries=Object.entries(stats);
if(scoreRegistry.length||!entries.length)return;
const tab=$('conservationTab'),container=$('conservationSummary');if(!tab||!container)return;tab.hidden=false;
const matrix=$('conservationMatrix');if(matrix){matrix.hidden=true;if(matrix.previousElementSibling)matrix.previousElementSibling.hidden=true;}
container.innerHTML='<table><thead><tr><th>Resource</th><th>SVs with covered bases</th><th>SVs without covered bases</th></tr></thead><tbody>'+entries.map(([id,s])=>'<tr><th>'+esc(resourceRegistry.find(r=>r.id===id)?.label||id)+'</th><td>'+fmt(s.scoredVariants)+'</td><td>'+fmt(s.missingVariants)+'</td></tr>').join('')+'</tbody></table><p class="muted">Reference scores are weighted over covered bases per normalized SV sub-event. INS/BND use reference anchors. Missing coverage is not zero; these are not SV allele-effect predictions. Individual summaries are available in Variant explorer.</p>';
}
function conservationSummary(){const container=$('conservationSummary'),tab=$('conservationTab'),registry=$('specializedRegistry');if(!container||!tab)return;const stats=data.manifest?.conservationSummary||{};tab.hidden=!scoreRegistry.length;if(!scoreRegistry.length)return;container.innerHTML='<div class="metrics">'+scoreRegistry.map(r=>{const s=stats[r.id];return '<div class="metric">'+esc(r.label)+'<strong>'+fmt(s.scoredVariants)+'</strong><small>SV queries with covered reference bases · '+fmt(s.missingVariants)+' missing</small></div>';}).join('')+'</div><p class="muted">'+fmt(overview.variantCount)+' input SVs · 1-based inclusive · DEL/DUP/INV use reference intervals; INS/BND use the primary POS anchor.</p><a href="../text/conservation-scores.tsv" download>Download all SV conservation scores (TSV)</a>';$('conservationCharts').innerHTML=scoreRegistry.map(r=>chart(r.label+' · mean score distribution',orderedBins(stats[r.id].meanBins,r.id==='phylop'?['< -5','-5 to -1','-1 to 0','0 to 1','1 to 2','2 to 5','>= 5','Missing']:['0 to 0.1','0.1 to 0.3','0.3 to 0.5','0.5 to 0.7','0.7 to 0.9','0.9 to 1','Missing']))+chart(r.label+' · reference coverage',orderedBins(stats[r.id].coverageBins,['Complete coverage','Partial coverage','No coverage']))).join('');const types=Object.keys(overview.svTypeCounts||{});$('conservationMatrix').innerHTML='<table><thead><tr><th>Track</th><th>SV type</th><th>Queries</th><th>Scored</th><th>Missing</th><th>Mean query coverage</th></tr></thead><tbody>'+scoreRegistry.map(r=>types.map(t=>{const s=stats[r.id].byType[t];return '<tr><th>'+esc(r.label)+'</th><td>'+esc(t)+'</td><td>'+fmt(s.queries)+'</td><td>'+fmt(s.scored)+'</td><td>'+fmt(s.queries-s.scored)+'</td><td>'+Number(s.meanCoverage*100).toFixed(2)+'%</td></tr>';}).join('')).join('')+'</tbody></table>';if(registry)registry.innerHTML='<h3>Conservation tracks</h3>'+scoreRegistry.map(r=>'<details><summary>'+esc(r.label)+' · '+esc(r.release)+' · '+esc(r.status)+'</summary>'+pairs([['Assembly',r.assembly],['Source resource',r.path],['Source records',fmt(r.records)],['SHA-256',r.sha256],['Queries',fmt(r.queries)],['Score aggregation','Mean over covered bases, length weighted; missing ≠ 0'],['Run time',r.seconds+' seconds'],['Peak process RSS',r.peakRssBytes==null?'Not measured':(r.peakRssBytes/1073741824).toFixed(2)+' GiB']])+'</details>').join('');}
function summary(){const m=data.manifest||{},sampleLabel=m.inputSource?.sourceSamples?'Sites-only · source cohort: '+fmt(m.inputSource.sourceSamples)+' samples':fmt(overview.sampleCount)+' samples';$('identity').textContent=(overview.genomeBuild||'Assembly not confirmed')+' · '+fmt(overview.variantCount)+' input SVs · '+sampleLabel+' · '+(m.savedExample?'Saved example':m.taskId||'Local task');$('scope').textContent=m.analysisScope?.description||'Report scope: '+fmt(overview.variantCount)+' input records; '+Object.keys(overview.chromosomeCounts||{}).length+' contig(s). Verify the task manifest before using this as a whole-cohort report.';if(m.status&&m.status!=='complete'){$('reportStatus').hidden=false;$('reportStatus').textContent='Report status: '+m.status.replaceAll('_',' ')+'. Check Resources & provenance for unavailable or failed resources.';}if(m.inputTruncation&&!m.inputFiltering){$('scope').textContent='Warning: input contained '+fmt(m.inputTruncation.originalRecords)+' SVs; this report annotates the first '+fmt(m.inputTruncation.annotatedRecords)+'. Last included SV ID: '+(m.inputTruncation.lastIncludedSvId||'not reported')+'.';}
$('metrics').innerHTML=[['Input SVs',overview.variantCount,'VCF records'],['Annotated input SVs',overview.annotatedVariantCount,'At least one local resource hit'],['Unique known-SV records',overview.knownSvUniqueRecordCount??overview.knownSvCount,'Distinct resource + record IDs, not input SVs'],['Annotation rows',overview.annotationHitCount,'Includes repeated gene features']].map(([label,n,note])=>'<div class="metric">'+esc(label)+'<strong>'+fmt(n)+'</strong><small>'+esc(note)+'</small></div>').join('');
const missing=overview.alleleFrequencyStatusCounts?.missing??overview.alleleFrequencyBins?.['Not reported']??overview.variantCount;$('summaryNotes').textContent='This is a sites-only input: AF is read only from INFO/AF, and genotype-derived carriers/de novo analysis are not calculable. Input AF is missing for '+fmt(missing)+' SVs; missing does not mean zero or rare. ClinVar: '+(resourceRegistry.some(r=>/clinvar/i.test(r.name||r.id))?'see local resource status':'not run in this task; no clinical conclusion')+'.';
if(m.savedExample){for(const id of ['scope','summaryNotes']){$(id).textContent='';$(id).hidden=true;}}
const lengths=orderedBins(overview.lengthBins,['<50 bp','50-999 bp','1-9.9 kb','10-99.9 kb','100-999.9 kb','>=1 Mb','Not reported']);$('charts').innerHTML=chart('SV type distribution',overview.svTypeCounts,'donut')+chart('Length distribution',lengths)+chart('Contig distribution',overview.chromosomeCounts);
const types=Object.keys(overview.svTypeCounts||{}),counts=overview.resourceVariantTypeCounts||{};$('matrix').innerHTML='<table><thead><tr><th>Resource</th>'+types.map(t=>'<th>'+esc(t)+'</th>').join('')+'</tr></thead><tbody>'+Object.entries(counts).map(([r,c])=>{const entry=resourceRegistry.find(x=>(x.name||x.id||x.label)===r||x.label===r),status=entry?.status;if(status==='UNAVAILABLE'||status==='FAILED')return '<tr><th>'+esc(r)+'</th><td colspan="'+types.length+'"><span class="muted">'+esc(status.replaceAll('_',' '))+'</span></td></tr>';return '<tr><th>'+esc(r)+'</th>'+types.map(t=>'<td>'+fmt(c[t]||0)+'</td>').join('')+'</tr>';}).join('')+'</tbody></table>';
$('resourceRegistry').innerHTML=resourceAuditHtml()+resourceRegistry.map(r=>'<details><summary>'+esc(r.name||r.id)+' · '+esc(r.releaseLabel||r.release||r.version||'Release not supplied')+'</summary>'+pairs([['Resource path',r.path],['SHA-256',r.sha256],['Assembly',r.assembly||data.manifest.assembly?.value||'Not confirmed'],['Provenance status',r.provenanceStatus]])+'</details>').join('')+'<table><thead><tr><th>Resource</th><th>Unique reference records</th><th>Input SVs with associations</th><th>Annotation rows</th></tr></thead><tbody>'+(overview.resourceCoverage||[]).map(r=>'<tr><th>'+esc(r.resource)+'</th><td>'+fmt(r.uniqueRecordCount)+'</td><td>'+fmt(r.overlappingVariantCount)+'</td><td>'+fmt(r.hitCount)+'</td></tr>').join('')+'</tbody></table><p class="muted">Releases are shown only when provided in the manifest. Annotation associations do not by themselves establish pathogenicity.</p>';const manifestNode=$('manifest');if(manifestNode)manifestNode.textContent=JSON.stringify(publicManifest(m),null,2);$('figures').innerHTML='<h3>Scientific figures</h3><div class="figure-list">'+Object.entries(data.figures||{}).map(([key,path])=>'<a href="assets/'+esc(path)+'" download><img loading="lazy" src="assets/'+esc(path)+'" alt="'+esc(key.replaceAll('_',' '))+'"></a>').join('')+'</div>';
$('type').innerHTML='<option value="all">All types</option>'+types.map(t=>'<option>'+esc(t)+'</option>').join('');$('resource').innerHTML='<option value="all">All resources</option>'+(overview.annotationResources||[]).map(r=>'<option>'+esc(r)+'</option>').join('');}
const geneEvidenceFilter = $('geneEvidenceFilter');
const evidenceOptions = Array.from(geneEvidenceFilter.options).filter(option => option.value);
evidenceOptions.forEach(option => { option.disabled = !state.geneEvidenceIndex[option.value]; });
if (evidenceOptions.every(option => option.disabled)) {
  geneEvidenceFilter.disabled = true;
  $('geneFilterNote').textContent = 'Gene evidence filters are unavailable in this report.';
} else {
  const release = (overview.openTargetsEvidence || window.__SVLINK_OPEN_TARGETS_SNAPSHOT__)?.release;
  $('geneFilterNote').textContent = state.geneEvidenceIndex.open_targets_disease
    ? (release ? 'Open Targets ' + release + ' uses reviewed germline EVA and PanelApp Green evidence for this filter. Gene details are queried live.' : 'Uses the report\'s saved Open Targets filter. Gene details are queried live.')
    : 'Shows SVs with a protein-coding gene match.';
}
$('geneFilters').hidden = false;
geneEvidenceFilter.onchange = () => {
  state.geneEvidence = geneEvidenceFilter.value;
  state.page = 1;
  renderRows();
};
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>view(b.dataset.view));['query','minLength','maxLength'].forEach(id=>$(id).oninput=()=>{state.page=1;renderRows();});['type','resource','afStatus','annotatedOnly'].forEach(id=>$(id).onchange=()=>{state.page=1;renderRows();});$('pageSize').onchange=()=>{state.size=Number($('pageSize').value);state.page=1;renderRows();};$('prev').onclick=()=>{state.page--;renderRows();};$('next').onclick=()=>{state.page++;renderRows();};$('go').onclick=()=>{state.page=Number($('pageJump').value)||1;renderRows();};$('pageJump').onkeydown=e=>{if(e.key==='Enter')$('go').click();};$('reset').onclick=()=>{state.search={};state.page=1;state.geneEvidence='';$('geneEvidenceFilter').value='';['query','minLength','maxLength'].forEach(id=>$(id).value='');['type','resource','afStatus'].forEach(id=>$(id).value='all');$('annotatedOnly').checked=false;renderHeader();renderRows();};$('restoreColumns').onclick=()=>{state.columns=columns.map(c=>c[0]);visibility();renderHeader();renderRows();};$('export').onclick=exportTsv;summary();conservationSummary();nativeConservationSummary();
if (data.manifest?.referenceContext?.status === 'FAILED') {
  const message = 'dbNSFP reference background failed. Completed annotations are available.';
  const status = $('reportStatus');
  status.hidden = false;
  status.textContent = 'Report status: partial. ' + message;
  const registry = $('resourceRegistry');
  if (registry) {
    const note = document.createElement('p');
    note.textContent = message;
    registry.prepend(note);
  }
}
}
