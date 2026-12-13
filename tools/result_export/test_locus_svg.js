const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/report.js','utf8');
const start=source.indexOf('function locusSvg('),end=source.indexOf('\nasync function openGene(',start);
const context=vm.createContext({esc:x=>String(x),fmt:x=>String(x)});
vm.runInContext(source.slice(start,end),context);
const gene={symbol:'G',source:'GENCODE',strand:'+',chrom:'1',transcripts:[{transcriptId:'T',start:100,end:200,strand:'+',segments:[{kind:'EXON',start:100,end:200,exonNumber:1}]}]};
for(const type of ['DEL','INS','DUP','INV']){
 const svg=context.locusSvg(gene,{id:'sv',chrom:'1',start:130,end:150,type,length:21,filter:'PASS'},{start:90,end:210});
 assert.ok(svg.includes('class="sv-marker-arrow"'),'A visible SV arrow must be rendered');
 assert.ok(svg.indexOf('class="sv-region"')<svg.indexOf('Transcript: T'),'SV region must be behind transcript features');
 assert.ok(svg.indexOf('class="sv-marker-arrow"')>svg.indexOf('class="sv-region"'),'SV arrow must be on top of coverage');
 assert.match(svg,/Selected SV|Variant: sv/);
}
console.log('SV coverage is behind features and its arrow is in a separate foreground lane');
