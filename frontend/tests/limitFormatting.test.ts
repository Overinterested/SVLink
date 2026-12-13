import assert from 'node:assert/strict';
import test from 'node:test';
import { formatLimitBytes, formatLimitLength, formatLimitCount } from '../src/utils/limitFormatting.ts';

test('default limits use compact units without changing their values', () => {
  assert.equal(formatLimitLength(1_000_000), '1 Mb');
  assert.equal(formatLimitBytes(500_000_000, 'decimal'), '500 MB');
  assert.equal(formatLimitBytes(2_147_483_648), '2 GiB');
  assert.equal(formatLimitCount(1_000_000), '1 million');
});

test('custom limits retain their exact value', () => {
  assert.equal(formatLimitLength(1_500_000), '1.5 Mb');
  assert.equal(formatLimitLength(1_000_001), '1,000,001 bp');
  assert.equal(formatLimitBytes(1_572_864), '1.5 MiB');
  assert.equal(formatLimitBytes(2_147_483_649), '2,147,483,649 bytes');
  assert.equal(formatLimitCount(1_200_001), '1,200,001');
});
