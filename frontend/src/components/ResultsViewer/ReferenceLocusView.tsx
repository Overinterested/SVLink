import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Space, Typography } from 'antd';
import { DownloadOutlined, ZoomInOutlined, ZoomOutOutlined, ExpandOutlined } from '@ant-design/icons';
import type { AnnotationHit, ResultVariant } from '../../types';
import { locusTicks, referenceOverlap } from '../../utils/genomeLocus';

export default function ReferenceLocusView({ value, variant }: { value: AnnotationHit; variant?: ResultVariant }) {
  const input = value.inputCoordinates || variant, ref = value.referenceCoordinates;
  const metrics = referenceOverlap(input ? { ...input, type: input.type || variant?.type } : null, ref ? { ...ref, type: value.referenceType } : null);
  const [region, setRegion] = useState<{ start: number; end: number } | null>(null);
  const [width, setWidth] = useState(1000);
  const host = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  useEffect(() => {
    if (!host.current) return;
    const update = () => setWidth(Math.max(300, Math.min(1000, (host.current?.clientWidth || 1000) - 2)));
    const observer = new ResizeObserver(update); observer.observe(host.current); update();
    return () => observer.disconnect();
  }, [value.recordKey, ref?.start, ref?.end]);
  if (!metrics || !input || !ref) return <Alert type="info" message="Coordinates unavailable for this reference record." />;
  const lo = Math.min(input.start!, ref.start!), hi = Math.max(metrics.inputEnd, metrics.referenceEnd), padding = Math.max(1, Math.round((hi - lo + 1) * .04));
  const start = region?.start ?? Math.max(1, lo - padding), end = region?.end ?? hi + padding;
  const left = width < 600 ? 95 : 160, right = width - 25, x = (p: number) => left + (p - start) / Math.max(1, end - start + 1) * (right - left);
  const ticks = width < 600 ? [...new Set([start, Math.round((start + end) / 2), end])] : locusTicks(start, end);
  const zoom = (f: number) => { const center = (start + end) / 2, half = Math.max(5, (end - start + 1) * f / 2); setRegion({ start: Math.max(1, Math.floor(center - half)), end: Math.ceil(center + half) }); };
  const save = () => { if (!svg.current) return; const url = URL.createObjectURL(new Blob([svg.current.outerHTML], { type: 'image/svg+xml' })); const link = document.createElement('a'); link.href = url; link.download = 'SVLink-reference-locus.svg'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); };
  return <section aria-label="Selected reference record locus">
    <Typography.Title level={4}>Genome locus</Typography.Title>
    <div style={{ overflowWrap: 'anywhere' }}><b>Input SV:</b> {variant?.id || value.variantId} · {input.chrom}:{input.start?.toLocaleString()}–{input.end?.toLocaleString()} · {variant?.type}</div>
    <div style={{ overflowWrap: 'anywhere' }}><b>Reference record:</b> {value.recordId} · {ref.chrom}:{ref.start?.toLocaleString()}–{ref.end?.toLocaleString()} · {value.referenceType || 'Interval'}</div>
    <Typography.Paragraph><b>{metrics.anchor ? 'POS anchor overlap' : 'Overlap length'}: {metrics.bp.toLocaleString()} bp</b>{!metrics.anchor && <> · input {(metrics.inputFraction! * 100).toFixed(2)}% · reference {(metrics.referenceFraction! * 100).toFixed(2)}%</>}</Typography.Paragraph>
    {metrics.anchor && <Typography.Paragraph type="secondary">Point events use the matched breakpoint anchor.</Typography.Paragraph>}
    <Space wrap style={{ marginBottom: 10 }}><Button icon={<ExpandOutlined />} onClick={() => setRegion(null)}>Fit both intervals</Button><Button aria-label="Zoom in on reference overlap" title="Zoom in" icon={<ZoomInOutlined />} onClick={() => zoom(.5)} /><Button aria-label="Zoom out on reference overlap" title="Zoom out" icon={<ZoomOutOutlined />} onClick={() => zoom(2)} /><Button icon={<DownloadOutlined />} onClick={save}>SVG</Button></Space>
    {!metrics.same ? <Alert type="info" message="Different contigs · 0 bp overlap" /> : <div ref={host} className="sdfa-locus-scroll"><svg ref={svg} xmlns="http://www.w3.org/2000/svg" className="sdfa-locus-svg" viewBox={`0 0 ${width} 240`} role="img" aria-label="Input SV and selected reference record overlap" style={{ minWidth: 0, width: '100%' }}>
      <line x1={left} x2={right} y1="40" y2="40" stroke="#879aa2" />
      {ticks.map((tick, i, all) => <text key={tick} x={x(tick)} y="26" fontSize="12" textAnchor={i === 0 ? 'start' : i === all.length - 1 ? 'end' : 'middle'}>{tick.toLocaleString()}</text>)}
      {metrics.bp > 0 && metrics.end >= start && metrics.start <= end && <rect x={x(Math.max(start, metrics.start))} y="64" width={Math.max(2, x(Math.min(end + 1, metrics.end + 1)) - x(Math.max(start, metrics.start)))} height="114" fill="#d8ac3c" opacity=".18" />}
      {[{ label: 'Input SV', start: input.start!, end: metrics.inputEnd, id: variant?.id || value.variantId, color: '#cf687c', y: 78 }, { label: 'Reference record', start: ref.start!, end: metrics.referenceEnd, id: value.recordId, color: '#378f80', y: 138 }].map((r) => <g key={r.label}><text x="12" y={r.y + 16} fontSize={width < 600 ? 11 : 13}>{width < 600 && r.label === 'Reference record' ? 'Reference' : r.label}</text>{r.end >= start && r.start <= end && <rect x={x(Math.max(start, r.start))} y={r.y} width={Math.max(3, x(Math.min(end + 1, r.end + 1)) - x(Math.max(start, r.start)))} height="25" fill={r.color}><title>{r.id} · {r.start}–{r.end}</title></rect>}</g>)}
      <text x={left} y="205" fontSize="14" fontWeight="600">{metrics.anchor ? 'POS anchor overlap' : 'Overlap'}: {metrics.bp.toLocaleString()} bp</text>
    </svg></div>}
  </section>;
}
