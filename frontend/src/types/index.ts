export type TaskType = 'STANDARDIZE' | 'MERGE' | 'ANNOTATE' | 'GWAS';

export type TaskStatus = 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'COMPLETED_WITH_ERRORS' | 'FAILED' | 'STORAGE_QUOTA_EXCEEDED' | 'EXPIRED';

export interface AnnotationResource {
  id: string;
  label: string;
  path?: string | null;
  release?: string | null;
  displayRelease?: string | null;
  assembly: string;
  category: string;
  kind?: string;
  available: boolean;
  defaultSelected?: boolean;
  sourceUrl?: string | null;
  downloadUrl?: string | null;
  downloadSha256?: string | null;
  license?: string | { name?: string; url?: string; redistribution?: string; notice?: string } | null;
  sha256?: string | null;
  sourceIdentityVerified?: boolean;
  provenance?: string | null;
  unavailableReason?: string | null;
}

export interface KnownSvFilters {
  require_type_match: boolean;
  min_overlap_bp: number;
  min_input_fraction: number;
  min_reference_fraction: number;
  min_reciprocal_overlap: number;
}

export interface ResourceRun {
  resourceId?: string;
  id?: string;
  resource?: string;
  label?: string;
  status: string;
  selected?: boolean;
  hitCount?: number | null;
  retainedHitCount?: number | null;
  rawHitCount?: number | null;
  matchedVariantCount?: number | null;
  release?: string | null;
  assembly?: string | null;
  error?: string | null;
  message?: string | null;
  unavailableReason?: string | null;
}

export interface TaskRequest {
  inputFileIds: string[];
  uploadTokens?: Record<string, string>;
  parameters?: Record<string, unknown>;
}

export interface UploadedFile {
  fileId: string;
  fileName: string;
  fileSize?: number;
  recordCount?: number;
  uploadToken?: string;
  accessToken?: string;
}

export interface TaskResponse {
  taskId: string;
  status: string;
  taskType: string;
  progressPercent: number;
  message: string;
  createdAt?: string;
  completedAt?: string;
  resultUrl?: string;
  expiresAt?: string;
  retainedUntil?: string;
  storageBytes?: number;
}

export interface Task {
  id: string;
  taskType: TaskType;
  status: TaskStatus;
  progressPercent: number;
  errorMessage?: string;
  warningMessage?: string;
  createdAt: string;
  startedAt?: string;
  completedAt?: string;
  updatedAt?: string;
  resultUrl?: string;
  expiresAt?: string;
  retainedUntil?: string;
  storageBytes?: number;
}

export interface EntityPage<T> { page: number; pageSize: number; total: number; hasNext?: boolean; items: T[]; }
export interface FilteredVcfRecord { chrom: string; pos: string; id: string; ref: string; alt?: string; }
export interface ExportArtifact {
  exportId: string;
  status: 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'FAILED';
  format: 'tsv.gz' | 'tsv' | 'jsonl' | 'html';
  sizeBytes: number | null;
  sha256: string | null;
  downloadUrl: string | null;
  error?: string;
  message?: string;
}

export interface AnnotationExportColumn { resourceId: string; attribute: string; }
export interface AnnotationExportFields { resourceId: string; label: string; attributes: string[]; complete: boolean; }

export interface SVResult {
  id: string;
  chrom: string;
  start: number;
  end: number;
  type: string;
  length: number;
  frequency: number;
}

export interface MergedSVSourceData {
  id: string;
  mergeTaskId: string;
  mergedSvId: string;
  sampleId: string;
  sourceSvId: string;
  chrom: string;
  startPos: number;
  endPos: number;
  svType: string;
  overlapPercentage: number;
}

export interface TranscriptAnnotation {
  svId: string;
  transcriptId: string;
  geneName: string;
  startPos: number;
  endPos: number;
  nagfScore: number;
  impact: string;
  affectedRegions: string[];
}

export interface TaskStats {
  total: number;
  queued: number;
  running: number;
  completed: number;
  failed: number;
}

export interface SvSummary {
  totalVariants: number;
  totalLength: number;
  meanLength: number;
  passCount: number;
  filteredCount: number;
  svTypeCounts: Record<string, number>;
  chromosomeCounts: Record<string, number>;
  lengthBins: Record<string, number>;
  geneRegionCounts: Record<string, number>;
  filterCounts: Record<string, number>;
  qualityCounts: Record<string, number>;
  alleleFrequencyBins: Record<string, number>;
  carrierBins: Record<string, number>;
}

export type GeneEvidence = 'protein_coding' | 'open_targets_disease';

export interface ResultOverview {
  taskId: string;
  datasetType: string;
  genomeBuild: string;
  variantCount: number;
  sampleCount: number;
  samples: string[];
  totalLength: number;
  meanLength: number;
  passCount: number;
  filteredCount: number;
  geneCount: number;
  geneEvidenceAvailable?: GeneEvidence[];
  openTargetsEvidence?: { release: string; policy: string; license: string };
  knownSvCount: number;
  annotationHitCount: number;
  deNovoCandidateCount: number;
  deNovoAssessed?: boolean;
  deNovoStatus?: string;
  svTypeCounts: Record<string, number>;
  chromosomeCounts: Record<string, number>;
  lengthBins: Record<string, number>;
  alleleFrequencyBins: Record<string, number>;
  carrierBins: Record<string, number>;
  filterCounts: Record<string, number>;
  qualityCounts: Record<string, number>;
  resourceCounts: Record<string, number>;
  annotationResources?: string[];
  notes: string[];
}

export interface ResultVariant {
  subEvents?: Array<EvidenceCoordinates & { subEvent: string }>;
  geneRefs?: { id: string; symbol: string; resource: string }[];
  resourceSummaries?: Record<string, { count: number; previewCount: number }>;
  id: string;
  variantKey?: string;
  row: number;
  chrom: string;
  start: number;
  end: number;
  type: string;
  length: number;
  filter: string;
  quality?: string | null;
  af?: string | number | null;
  afBin: string;
  carrierCount: number | null;
  frequency?: FrequencyEvidence;
  annotationCount?: number;
  annotationsComplete?: boolean;
  annotationPageSize?: number;
  genotypeSummary?: {
    fullyCalledCount: number;
    partialCallCount: number;
    missingCount: number;
    absentCount: number;
    sampleCount: number;
    calledAlleleCount: number;
    altAlleleCount: number;
    carrierCount: number | null;
    callRate: number | null;
    anyAltAlleleFrequency: number | null;
  };
  annotations: Array<Omit<AnnotationHit, 'variantId' | 'resource' | 'recordId'> & { resource?: string; recordId?: string }>;
}

export interface EvidenceCoordinates {
  chrom: string;
  start: number | null;
  end: number | null;
  type?: string;
  convention?: string;
  coordinateSystem?: string;
  provenance?: string;
}

export interface FrequencyEvidence {
  value: number | null;
  status: string;
  provenance?: string;
  raw?: unknown;
}

export interface AnnotationHit {
  associationKind?: 'identifier_join' | 'reference_background';
  identifierPolicy?: string;
  variantId: string;
  variantKey?: string;
  resource: string;
  resourceId?: string;
  resourceLabel?: string;
  recordKey?: string;
  subEvent?: string;
  matchedSubEvents?: Array<{
    subEvent: string;
    inputCoordinates?: EvidenceCoordinates;
    overlap?: NonNullable<AnnotationHit['overlap']>;
  }>;
  retained?: boolean;
  filterReasons?: string[];
  typeMatch?: boolean | null;
  recordId: string;
  recordIdType?: string;
  rawAttributes?: string;
  chrom: string | null;
  start: number | null;
  end: number | null;
  type: string | null;
  fields?: Array<{ field: string; value: unknown }> | Record<string, unknown>;
  geneId?: string;
  geneSymbol?: string;
  inputCoordinates?: EvidenceCoordinates;
  referenceCoordinates?: EvidenceCoordinates | null;
  referenceType?: string | null;
  parsedAttributes?: Record<string, unknown>;
  frequency?: FrequencyEvidence | string | number | null;
  resourceVersion?: string | null;
  release?: string | null;
  assembly?: string | null;
  overlap?: { status?: string; bp?: number | null; inputFraction?: number | null; referenceFraction?: number | null; reciprocal?: number | null };
}

export interface ResultPage {
  page: number;
  pageSize: number;
  total: number;
  items: ResultVariant[];
}

export interface GeneDetail {
  id: string;
  symbol: string;
  openTargetsGeneId?: string;
  openTargetsGeneIdStatus?: 'ambiguous';
  variantCount: number;
  variants: string[];
  evidence: Array<{ variantId: string; resource: string; value: string }>;
  resources?: string[];
  features?: Array<{ variantId: string; resource: string; chrom: string; start: number; end: number; label: string }>;
}

export interface LocusSegment {
  kind: 'UTR5' | 'EXON' | 'UTR3';
  start: number;
  end: number;
  length: number;
  exonNumber?: string;
}

export interface LocusTranscript {
  transcriptId: string;
  transcriptName: string;
  geneId: string;
  chrom: string;
  start: number;
  end: number;
  strand: string;
  segments: LocusSegment[];
}

export interface GenomeInterval {
  recordKey: string;
  recordId: string;
  resourceId: string;
  chrom: string;
  start: number;
  end: number;
  type?: string;
  sourceEccRow?: number;
}

export interface GenomeLocus {
  selectedSv: { id: string; chrom: string; start: number; end: number; type: string };
  region: { chrom: string; start: number; end: number };
  tracks: Array<{ resourceId: string; label: string; category?: string; intervals: GenomeInterval[] }>;
  scope: 'task_retained_matches';
  coordinateSystem: '1-based-inclusive';
  total: number;
  page: number;
  pageSize: number;
  hasNext: boolean;
  truncated: boolean;
}

export interface GeneLocus {
  geneId: string;
  symbol: string;
  source: string;
  assembly: string;
  chrom: string;
  start: number;
  end: number;
  strand: string;
  region: { chrom: string; start: number; end: number };
  transcripts: LocusTranscript[];
  fallback?: boolean;
  unavailableReason?: string;
  sourceVersion?: string;
  selectedSv?: ResultVariant;
  selectedSvOutsideContig?: boolean;
}

export interface KnownSvDetail {
  id: string;
  recordId?: string;
  resource?: string;
  resourceId?: string;
  release?: string;
  assembly?: string;
  variantCount?: number;
  variantsTruncated?: boolean;
  chrom: string;
  start: number;
  end: number;
  type: string;
  variantIds: string[];
  attributes: Record<string, string>;
  clinicalSignificance: string;
  reviewStatus: string;
  externalLinks: string[];
}
