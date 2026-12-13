import api from './api';

export interface DbnsfpSummary {
  variantKey: string; subEvent?: string; status?: string; chrom: string; start: number; end: number; type: string; regionKind: string;
  sourceRecords: number; uniqueSites: number; scoredRecords: number; missingRecords: number;
  finiteElements: number; nanElements: number; infiniteElements: number;
  elementMin: number | null; elementMean: number | null; elementMax: number | null;
  field: string; numericSource: string;
}
export interface DbnsfpBatch { status: string; generation?: string; items: DbnsfpSummary[]; }
export interface DbnsfpField { id: string; label: string; type: string; exportable: boolean; statistical: boolean; reason?: string; }
export interface DbnsfpCatalog { available: boolean; status: string; generation?: string; fields: DbnsfpField[]; numericSource: string; }
export interface DbnsfpRecord { ordinal: number; chrom: string; pos: number; ref: string; alt: string; values: Record<string, unknown>; }
export interface DbnsfpRecords { status: string; generation: string; items: DbnsfpRecord[]; nextCursor?: string; hasMore: boolean; sourceRecords: number; uniqueSites: number; }
export interface DbnsfpExport {
  exportId: string; status: string; mode?: string; variantKeys?: string[]; subEvent?: string; fields?: string[];
  downloadUrl?: string; expiresAt?: string; sizeBytes?: number; error?: string; message?: string; generation?: string;
}
export interface DbnsfpHistogram {
  field: string; generation?: string; numericSource: string; bins: Array<number | { lower: number | null; upper: number | null; count: number }>; edges?: number[];
  sourceRecords: number; scoredRecords: number; finiteElements: number;
  missingRecords?: number; nanElements?: number; infiniteElements?: number;
}
const path = (taskId: string) => `/tasks/${encodeURIComponent(taskId)}`;
export const dbnsfpService = {
  fields: (taskId: string, signal?: AbortSignal): Promise<DbnsfpCatalog> => api.get(`${path(taskId)}/dbnsfp/fields`, { signal }).then((r) => r.data),
  summary: (taskId: string, variantKeys: string[], signal?: AbortSignal): Promise<DbnsfpBatch> => api.post(`${path(taskId)}/dbnsfp/summary`, { variantKeys }, { signal }).then((r) => r.data),
  records: (taskId: string, variantKey: string, fields: string[], cursor?: string, signal?: AbortSignal, subEvent?: string): Promise<DbnsfpRecords> => api.get(`${path(taskId)}/variants/${encodeURIComponent(variantKey)}/dbnsfp/records`, { params: { pageSize: 50, fields: fields.join(','), cursor, subEvent }, signal }).then((r) => r.data),
  exports: (taskId: string, signal?: AbortSignal): Promise<DbnsfpExport[]> => api.get(`${path(taskId)}/exports`, { signal }).then((r) => Array.isArray(r.data) ? r.data : r.data.items || []),
  createExport: (taskId: string, variantKey: string, mode: string, fields: string[], subEvent?: string): Promise<DbnsfpExport> => api.post(`${path(taskId)}/exports`, { format: 'tsv.gz', mode, variantKeys: [variantKey], fields, subEvent }).then((r) => r.data),
  histogram: (taskId: string, exportId: string, signal?: AbortSignal): Promise<DbnsfpHistogram> => api.get(`${path(taskId)}/exports/${encodeURIComponent(exportId)}/data`, { signal }).then((r) => r.data),
};
export function dbnsfpStatus(status: string) {
  return ({ READY: 'Ready', NOT_SELECTED: 'Not selected', UNSUPPORTED: 'Unsupported interval', QUEUED: 'Queued', RUNNING: 'Running', FAILED: 'Failed', RESOURCE_UNAVAILABLE: 'Resource unavailable', EXPIRED: 'Expired', CANCELLED: 'Cancelled', NO_HITS: 'No reference records' } as Record<string, string>)[status] || status.replace(/_/g, ' ').toLowerCase();
}
export function finiteDisplay(value: number | null | undefined) { return value != null && Number.isFinite(value) ? value.toLocaleString(undefined, { maximumSignificantDigits: 6 }) : 'Not available'; }

export function histogramBins(value: DbnsfpHistogram): Array<{ lower: number | null; upper: number | null; count: number }> {
  if (!Array.isArray(value.bins)) return [];
  const bins = value.bins.map((bin, index) => typeof bin === 'number' ? { lower: value.edges?.[index]!, upper: value.edges?.[index + 1]!, count: bin } : bin);
  return bins.every((bin, index) => bin && (Number.isFinite(bin.lower) || (index === 0 && bin.lower === null)) && (Number.isFinite(bin.upper) || (index === bins.length - 1 && bin.upper === null)) && !(bin.lower === null && bin.upper === null) && (bin.lower === null || bin.upper === null || bin.upper >= bin.lower) && Number.isSafeInteger(bin.count) && bin.count >= 0) ? bins : [];
}

export function recordPageProgress(sourceRecords: number, recordsBefore: number, recordsOnPage: number) {
  const viewedRecords = recordsBefore + recordsOnPage;
  return { viewedRecords, remainingRecords: Math.max(0, sourceRecords - viewedRecords) };
}
