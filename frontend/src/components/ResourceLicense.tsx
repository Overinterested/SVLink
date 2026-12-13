import type { AnnotationResource } from '../types';
import reviewedResourceTerms from './reviewedResourceTerms.json';

const standardTerms: Record<string, string> = {
  'CC-BY-4.0': 'https://creativecommons.org/licenses/by/4.0/',
  'CC0-1.0': 'https://creativecommons.org/publicdomain/zero/1.0/',
};

export function publicUrl(value?: string | null) {
  if (!value) return undefined;
  try {
    const url = new URL(value, window.location.origin);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : undefined;
  } catch { return undefined; }
}

export default function ResourceLicense({ resource }: { resource: AnnotationResource }) {
  const license = resource.license;
  const name = (typeof license === 'string' ? license : license?.name)?.trim();
  const reviewed = resource.sourceIdentityVerified === false ? undefined : reviewedResourceTerms.find(entry =>
    entry.identities.some(([id, assembly, release]) =>
      id === resource.id && assembly === resource.assembly && release === resource.release));
  const label = reviewed?.label ?? name;
  const terms = publicUrl(reviewed?.url ?? (typeof license === 'object' ? license?.url : undefined))
    ?? (name && Object.prototype.hasOwnProperty.call(standardTerms, name) ? standardTerms[name] : undefined);
  return <span>{terms ? <a href={terms} target="_blank" rel="noopener noreferrer">{label || 'License terms'}</a> : label || 'License not recorded'}</span>;
}
