import assert from 'node:assert/strict';
import test from 'node:test';
import { registerHooks } from 'node:module';
registerHooks({ resolve(specifier, context, nextResolve) {
  if (context.parentURL?.includes('/frontend/src/') && specifier.startsWith('.') && !/\.[a-z]+$/i.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { validateUpload } = await import('../src/utils/uploadValidation.ts');

const header = '##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO';
test('uploads must be strictly smaller than 500 decimal MB before streaming', async () => {
  for (const size of [500_000_000, 500_000_001]) {
    const file = new File([`${header}\n`], 'sites.vcf');
    Object.defineProperty(file, 'size', { value: size });
    file.stream = () => { throw new Error('Oversized input must not be read'); };
    await assert.rejects(validateUpload(file), /smaller than 500,000,000 bytes/);
  }
  const file = new File([`${header}\n`], 'sites.vcf');
  Object.defineProperty(file, 'size', { value: 499_999_999 });
  await validateUpload(file);
});
test('sites-only VCF and BED are accepted without reading the full file', async () => {
  await validateUpload(new File([`${header}\n1\t100\t.\tN\t<DEL>\t.\tPASS\tEND=200\n`], 'sites.vcf'));
  await validateUpload(new File(['chr1\t10\t50\n'], 'sites.bed'));
});
test('valid header is accepted when one browser stream chunk exceeds the old 8 MiB guard', async () => {
  const payload = new Uint8Array(8 * 1024 * 1024 + 1024);
  payload.set(new TextEncoder().encode(`${header}\n`));
  const file = new File([payload], 'large-chunk.vcf');
  file.stream = () => new ReadableStream({
    start(controller) {
      controller.enqueue(payload);
      controller.close();
    },
  });
  await validateUpload(file);
});
test('full VCF with sample columns and FORMAT metadata is accepted for server projection', async () => {
  await validateUpload(new File([`${header}\tFORMAT\tpatient\n`], 'sample.vcf'));
  await validateUpload(new File([`##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">\n${header}\n`], 'metadata.vcf'));
});
test('sample and pedigree metadata can be removed by the server', async () => {
  for (const kind of ['SAMPLE', 'PEDIGREE', 'INDIVIDUAL']) {
    await validateUpload(new File([`##${kind}=<ID=patient>\n${header}\n`], 'sites.vcf'));
  }
});
test('unsupported files and absent VCF header are rejected', async () => {
  await assert.rejects(validateUpload(new File(['anything'], 'data.sdf')), /VCF|BED/);
  await assert.rejects(validateUpload(new File(['1\t100\t.\tN\t<DEL>\t.\tPASS\tEND=200\n'], 'missing.vcf')), /header/);
});
test('gzip full VCF is accepted without a whole-file text read', async () => {
  const compressed = new Blob([`${header}\tFORMAT\tpatient\n`]).stream().pipeThrough(new CompressionStream('gzip'));
  const file = new File([await new Response(compressed).blob()], 'sample.vcf.gz');
  file.text = async () => { throw new Error('Whole-file text read is forbidden'); };
  await validateUpload(file);
});
test('gzip sites-only VCF is accepted and unsupported browser decompression fails closed', async () => {
  const compressed = new Blob([`${header}\n`]).stream().pipeThrough(new CompressionStream('gzip'));
  const file = new File([await new Response(compressed).blob()], 'sites.vcf.gz');
  await validateUpload(file);
  const original = globalThis.DecompressionStream;
  Object.defineProperty(globalThis, 'DecompressionStream', { configurable: true, value: undefined });
  try { await assert.rejects(validateUpload(file), /cannot validate gzip|No file was uploaded/); }
  finally { Object.defineProperty(globalThis, 'DecompressionStream', { configurable: true, value: original }); }
});
