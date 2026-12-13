type VersionMetadata = { resourceVersion?: string | null; release?: string | null; version?: string | null };

/** A fetched record's pinned version takes precedence over its resource snapshot fallback. */
export function annotationResourceVersion(record: VersionMetadata, fallback?: VersionMetadata): string | null {
  for (const value of [record.resourceVersion, record.release, record.version, fallback?.release, fallback?.version]) {
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return null;
}
