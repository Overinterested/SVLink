const assert=require('node:assert/strict');
const {carrierGroups,fullCategories,numericMatch,overlapFor,makeTsv,stableGeneId}=require('./report.js');
const {isPointResource,pointFields,pointLabel,pointValue}=require('./report.js');
const {geneSources}=require('./report.js');
const {matchedVariant,groupReferenceHits}=require('./report.js');
const breakends={id:'bnd',chrom:'1',start:25,end:25,type:'BND',subEvents:[
  {subEvent:'local',chrom:'1',start:25,end:25,type:'BND'},
  {subEvent:'remote',chrom:'2',start:150,end:150,type:'BND'}
]};
const local={detailKey:'first',recordId:'rs1',resource:'GWAS',subEvent:'local',overlap:{bp:1}};
const remote={...local,subEvent:'remote',overlap:{bp:0}};
const second={...local,detailKey:'second'};
assert.deepEqual(groupReferenceHits([local,remote,second]),[
  {record:local,matches:[local,remote]}, {record:second,matches:[second]}
]);
assert.deepEqual(groupReferenceHits([{recordId:'old',resource:'GWAS'}])[0].matches,[]);
assert.equal(matchedVariant(breakends,remote).chrom,'2');
assert.equal(matchedVariant(breakends,remote).start,150);
assert.equal(matchedVariant(breakends,{subEvent:'unknown'}),null);
assert.equal(matchedVariant(breakends,{}),null);
const legacyInterval={chrom:'1',start:25,end:100,type:'DEL'};
assert.equal(matchedVariant(legacyInterval,{}),legacyInterval);
assert.deepEqual(geneSources({locusSources:{GENCODE:0,'Private gene model':1}},[]),['Private gene model']);
assert.deepEqual(geneSources({},[{id:'custom',label:'My model',category:'gene'}]),['My model']);
assert.deepEqual(geneSources({},[]),['GENCODE','RefSeq']);
assert.equal(isPointResource({id:'gwas_catalog'}),true);
assert.equal(isPointResource({id:'custom',recordKind:'point'}),true);
assert.equal(isPointResource({id:'GENCODE',start:10,end:10}),false);
assert.equal(isPointResource({id:'gwas_name_but_interval',annotationKind:'interval'}),false);
const snp={recordId:'association',parsedAttributes:{SNPS:'rs1','P-VALUE':'1E-400','OR or BETA':'0'}};
assert.equal(pointLabel(snp),'rs1');
assert.equal(pointValue(snp,'P-VALUE'),'1E-400');
assert.equal(pointValue(snp,'OR or BETA'),'0');
assert.equal(pointFields({id:'gwas_catalog'}).some(([key])=>key==='STUDY ACCESSION'),true);
assert.equal(Object.values(carrierGroups({'1':700,'405':5,'200':295})).reduce((s,n)=>s+n,0),1000);
assert.equal(carrierGroups({'405':5})['201+'],5);
const categories=Object.fromEntries(Array.from({length:12},(_,i)=>['type'+i,i+1]));
assert.equal(fullCategories(categories).reduce((s,row)=>s+row[1],0),78);
assert.equal(fullCategories(categories).length,8);
assert.equal(numericMatch(10000,'>=10000'),true);
assert.equal(numericMatch(999,'>=10000'),false);
assert.equal(numericMatch(null,'=0'),false);
assert.equal(numericMatch(0,'=0'),true);
assert.equal(numericMatch(.001,'<0.01'),true);
assert.equal(stableGeneId('ENSG00000186092.7'),'ENSG00000186092');
assert.equal(stableGeneId('OR4F5'),'OR4F5');
assert.throws(()=>numericMatch(100,'>=hello'),/Invalid numeric filter/);
assert.equal(overlapFor({type:'INS',start:10059,end:10060,chrom:'1'},{referenceType:'DUP',referenceCoordinates:{chrom:'chr1',start:10000,end:295666}}).status,'interval_metric_not_applicable');
assert.equal(overlapFor({type:'DEL',start:100,end:200,chrom:'1'},{referenceType:'DEL',referenceCoordinates:{chrom:'chr1',start:150,end:250}}).bp,51);
console.log('Report arithmetic and numeric-filter regression checks passed');
const rows=Array.from({length:490},(_,i)=>({id:'sv'+i,length:i,type:'DEL'}));
const text=makeTsv(rows,[['id','SV ID'],['length','Length (bp)']],(v,k)=>v[k]);
assert.equal(text.trim().split('\n').length,491);
assert.equal(text.split('\n')[0],'SV ID\tLength (bp)');
assert.equal(text.trim().split('\n').at(-1),'sv489\t489');
console.log('Headed selected-column export includes all 490 rows');
