import assert from 'node:assert/strict';
import test from 'node:test';
import { isPointResource, pointLabel, pointColumns, pointValue, referenceTableColumns, referenceAttributes } from '../src/utils/pointAnnotations.ts';

test('point resources are semantic, not one-base intervals', () => {
  assert.equal(isPointResource({ id: 'gwas_catalog' }), true);
  assert.equal(isPointResource({ id: 'custom', annotationKind: 'point' }), true);
  assert.equal(isPointResource({ id: 'GENCODE', start: 10, end: 10 }), false);
  const record = { recordId: 'association', parsedAttributes: { SNPS: 'rs1', 'P-VALUE': '1E-400', 'OR or BETA': '0' } };
  assert.equal(pointLabel(record), 'rs1');
  assert.equal(pointValue(record, 'P-VALUE'), '1E-400');
  assert.equal(pointValue(record, 'OR or BETA'), '0');
  assert.equal(pointColumns({id:'gwas_catalog'}).some(c=>c.key==='STUDY ACCESSION'),true);
});

test('point resource classification follows task evidence-family metadata', () => {
  assert.equal(isPointResource({ id: 'private_point', label: 'Synthetic point', category: 'other', evidenceFamily: 'point' }), true);
  assert.equal(isPointResource({ id: 'private_interval', category: 'other', evidenceFamily: 'interval' }), false);
  assert.equal(isPointResource({ id: 'private_conservation', category: 'other', evidenceFamily: 'conservation' }), false);
});

test('reference tables include every available attribute and field values', () => {
  const attributes = Array.from({length: 20}, (_, i) => `AF_${i}`);
  const record = {recordId: 'reference', parsedAttributes: {extra: 'source'}, fields: [{field:'AF_19', value:'0'}]};
  const columns = referenceTableColumns({exportAttributes: ['ID','START',...attributes]}, [record]);
  assert.equal(columns.length, 25);
  assert.equal(columns.some(column => column.key === 'AF_19'), true);
  assert.equal(columns.some(column => column.key === 'extra'), true);
  assert.equal(columns.some(column => column.key === 'START'), false);
  assert.equal(pointValue(record, 'AF_19'), '0');
});

test('reference tables hide storage fields and superseded originalRecord metadata', () => {
  const resource = {id:'segdup', exportAttributes:['originalRecord','contig_rank','start','source_record_id','raw']};
  const columns = referenceTableColumns(resource,[{parsedAttributes:{chromStart:'100',otherChrom:'chr2',fracMatch:'0.9'}}]);
  assert.deepEqual(columns.map(column=>column.key),['recordId','chrom','position','end','chromStart','otherChrom','fracMatch']);
  const unresolved=referenceTableColumns(resource,[{parsedAttributes:{originalRecord:'unparsed'}}]);
  assert.ok(unresolved.some(column=>column.key==='originalRecord'),'Do not hide source text when parsing has not succeeded');
});

test('reference details combine gene fields and parsed attributes, with parsed values taking priority', () => {
  const record = {
    parsedAttributes: {gene_id:'PRIVATE_G1', transcript_id:'PRIVATE_T1', exon_id:'PRIVATE_E1'},
    fields: [{field:'feature_type',value:'exon'},{field:'source',value:'private'},{field:'strand',value:'1'},{field:'gene_id',value:'legacy'}],
  };
  assert.deepEqual(Object.fromEntries(referenceAttributes(record)), {
    gene_id:'PRIVATE_G1', transcript_id:'PRIVATE_T1', exon_id:'PRIVATE_E1', source:'private', feature_type:'exon', strand:'1',
  });
});

test('reference details reuse table projection to omit coordinates and storage wrappers', () => {
  const record = {
    parsedAttributes:{START:100,start:100,END:200,raw:'raw JSON',attributes:'wrapped JSON',AF:0,flag:false},
    fields:[{field:'source',value:'private'},{field:'raw',value:'wrapped JSON'},{field:'missing',value:null}],
  };
  assert.deepEqual(Object.fromEntries(referenceAttributes(record)),{AF:0,flag:false,source:'private'});
});

test('reference coordinate values include the source End without a component-specific fallback', () => {
  const record = {referenceCoordinates:{chrom:'chr1',start:100,end:150},parsedAttributes:{end:999}};
  assert.equal(pointValue(record,'chrom'),'chr1');
  assert.equal(pointValue(record,'position'),100);
  assert.equal(pointValue(record,'end'),150);
  assert.equal(pointValue({referenceCoordinates:{end:0}},'end'),0);
  assert.equal(pointValue({referenceCoordinates:{end:null}},'end'),null);
});

test('reference tables and details accept both array and object fields', () => {
  const sourceFields = {feature_type:'exon',source:'private',strand:'1',AF:0,flag:false,raw:'wrapped JSON',missing:null};
  for (const fields of [sourceFields,Object.entries(sourceFields).map(([field,value])=>({field,value}))]) {
    const record = {fields,parsedAttributes:{gene_id:'PRIVATE_G1',source:'curated'}};
    assert.equal(pointValue(record,'feature_type'),'exon');
    assert.equal(pointValue(record,'source'),'curated');
    assert.ok(referenceTableColumns({},[record]).some(column=>column.key==='strand'));
    assert.deepEqual(Object.fromEntries(referenceAttributes(record)),{gene_id:'PRIVATE_G1',source:'curated',feature_type:'exon',strand:'1',AF:0,flag:false});
  }
});
