export const SV_TYPES = ['DEL', 'DUP', 'INV', 'BND'];

export const ANNOTATION_RESOURCES = ['gene_annotation', 'regulatory_elements', 'conserved_regions'];

export const TaskTypeLabels: Record<string, string> = {
  STANDARDIZE: 'Standardize',
  MERGE: 'Merge',
  ANNOTATE: 'Annotate',
  GWAS: 'Population GWAS',
};

export const TaskStatusLabels: Record<string, string> = {
  QUEUED: 'Queued',
  RUNNING: 'Running',
  COMPLETED: 'Completed',
  COMPLETED_WITH_ERRORS: 'Completed with resource errors',
  FAILED: 'Failed',
};

export const PUBLIC_BASE_PATH = '/svlink/';
export const ROUTER_BASENAME = PUBLIC_BASE_PATH.replace(/\/$/, '');
export const API_CONTEXT_PATH = PUBLIC_BASE_PATH.replace(/\/$/, '');
export const API_BASE_URL = `${API_CONTEXT_PATH}/api/v1`;
