import type { GenomeInterval, GenomeLocus } from '../types';

export function visibleLocusInterval(interval: GenomeInterval, region: GenomeLocus['region']) {
  if (!region || !sameContig(interval.chrom, region.chrom)) return null;
  if (!Number.isSafeInteger(interval.start) || !Number.isSafeInteger(interval.end) || interval.start > interval.end) return null;
  const start = Math.max(region.start, interval.start), end = Math.min(region.end, interval.end);
  return end < start ? null : { start, end, clipped: start !== interval.start || end !== interval.end };
}

export function locusTicks(start: number, end: number) {
  return [...new Set(Array.from({ length: 6 }, (_, index) => Math.round(start + (end - start) * index / 5)))];
}

export interface LocusCoordinates { chrom: string; start: number | null; end: number | null; type?: string | null }
export function canonicalContig(chrom: string) {
  const key = chrom.trim().toLowerCase().replace(/^chr/, '');
  return key === 'mt' ? 'm' : key;
}

export function sameContig(left: string, right: string) {
  return canonicalContig(left) === canonicalContig(right);
}

export function referenceOverlap(input?: LocusCoordinates | null, reference?: LocusCoordinates | null) {
  const valid = (c?: LocusCoordinates | null) => !!c && Number.isSafeInteger(c.start) && Number.isSafeInteger(c.end) && c.start! >= 1 && c.end! >= c.start!;
  if (!valid(input) || !valid(reference)) return null;
  const point = (type?: string | null) => /^(INS|BND|TRA)$/.test(type || '');
  const inputEnd = point(input!.type) ? input!.start! : input!.end!, referenceEnd = point(reference!.type) ? reference!.start! : reference!.end!;
  const same = sameContig(input!.chrom, reference!.chrom);
  const start = Math.max(input!.start!, reference!.start!), end = Math.min(inputEnd, referenceEnd);
  const bp = same ? Math.max(0, end - start + 1) : 0, anchor = point(input!.type) || point(reference!.type);
  return { bp, start, end, inputEnd, referenceEnd, same, anchor,
    inputFraction: anchor ? null : bp / (inputEnd - input!.start! + 1),
    referenceFraction: anchor ? null : bp / (referenceEnd - reference!.start! + 1) };
}
