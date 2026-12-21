import assert from 'node:assert/strict';
import test from 'node:test';
import { registerHooks } from 'node:module';

registerHooks({ resolve(specifier, context, nextResolve) {
  if (context.parentURL?.includes('/frontend/src/') && specifier.startsWith('.') && !/\.[a-z]+$/i.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { default: api } = await import('../src/services/api.ts');
const { taskService, openTaskFile } = await import('../src/services/taskService.ts');

test('task reads and exports use the task ID without a task access header', async () => {
  const requests: any[] = [];
  api.defaults.adapter = async (config) => {
    if (config.url === '/system/config') return { data: {}, status: 200, statusText: 'OK', headers: {}, config };
    requests.push(config);
    const data = config.url === '/tasks/annotate' ? { taskId: 'task-one' } : config.url === '/files/upload' ? { fileId: 'file-one', accessToken: 'upload-secret' } : { exportId: 'export-one', status: 'QUEUED', format: 'tsv' };
    return { data, status: 200, statusText: 'OK', headers: {}, config };
  };
  const file = new File(['##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'], 'sites.vcf');
  await taskService.uploadFile(file);
  assert.equal(requests[0].timeout, 0, 'streaming upload must not inherit the 30 second JSON request deadline');
  await taskService.submitAnnotateTask({ inputFileIds: ['file-one'] });
  assert.equal(JSON.parse(requests[1].data).uploadTokens['file-one'], 'upload-secret');
  await taskService.getVariants('task-one', { pageSize: 500 });
  assert.equal(requests[2].params.pageSize, 100);
  assert.equal(requests[2].headers.get('X-Task-Token'), undefined);
  await taskService.createExport('task-one', 'tsv', { chrom: '1' }, ['id', 'position', 'gene', 'resource-ClinVar']);
  assert.deepEqual(JSON.parse(requests[3].data), { format: 'tsv', filters: { chrom: '1' }, columns: ['id', 'chrom', 'start', 'end', 'genes', 'resource-ClinVar'], annotationColumns: [], separator: ',' });
  assert.equal(requests[3].headers.get('X-Task-Token'), undefined);
  assert.equal(requests.filter((item) => item.url.endsWith('/variants')).length, 1);
  await taskService.getVariantAnnotations('task-one', 'input:42', { page: 2, pageSize: 500 });
  assert.equal(requests[4].url, '/tasks/task-one/variants/by-key/input%3A42/annotations');
  assert.equal(requests[4].params.pageSize, 100);
  assert.equal(requests[4].params.page, 2);
  assert.equal(requests[4].headers.get('X-Task-Token'), undefined);
  const controller = new AbortController();
  await taskService.getGenomeLocus('task-one', 'input:42', { page: 2, pageSize: 500, resource: 'encode' }, controller.signal);
  assert.equal(requests[5].url, '/tasks/task-one/variants/by-key/input%3A42/genome-locus');
  assert.deepEqual(requests[5].params, { page: 2, pageSize: 100, resource: 'encode' });
  assert.equal(requests[5].signal, controller.signal);
  assert.equal(requests[5].headers.get('X-Task-Token'), undefined);
  await taskService.getAnnotationHitByKey('task-one', 'input:42', 'gene', 'resource-key:occurrence:123', controller.signal);
  assert.equal(requests[6].url, '/tasks/task-one/variants/by-key/input%3A42/annotations/gene/resource-key%3Aoccurrence%3A123');
  assert.equal(requests[6].signal, controller.signal);
});

test('full VCF reaches the upload boundary for server-side projection', async () => {
  let requests = 0;
  api.defaults.adapter = async (config) => { requests++; return { data: { id: 'projected' }, status: 200, statusText: 'OK', headers: {}, config }; };
  await taskService.uploadFile(new File(['#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tpatient\n'], 'sample.vcf'));
  assert.equal(requests, 1);
});

test('browser downloads use task ID routes without a cookie session', async () => {
  const requests: any[] = []; const opened: string[] = [];
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { origin: 'https://sdfa.example' } } });
  Object.defineProperty(globalThis, 'document', { configurable: true, value: { createElement: () => ({ href: '', click() { opened.push(this.href); } }) } });
  api.defaults.adapter = async (config) => { requests.push(config); return { data: {}, status: 200, statusText: 'OK', headers: {}, config }; };
  await taskService.downloadResult('task-download');
  assert.equal(opened[0], 'https://sdfa.example/svlink/api/v1/tasks/task-download/download');
  await taskService.downloadAssociationTsv('task-download');
  assert.equal(opened[1], 'https://sdfa.example/svlink/api/v1/tasks/task-download/exports/stream?kind=associations&format=tsv');
  await taskService.downloadHtmlReport('task-download');
  assert.equal(opened[2], 'https://sdfa.example/svlink/api/v1/tasks/task-download/export/html/download');
  await assert.rejects(openTaskFile('task-download', 'https://other.example/file'), /invalid download/);
  await assert.rejects(openTaskFile('task-download', '/svlink/api/v1/tasks/task-download/download?token=secret'), /invalid download/);
  assert.equal(requests.length, 0);
});

test('selected attributes and resource-only downloads submit native streaming forms', async () => {
  const requests: any[] = [];
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { setTimeout: (cleanup: () => void) => cleanup() } });
  Object.defineProperty(globalThis, 'document', { configurable: true, value: {
    body: { appendChild() {} },
    createElement: () => ({ style: {}, appendChild(input: any) { this.input=input; }, input: null as any,
      submit() { requests.push(JSON.parse(this.input.value)); }, remove() {} }),
  } });
  await taskService.downloadStreamExport('task-one',['id','position','gene'],{annotatedOnly:true,resource:undefined},[{resourceId:'gnomad_sv',attribute:'AF'}],'|');
  assert.deepEqual(requests[0], {kind:'variants',format:'tsv',columns:['id','chrom','start','end','genes'], filters:{annotatedOnly:true},annotationColumns:[{resourceId:'gnomad_sv',attribute:'AF'}],separator:'|'});
  await taskService.downloadResourceRecords('task-one','input:42','gnomad_sv');
  assert.deepEqual(requests[1], {kind:'references',format:'tsv',columns:[],filters:{variantKey:'input:42',resource:'gnomad_sv'},annotationColumns:[],separator:','});
});
