import { useEffect, useState } from 'react';
import { Alert, Button, Empty, Pagination, Select, Space, Spin, Typography } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { taskService } from '../../services/taskService';
import type { GenomeInterval, GenomeLocus } from '../../types';
import { locusTicks, visibleLocusInterval } from '../../utils/genomeLocus';

const { Text } = Typography;
const COLORS = ['#287786', '#a35b74', '#578a50', '#8b70ac', '#ab751f'];

interface Props {
  taskId: string;
  variantKey: string;
  resources: Array<{ value: string; label: string }>;
  initialResource?: string;
  onOpenRecord?: (record: GenomeInterval) => void;
}

export default function GenomeLocusView({ taskId, variantKey, resources, initialResource, onOpenRecord }: Props) {
  const [resource, setResource] = useState(initialResource);
  const [resourceMenuOpen, setResourceMenuOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<GenomeLocus | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState<GenomeInterval | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(''); setResult(null); setSelected(null);
    taskService.getGenomeLocus(taskId, variantKey, { resource, page, pageSize: 100 }, controller.signal)
      .then((value) => { if (!controller.signal.aborted) setResult(value); })
      .catch((reason) => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Genome locus unavailable.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [taskId, variantKey, resource, page, refresh]);
  const region = result?.region;
  const tracks = result?.tracks || [];
  const total = result?.total || 0;
  const count = tracks.reduce((sum, track) => sum + track.intervals.length, 0);
  const hidden = region ? tracks.reduce((sum, track) => sum + track.intervals.filter((item) => !visibleLocusInterval(item, region)).length, 0) : 0;
  const width = 1000, labelWidth = 220, right = width - 22, span = region ? Math.max(1, region.end - region.start + 1) : 1;
  const x = (position: number) => labelWidth + (position - (region?.start || 0)) / span * (right - labelWidth);
  let row = 0;
  const height = 102 + count * 27 + tracks.length * 28;
  const sv = result?.selectedSv;
  const hasSvType = !!sv?.type && sv.type !== 'UNKNOWN';
  const svInterval = sv && region ? visibleLocusInterval({ ...sv, end: sv.type === 'INS' || sv.type === 'BND' ? sv.start : sv.end, recordId: sv.id, recordKey: '', resourceId: '' }, region) : null;
  const options = initialResource && !resources.some((item) => item.value === initialResource)
    ? [{ value: initialResource, label: initialResource }, ...resources] : resources;
  return <div className="svlink-genome-locus">
    <div className="svlink-locus-controls"><label>Annotation resource<Select aria-label="Genome locus resource" value={resource} open={resourceMenuOpen} onDropdownVisibleChange={setResourceMenuOpen} onChange={(value) => { setPage(1); setResource(value); setResourceMenuOpen(false); }} allowClear showSearch optionFilterProp="label" placeholder="All interval resources" options={options} /></label><Button loading={loading} disabled={loading} icon={<ReloadOutlined spin={loading} />} aria-label="Refresh genome locus" title="Refresh genome locus" onClick={() => setRefresh((value) => value + 1)} /></div>
    {loading && <div className="sdfa-locus-loading"><Spin /> Loading genome locus…</div>}
    {error && <Alert type="error" showIcon message={error} />}
    {!loading && result && <>
      <Text type="secondary">Retained matches for this input SV · {result.coordinateSystem} · {total.toLocaleString()} interval records</Text>
      {region && <div className="svlink-locus-window">{region.chrom}:{region.start.toLocaleString()}–{region.end.toLocaleString()}</div>}
      {!!result.truncated && <Alert type="info" showIcon message={`Showing ${count.toLocaleString()} of ${total.toLocaleString()} interval records`} />}
      {!!hidden && <Alert type="info" showIcon message={`${hidden} records on this page fall outside the displayed contig/window.`} />}
      {!count || !region ? <Empty description="No retained interval matches for this selection." /> : <div className="sdfa-locus-scroll"><div style={{ minWidth: 760 }}><svg className="sdfa-locus-svg" viewBox={`0 0 ${width} ${Math.max(150, height)}`} role="img" aria-label="Genome locus annotation tracks">
        <line x1={labelWidth} x2={right} y1={31} y2={31} stroke="#81939e" />
        {locusTicks(region.start, region.end).map((tick) => <g key={tick}><line x1={x(tick)} x2={x(tick)} y1={27} y2={35} stroke="#81939e" /><text x={x(tick)} y={18} textAnchor="middle" className="sdfa-locus-tick">{tick.toLocaleString()}</text></g>)}
        {sv && svInterval && <g><text x="10" y={61} className="sdfa-locus-transcript-label">{hasSvType ? `Input SV · ${sv.type}` : 'Selected input interval'}</text><rect x={x(svInterval.start)} y={45} width={Math.max(3, x(svInterval.end + 1) - x(svInterval.start))} height={22} fill="#d77b7a"><title>{sv.id} · {sv.chrom}:{sv.start}–{sv.end}</title></rect><line x1={x(svInterval.start)} x2={x(svInterval.start)} y1={67} y2={height - 15} stroke="#d77b7a" strokeDasharray="4 4" /><line x1={x(svInterval.end + 1)} x2={x(svInterval.end + 1)} y1={67} y2={height - 15} stroke="#d77b7a" strokeDasharray="4 4" /></g>}
        {tracks.map((track, index) => {
          const headingY = 101 + row * 27 + index * 28;
          return <g key={track.resourceId}>
            <text x="10" y={headingY - 6} className="sdfa-locus-transcript-label">{track.label.length > 28 ? track.label.slice(0, 27) + '…' : track.label}<title>{track.label}</title></text>
            {track.intervals.map((item) => {
              const y = 101 + row++ * 27 + (index + 1) * 28;
              const clipped = visibleLocusInterval(item, region);
              const tip = `${item.recordId} · ${item.chrom}:${item.start.toLocaleString()}–${item.end.toLocaleString()}${clipped?.clipped ? ' (clipped to view)' : ''}`;
              return <g key={item.recordKey}>
                <text x="10" y={y + 12} className="sdfa-locus-transcript-meta">{item.recordId.length > 32 ? item.recordId.slice(0, 31) + '…' : item.recordId}<title>{tip}</title></text>
                {clipped && <rect x={x(clipped.start)} y={y} width={Math.max(2, x(clipped.end + 1) - x(clipped.start))} height={16} fill={COLORS[index % COLORS.length]} role="button" tabIndex={0} aria-label={tip} onMouseEnter={() => setSelected(item)} onFocus={() => setSelected(item)} onClick={() => setSelected(item)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(item); } }}><title>{tip}</title></rect>}
              </g>;
            })}
          </g>;
        })}
      </svg></div></div>}
      {selected && <div className="sdfa-locus-detail" role="status"><Text strong>{selected.recordId}</Text><Text>{selected.chrom}:{selected.start.toLocaleString()}–{selected.end.toLocaleString()} · {selected.type || 'Interval'}</Text>{onOpenRecord && <Button type="link" onClick={() => onOpenRecord(selected)}>Open reference record</Button>}</div>}
      {total > 100 && <Pagination aria-label="Genome locus pages" current={page} pageSize={100} total={total} showSizeChanger={false} onChange={setPage} simple />}
    </>}
    <Space size={4}><Text type="secondary">Task matches only; tracks do not represent all records in the reference database.</Text></Space>
  </div>;
}
