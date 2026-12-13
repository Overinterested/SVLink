import assert from 'node:assert/strict';
import test from 'node:test';
import { locusTicks, visibleLocusInterval, referenceOverlap, sameContig } from '../src/utils/genomeLocus.ts';

test('locus clips long source records to its window without changing source coordinates', () => {
  const record = { recordKey: 'key', recordId: 'source', resourceId: 'db', chrom: 'chr1', start: 5, end: 200 };
  assert.deepEqual(visibleLocusInterval(record, { chrom: '1', start: 10, end: 100 }), { start: 10, end: 100, clipped: true });
  assert.deepEqual(record, { recordKey: 'key', recordId: 'source', resourceId: 'db', chrom: 'chr1', start: 5, end: 200 });
  assert.equal(visibleLocusInterval(record, { chrom: '2', start: 10, end: 100 }), null);
  assert.equal(visibleLocusInterval({ ...record, chrom: 'CHRM' }, { chrom: 'MT', start: 10, end: 100 })?.start, 10);
  assert.equal(visibleLocusInterval(record, { chrom: '1', start: 201, end: 300 }), null);
  assert.deepEqual(locusTicks(10, 10), [10]);
});

test('clicked reference locus uses inclusive coordinates and distinguishes insertion anchors', () => {
  const a={chrom:'1',start:100,end:200,type:'DEL'},b={chrom:'chr1',start:150,end:250,type:'DUP'};
  assert.equal(referenceOverlap(a,b)?.bp,51);
  assert.equal(referenceOverlap(a,{...b,start:200})?.bp,1);
  assert.equal(referenceOverlap(a,{...b,start:201})?.bp,0);
  assert.equal(referenceOverlap(a,{...b,chrom:'2'})?.bp,0);
  assert.equal(referenceOverlap({ ...a, chrom: 'chrM' }, { ...b, chrom: 'MT' })?.same, true);
  assert.equal(sameContig('CHR1', '1'), true);
  assert.equal(sameContig('chr1', 'chr2'), false);
  const anchor=referenceOverlap({...a,type:'INS'}, {...b,start:90});
  assert.equal(anchor?.bp,1);assert.equal(anchor?.anchor,true);assert.equal(anchor?.inputFraction,null);
  assert.equal(referenceOverlap(a,{...b,end:null}),null);
});
