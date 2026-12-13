import api from './api';

export interface SveviPublicConfig {
  productName: string;
  maxUploadBytes: number;
  maxDecompressedBytes: number;
  maxInputRecords: number;
  maxSvLengthBp: number;
  maxPageSize: number;
  retentionDays: number;
  exportRetentionHours: number;
  streamExportMaxRows: number;
  streamExportMaxUncompressedBytes: number;
  streamExportTimeoutSec: number;
}

export const DEFAULT_SVEVI_CONFIG: SveviPublicConfig = {
  productName: 'SVEvi', maxUploadBytes: 500_000_000, maxDecompressedBytes: 2_147_483_648,
  maxInputRecords: 50_000, maxSvLengthBp: 1_000_000, maxPageSize: 100, retentionDays: 15,
  exportRetentionHours: 2, streamExportMaxRows: 1_000_000,
  streamExportMaxUncompressedBytes: 2_147_483_648, streamExportTimeoutSec: 900,
};

let pending: Promise<SveviPublicConfig> | undefined;
export function getSystemConfig(): Promise<SveviPublicConfig> {
  pending ||= api.get('/system/config').then((res) => ({ ...DEFAULT_SVEVI_CONFIG, ...res.data }));
  return pending.catch(() => {
    pending = undefined;
    return DEFAULT_SVEVI_CONFIG;
  });
}
