'use strict';
(() => {
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const point=t=>/^(INS|BND|TRA)$/.test(t||'');
 function pair(v,d){
  const r=d.referenceCoordinates,valid=c=>c&&Number.isFinite(c.start)&&Number.isFinite(c.end)&&c.start>=1&&c.end>=c.start;
  if(!valid(v)||!valid(r))return {status:'coordinates_unavailable',bp:null};
  const inputEnd=point(v.type)?v.start:v.end,referenceEnd=point(d.referenceType)?r.start:r.end;
  const same=String(v.chrom).replace(/^chr/,'')===String(r.chrom).replace(/^chr/,'');
  const start=Math.max(v.start,r.start),end=Math.min(inputEnd,referenceEnd),bp=same?Math.max(0,end-start+1):0;
  const anchor=point(v.type)||point(d.referenceType);
  return {status:same?(anchor?'anchor':'interval'):'different_contig',bp,start:bp?start:null,end:bp?end:null,inputEnd,referenceEnd,
   inputFraction:anchor?null:bp/(inputEnd-v.start+1),referenceFraction:anchor?null:bp/(referenceEnd-r.start+1)};
 }
 function svg(v,d,region,width=1000){
  const m=pair(v,d),r=d.referenceCoordinates;if(m.bp==null)return '<p>Coordinates unavailable for this reference record.</p>';
  if(m.status==='different_contig')return '<svg xmlns="http://www.w3.org/2000/svg" class="locus-svg reference-locus-svg" viewBox="0 0 1000 140" role="img" aria-label="Input SV and reference on different contigs"><text x="20" y="40">'+esc('Input SV · '+v.chrom+':'+v.start+'–'+v.end)+'</text><text x="20" y="75">'+esc('Reference record · '+r.chrom+':'+r.start+'–'+r.end)+'</text><text x="20" y="115">Different contigs · 0 bp overlap</text></svg>';
  const start=Math.min(v.start,r.start),end=Math.max(m.inputEnd,m.referenceEnd),pad=Math.max(1,Math.round((end-start+1)*.04));
  const W=Math.max(300,Math.min(1000,width)),a=region?.start??Math.max(1,start-pad),b=region?.end??end+pad,left=W<600?95:150,right=W-25,H=240,x=p=>left+(p-a)/Math.max(1,b-a+1)*(right-left);
  let out='<svg xmlns="http://www.w3.org/2000/svg" class="locus-svg reference-locus-svg" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="Input SV and selected reference record overlap"><line x1="'+left+'" x2="'+right+'" y1="40" y2="40" stroke="#879aa2"/>';
  const ticks=W<600?3:5;
  for(let i=0;i<ticks;i++){const p=Math.round(a+(b-a)*i/(ticks-1));out+='<text x="'+x(p)+'" y="27" font-size="12" text-anchor="'+(i===0?'start':i===ticks-1?'end':'middle')+'">'+p.toLocaleString('en-US')+'</text>';}
  if(m.bp&&m.status!=='different_contig')out+='<rect class="pair-overlap-band" x="'+x(Math.max(a,m.start))+'" y="64" width="'+Math.max(2,x(Math.min(b+1,m.end+1))-x(Math.max(a,m.start)))+'" height="114" fill="#d8ac3c" opacity=".18"/>';
  for(const [label,c,finish,y,color,id]of [['Input SV',v,m.inputEnd,78,'#cf687c',v.id],['Reference record',r,m.referenceEnd,138,'#378f80',d.recordId]]){
   out+='<text x="12" y="'+(y+15)+'" font-size="'+(W<600?11:13)+'">'+(W<600&&label==='Reference record'?'Reference':label)+'</text>';
   if(finish>=a&&c.start<=b){const tip=id+' · '+c.chrom+':'+c.start+'–'+c.end;out+='<rect class="pair-interval" x="'+x(Math.max(a,c.start))+'" y="'+y+'" width="'+Math.max(3,x(Math.min(b+1,finish+1))-x(Math.max(a,c.start)))+'" height="25" fill="'+color+'" tabindex="0"><title>'+esc(tip)+'</title></rect>';}
  }
  out+='<text x="'+left+'" y="205" font-size="14" font-weight="600">'+esc(m.status==='different_contig'?'Different contigs · 0 bp':(m.status==='anchor'?'POS anchor overlap: ':'Overlap: ')+m.bp.toLocaleString('en-US')+' bp')+'</text>';
  return out+'</svg>';
 }
 function mount(container,v,d,helpers){
  const m=pair(v,d),r=d.referenceCoordinates;let region=null;
  const coord=c=>c?c.chrom+':'+c.start?.toLocaleString('en-US')+'–'+c.end?.toLocaleString('en-US'):'Unavailable';
  const percent=x=>x==null?'Not applicable':(x*100).toFixed(2)+'%';
  container.innerHTML='<h3>Genome locus</h3><dl class="detail-grid"><dt>Input SV</dt><dd>'+esc(v.id)+' · '+esc(coord(v))+' · '+esc(v.type)+'</dd><dt>Reference record</dt><dd>'+esc(d.recordId)+' · '+esc(coord(r))+' · '+esc(d.referenceType||'Interval')+'</dd><dt>'+(m.status==='anchor'?'POS anchor overlap':'Overlap length')+'</dt><dd><strong id="referenceOverlapBp">'+(m.bp==null?'Unavailable':m.bp.toLocaleString('en-US')+' bp')+'</strong></dd>'+(m.status==='interval'?'<dt>Input / reference overlap</dt><dd>'+percent(m.inputFraction)+' / '+percent(m.referenceFraction)+'</dd>':'')+'</dl>'+
   (m.status==='anchor'?'<p class="muted">Anchor overlap measures the displayed positions only.</p>':'')+
   '<div class="locus-toolbar"><button data-pair-fit>Fit both intervals</button><button data-pair-in aria-label="Zoom in on reference overlap">+</button><button data-pair-out aria-label="Zoom out on reference overlap">−</button><button data-pair-save>Download SVG</button></div><div class="locus-scroll" data-pair-canvas></div>';
  const draw=()=>{container.querySelector('[data-pair-canvas]').innerHTML=svg(v,d,region,container.clientWidth-2);};draw();
  container.querySelector('[data-pair-fit]').onclick=()=>{region=null;draw();};
  const zoom=f=>{if(m.bp==null)return;const a=region?.start??Math.min(v.start,r.start),b=region?.end??Math.max(m.inputEnd,m.referenceEnd),c=(a+b)/2,h=Math.max(5,(b-a+1)*f/2);region={start:Math.max(1,Math.floor(c-h)),end:Math.ceil(c+h)};draw();};
  container.querySelector('[data-pair-in]').onclick=()=>zoom(.5);container.querySelector('[data-pair-out]').onclick=()=>zoom(2);
  container.querySelector('[data-pair-save]').onclick=()=>helpers.download(svg(v,d,region),'SVLink-reference-locus.svg','image/svg+xml');
 }
 if(typeof module!=='undefined')module.exports={pair,svg};
 if(typeof window!=='undefined')window.SVLinkReferenceLocus={mount};
})();
