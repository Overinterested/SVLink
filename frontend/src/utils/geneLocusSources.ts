import type { GeneDetail } from '../types';

interface GeneResource { id?: string; name?: string; label?: string; category?: string }
interface LocusContext {
  sharedGeneLoci?: Record<string, { source?: string }>;
  sharedLoci?: Record<string, string>;
  locusSources?: Record<string, number>;
}

const normalized = (name: string) => name.toLowerCase().replace(/[^a-z0-9_.-]+/g, '_');

export function geneLocusSources(gene: GeneDetail, resources: GeneResource[], manifest: LocusContext | null) {
  const associated = new Set([...(gene.resources || []), ...(gene.features || []).map(item => item.resource),
    ...gene.evidence.map(item => item.resource)].filter(Boolean).map(name => name.toLowerCase()));
  const shared = Object.entries(manifest?.sharedGeneLoci || {}).map(([key, reference]) => ({ key, source: reference.source || key }));
  const sources = [...shared, ...Object.keys(manifest?.sharedLoci || {}).map(key => ({ key, source: key })),
    ...Object.keys(manifest?.locusSources || {}).map(source => ({ key: normalized(source), source }))];
  const options = new Map<string, { label: string; value: string }>();
  const matches = (names: string[]) => !associated.size || names.some(name => associated.has(name.toLowerCase()));
  for (const resource of resources) {
    if (resource.category !== 'gene') continue;
    const aliases = [resource.id, resource.name, resource.label].filter((name): name is string => !!name);
    if (!matches(aliases)) continue;
    const linked = sources.find(source => aliases.some(name => normalized(name) === normalized(source.key) || normalized(name) === normalized(source.source)));
    const label = resource.label || resource.name || resource.id!;
    const value = linked?.key || (/^(gene|gencode|refseq)$/i.test(resource.id || '')
      ? /refseq/i.test(resource.id || '') ? 'refseq' : 'gencode' : resource.id || normalized(label));
    options.set(value, { label, value });
  }
  for (const source of sources) {
    if (!options.has(source.key) && matches([source.key, source.source])
        && ![...options.values()].some(option => normalized(option.label) === normalized(source.source))) {
      options.set(source.key, { label: source.source, value: source.key });
    }
  }
  return [...options.values()];
}
