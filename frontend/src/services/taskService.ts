import api from './api';
import type { TaskRequest, TaskResponse, Task, UploadedFile, TaskStats, SvSummary, ResultOverview, ResultPage, GeneDetail, KnownSvDetail, GeneLocus, GenomeLocus, AnnotationResource, ResourceRun, EntityPage, ExportArtifact, AnnotationHit } from '../types';
import { validateUpload } from '../utils/uploadValidation';
import { ENABLE_GWAS } from '../utils/features';
import { API_BASE_URL } from '../utils/constants';
import { getSystemConfig } from './systemConfigService';
import { isAxiosError } from 'axios';

const uploadTokens = new Map<string, string>();
const submitted = (response: { data: TaskResponse }) => response.data;
function submissionFailure(error: unknown): never {
  if (isAxiosError(error) && [400, 403, 409, 413, 422].includes(error.response?.status ?? 0)) {
    const reason: unknown = error.response?.data?.message;
    if (typeof reason === 'string' && reason.trim()) throw new Error(reason);
  }
  throw error;
}
const withUploadTokens = (request: TaskRequest): TaskRequest => ({ ...request, uploadTokens: Object.fromEntries(request.inputFileIds.map((id) => [id, request.uploadTokens?.[id] || uploadTokens.get(id) || ''])) });

export async function openTaskFile(taskId: string, path: string, newTab = false): Promise<void> {
  const url = new URL(path, window.location.origin);
  const prefix = `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/`;
  if (url.origin !== window.location.origin || !url.pathname.startsWith(prefix) || (url.search && !(url.pathname === `${prefix}exports/stream` && url.search === '?kind=associations&format=tsv')) || url.hash) throw new Error('The service returned an invalid download URL.');
  const tab = newTab ? window.open('about:blank', '_blank') : null;
  if (tab) tab.opener = null;
  try {
    if (newTab && tab) tab.location.replace(url.href);
    else {
      const anchor = document.createElement('a'); anchor.href = url.href;
      if (newTab) { anchor.target = '_blank'; anchor.rel = 'noopener noreferrer'; }
      else anchor.download = '';
      anchor.click();
    }
  } catch (error) { tab?.close(); throw error; }
}

export const taskService = {
  getAnnotationResources(signal?: AbortSignal): Promise<AnnotationResource[]> {
    return api.get('/resources/annotation', { signal }).then((res) => res.data);
  },
  getSnvResources(signal?: AbortSignal): Promise<any[]> {
    return api.get('/resources/snv', { signal }).then((res) => res.data);
  },
  getResourceRuns(taskId: string, signal?: AbortSignal): Promise<ResourceRun[]> {
    return api.get(`/tasks/${taskId}/resource-runs`, { signal }).then((res) => Array.isArray(res.data) ? res.data : res.data.resources || res.data.runs || []);
  },
  submitAnnotateTask(request: TaskRequest): Promise<TaskResponse> {
    return api.post('/tasks/annotate', withUploadTokens(request)).then(submitted).catch(submissionFailure);
  },

  submitGwasTask(request: TaskRequest): Promise<TaskResponse> {
    if (!ENABLE_GWAS) return Promise.reject(new Error('GWAS is unavailable in this deployment.'));
    return api.post('/tasks/gwas', withUploadTokens(request)).then(submitted);
  },

  getTaskStatus(taskId: string, signal?: AbortSignal): Promise<Task> {
    return api.get(`/tasks/${taskId}`, { signal }).then((res) => ({ ...res.data, id: res.data.taskId }));
  },

  getSvSummary(taskId: string): Promise<SvSummary> {
    return api.get(`/tasks/${taskId}/summary`).then((res) => res.data);
  },

  getOverview(taskId: string): Promise<ResultOverview> {
    return api.get(`/tasks/${taskId}/overview`).then((res) => res.data);
  },

  getVariants(taskId: string, params: Record<string, unknown> = {}, signal?: AbortSignal): Promise<ResultPage> {
    return api.get(`/tasks/${taskId}/variants`, { params: { ...params, pageSize: Math.min(100, Number(params.pageSize) || 25) }, signal }).then((res) => res.data);
  },

  getVariant(taskId: string, variantId: string): Promise<any> {
    return api.get(`/tasks/${taskId}/variants/${encodeURIComponent(variantId)}`).then((res) => res.data);
  },
  getVariantByKey(taskId: string, variantKey: string): Promise<any> {
    return api.get(`/tasks/${taskId}/variants/by-key/${encodeURIComponent(variantKey)}`).then((res) => res.data);
  },
  getVariantAnnotations(taskId: string, variantKey: string, params: Record<string, unknown>, signal?: AbortSignal): Promise<EntityPage<AnnotationHit>> {
    return api.get(`/tasks/${taskId}/variants/by-key/${encodeURIComponent(variantKey)}/annotations`, { params: { ...params, pageSize: Math.min(100, Number(params.pageSize) || 100) }, signal }).then((res) => res.data);
  },
  getReferenceRecords(taskId: string, variantKey: string, resource: string, page: number, pageSize: number, signal?: AbortSignal): Promise<EntityPage<AnnotationHit>> {
    return api.get(`/tasks/${taskId}/variants/by-key/${encodeURIComponent(variantKey)}/reference-records`, { params: {resource,page,pageSize},signal }).then((res)=>res.data);
  },
  getAnnotationHit(taskId: string, variantId: string, resource: string, recordId: string): Promise<any> {
    return api.get(`/tasks/${taskId}/variants/${encodeURIComponent(variantId)}/annotations/${encodeURIComponent(resource)}/${encodeURIComponent(recordId)}`).then((res) => res.data);
  },
  getAnnotationHitByKey(taskId: string, variantKey: string, resource: string, recordId: string, signal?: AbortSignal): Promise<any> {
    return api.get(`/tasks/${taskId}/variants/by-key/${encodeURIComponent(variantKey)}/annotations/${encodeURIComponent(resource)}/${encodeURIComponent(recordId)}`, { signal }).then((res) => res.data);
  },

  getGenes(taskId: string, params: Record<string, unknown> = {}, signal?: AbortSignal): Promise<EntityPage<GeneDetail>> {
    return api.get(`/tasks/${taskId}/genes`, { params: { ...params, pageSize: Math.min(100, Number(params.pageSize) || 25) }, signal }).then((res) => res.data);
  },
  getResources(taskId: string): Promise<any[]> {
    return api.get(`/tasks/${taskId}/resources`).then((res) => res.data);
  },

  getManifest(taskId: string): Promise<any> {
    return api.get(`/tasks/${taskId}/manifest`).then((res) => res.data);
  },

  getGene(taskId: string, geneId: string): Promise<GeneDetail> {
    return api.get(`/tasks/${taskId}/genes/${encodeURIComponent(geneId)}`).then((res) => res.data);
  },
  getGeneLocus(taskId: string, geneId: string, source = 'GENCODE', variantId?: string, signal?: AbortSignal): Promise<GeneLocus> {
    return api.get(`/tasks/${taskId}/genes/${encodeURIComponent(geneId)}/locus`, { params: { source, variantId }, signal }).then((res) => res.data);
  },
  getGenomeLocus(taskId: string, variantKey: string, params: { resource?: string; page: number; pageSize: number }, signal?: AbortSignal): Promise<GenomeLocus> {
    return api.get(`/tasks/${taskId}/variants/by-key/${encodeURIComponent(variantKey)}/genome-locus`, { params: { ...params, pageSize: Math.min(100, params.pageSize) }, signal }).then((res) => res.data);
  },

  getKnownSvs(taskId: string, params: Record<string, unknown> = {}, signal?: AbortSignal): Promise<EntityPage<KnownSvDetail>> {
    return api.get(`/tasks/${taskId}/known-svs`, { params: { ...params, pageSize: Math.min(100, Number(params.pageSize) || 25) }, signal }).then((res) => res.data);
  },

  getKnownSv(taskId: string, id: string): Promise<KnownSvDetail> {
    return api.get(`/tasks/${taskId}/known-svs/${encodeURIComponent(id)}`).then((res) => res.data);
  },
  getGwas(taskId: string): Promise<any> { return api.get(`/tasks/${taskId}/gwas`).then((res) => res.data); },
  getFiltering(taskId: string): Promise<any> { return api.get(`/tasks/${taskId}/filtering`).then((res) => res.data); },

  getFilteredInputRecords(taskId: string, reason: 'length' | 'invalid_interval', page: number, pageSize: number, signal?: AbortSignal): Promise<import('../types').EntityPage<import('../types').FilteredVcfRecord>> {
    return api.get(`/tasks/${taskId}/filtered-input-records`, { params: { reason, page, pageSize }, signal }).then((res) => res.data);
  },

  getTaskStats(): Promise<TaskStats> {
    return api.get('/tasks/stats').then((res) => res.data);
  },

  downloadResult(taskId: string): Promise<void> {
    return openTaskFile(taskId, `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/download`);
  },
  downloadAssociationTsv(taskId: string): Promise<void> {
    return openTaskFile(taskId, `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/exports/stream?kind=associations&format=tsv`);
  },
  downloadHtmlReport(taskId: string): Promise<void> {
    return openTaskFile(taskId, `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/export/html/download`);
  },
  async downloadStreamExport(taskId: string, columns: string[], filters: Record<string, unknown>, annotationColumns: import('../types').AnnotationExportColumn[] = [], separator = ',', kind: 'variants' | 'references' = 'variants', onError?: (error: Error) => void): Promise<void> {
    const cleanFilters = Object.fromEntries(Object.entries(filters).filter(([, value]) => value != null && value !== false && value !== ''));
    const exportColumns = Array.from(new Set(columns.flatMap((column) => column === 'position' ? ['chrom', 'start', 'end'] : column === 'gene' ? ['genes'] : [column])));
    // Native POST download: no complete gzip file in browser memory or server artifact directory.
    const form = document.createElement('form');
    form.method = 'POST'; form.action = `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/exports/stream`;
    form.style.display = 'none';
    const frame = document.createElement('iframe'); frame.name = `svlink-download-${crypto.randomUUID()}`; frame.hidden = true;
    form.target = frame.name;
    frame.onload = () => {
      const text = frame.contentDocument?.body?.textContent?.trim();
      if (!text) return;
      let error = 'The download could not start. Please retry.';
      try { const response = JSON.parse(text); error = response.message || response.error || error; } catch { /* Do not expose a proxy error page as application markup. */ }
      onError?.(new Error(error)); form.remove(); frame.remove();
    };
    const input = document.createElement('input'); input.type = 'hidden'; input.name = 'request';
    input.value = JSON.stringify({ kind, format: 'tsv', columns: exportColumns, filters: cleanFilters, annotationColumns, separator });
    form.appendChild(input); document.body.appendChild(frame); document.body.appendChild(form);
    try { form.submit(); }
    catch (error) { form.remove(); frame.remove(); throw error; }
    // Safari may cancel a form download if its form is removed before navigation commits.
    window.setTimeout(() => form.remove(), 60_000);
    void getSystemConfig().then(config => window.setTimeout(() => frame.remove(), (config.streamExportTimeoutSec + 60) * 1000));
  },
  async downloadResourceRecords(taskId: string, variantKey: string, resource: string, onError?: (error: Error) => void): Promise<void> {
    return taskService.downloadStreamExport(taskId, [], { variantKey, resource }, [], ',', 'references', onError);
  },
  getExportFields(taskId: string): Promise<import('../types').AnnotationExportFields[]> {
    return api.get(`/tasks/${taskId}/exports/fields`).then((res) => res.data);
  },
  createExport(taskId: string, format: ExportArtifact['format'], filters: Record<string, unknown>, columns: string[], annotationColumns: import('../types').AnnotationExportColumn[] = [], separator = ','): Promise<ExportArtifact> {
    const exportColumns = Array.from(new Set(columns.flatMap((column) => column === 'position' ? ['chrom', 'start', 'end'] : column === 'gene' ? ['genes'] : [column])));
    return api.post(`/tasks/${taskId}/exports`, { format, filters, columns: exportColumns, annotationColumns, separator }).then((res) => res.data);
  },
  getExport(taskId: string, exportId: string, signal?: AbortSignal): Promise<ExportArtifact> {
    return api.get(`/tasks/${taskId}/exports/${encodeURIComponent(exportId)}`, { signal }).then((res) => res.data);
  },

  submitExample(taskType: 'standardize' | 'merge' | 'annotate' | 'gwas'): Promise<TaskResponse> {
    if (taskType === 'gwas' && !ENABLE_GWAS) return Promise.reject(new Error('GWAS is unavailable in this deployment.'));
    return api.post(`/tasks/${taskType}/example`).then(submitted);
  },

  async uploadFile(file: File, onProgress?: (p: number) => void): Promise<UploadedFile> {
    await validateUpload(file, await getSystemConfig());
    const formData = new FormData();
    formData.append('file', file);
    return api
      .post('/files/upload', formData, {
        // Large uploads need an idle timeout at the proxy, not a 30 s total deadline.
        timeout: 0,
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (event) => {
          if (event.total && onProgress) {
            const progress = Math.round((event.loaded / event.total) * 100);
            onProgress(progress);
          }
        },
      })
      .then((res) => { const file: UploadedFile = res.data; const token = file.uploadToken || file.accessToken; if (token) uploadTokens.set(file.fileId, token); return file; }).catch(submissionFailure);
  },
};
