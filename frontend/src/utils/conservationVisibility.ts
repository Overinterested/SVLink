type ResourceEvidence = {
  id?: string; resourceId?: string; resource?: string;
  category?: string; evidenceFamily?: string; kind?: string;
  selected?: boolean; status?: string;
};
type ConservationManifest = {
  conservationSummary?: Record<string, unknown>;
  specializedResources?: ResourceEvidence[];
  resourceRuns?: ResourceEvidence[];
};

function identity(resource: ResourceEvidence) {
  return String(resource.resourceId || resource.id || resource.resource || '').toLowerCase();
}
function isConservation(resource: ResourceEvidence) {
  return resource.evidenceFamily?.toLowerCase() === 'conservation'
    || resource.category?.toLowerCase() === 'conservation'
    || resource.kind === 'CONSERVATION_SCORE'
    || /^(phylop|phastcons)(100way)?$/.test(identity(resource));
}
function selected(resource: ResourceEvidence) {
  return resource.selected !== false && resource.status?.toUpperCase() !== 'NOT_SELECTED';
}

export function showConservation(
  manifest: ConservationManifest | null,
  resources: ResourceEvidence[],
  runs: ResourceEvidence[],
) {
  const execution = [...(manifest?.resourceRuns || []), ...(manifest?.specializedResources || []), ...runs];
  const isTrack = (entry: ResourceEvidence) => isConservation(entry)
    || resources.some(resource => identity(resource) === identity(entry) && isConservation(resource));
  if (execution.some(entry => isTrack(entry) && selected(entry))) return true;
  // Old reports may have a summary but no execution metadata; zero coverage is still a result.
  return Object.keys(manifest?.conservationSummary || {}).some(id =>
    !execution.some(entry => identity(entry) === id.toLowerCase() && !selected(entry)));
}
