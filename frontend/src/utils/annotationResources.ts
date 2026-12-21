import type { AnnotationResource } from '../types';

export const INPUT_ASSEMBLIES = ['GRCh37', 'GRCh38'] as const;

const categories = [
  { key: 'gene', label: 'Gene & Transcript', description: 'Gene models, transcripts and their exon, CDS and UTR features.' },
  { key: 'interval', label: 'Interval Features', description: 'Genomic regions such as cytobands, repeats, segmental duplications and assembly gaps.' },
  { key: 'regulatory', label: 'Regulatory Features', description: 'Enhancers, promoters and other regulatory regions.' },
  { key: 'dosage', label: 'Dosage Sensitivity', description: 'Gene and region dosage sensitivity annotations.' },
  { key: 'known_sv', label: 'Known SVs', description: 'Previously reported structural variants and population or clinical annotations.' },
  { key: 'gwas', label: 'Single-site Associations', description: 'Published GWAS variant–trait associations within an SV region; overlap is not evidence that the SV causes the reported trait.' },
  { key: 'site_context', label: 'Single-site Background', description: 'Reference SNV annotations and score summaries within an SV region, not sample SNV calls or SV pathogenicity scores.' },
  { key: 'conservation', label: 'Conservation Scores', description: 'Reference score summaries over covered bases; missing coverage is not a zero score.' },
  { key: 'lookup', label: 'Gene & Transcript Context', description: 'Identifier-based associations from selected gene annotations, not interval overlaps. Select a gene/transcript resource too.' },
  { key: 'other', label: 'Other Resources', description: 'Additional annotation resources registered in this deployment.' },
];

/** Only presentation changes: the original release remains pinned in task provenance. */
export function resourceVersionLabel(resource: AnnotationResource) {
  if (resource.displayRelease?.trim()) return resource.displayRelease.trim();
  const release = resource.release?.trim();
  if (!release) return 'Version not recorded';
  const lifted = release.match(/-lifted-to-(GRCh37|GRCh38)$/);
  const provider = release.replace(/-lifted-to-(GRCh37|GRCh38)$/, '').replace(/-coordinate-v\d+$/, '')
    .replace(/^freeze_/, 'freeze ').replace(/^(ENCSR\w+)-(ENCFF\w+)$/, '$1 / $2');
  return provider + (lifted ? ` (LiftOver to ${lifted[1]})` : '');
}

export function resourceNotice(value: string) {
  return value.replace(/\bECC\b/g, 'SVLink Format');
}

export function resourceDistribution(resource: AnnotationResource) {
  return typeof resource.license === 'object' && resource.license !== null
    && resource.license.redistribution === 'allowed' && resource.sourceIdentityVerified === true;
}

export function resourceSourceLabel(resource: AnnotationResource) {
  const policy = typeof resource.license === 'object' ? resource.license?.redistribution : undefined;
  if (resource.id === 'dbnsfp') return 'Academic branch';
  if (policy === 'restricted' || policy === 'local-only' || resource.sourceIdentityVerified === false) return 'Provider source';
  return 'Public source';
}

export function groupAnnotationResources(resources: AnnotationResource[]) {
  const known = new Set(categories.map(category => category.key));
  return categories.map(category => ({
    ...category,
    resources: resources.filter(resource => (known.has(resource.category) ? resource.category : 'other') === category.key),
  })).filter(category => category.resources.length > 0);
}

export function reconcileResourceSelection(catalog: AnnotationResource[], selected: string[], initial: boolean, assembly: string) {
  const available = catalog.filter(resource => resource.available && resourceMatchesAssembly(resource, assembly));
  return initial ? available.filter(resource => resource.defaultSelected).map(resource => resource.id)
    : selected.filter(id => available.some(resource => resource.id === id));
}

export function resourceMatchesAssembly(resource: AnnotationResource, assembly: string) {
  return resource.assembly === assembly || (resource.kind === 'lookup' && resource.assembly === 'Independent');
}
