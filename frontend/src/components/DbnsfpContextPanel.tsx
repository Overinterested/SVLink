import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Descriptions, Drawer, Empty, Select, Space, Spin, Table, Tag, Typography, message } from 'antd';
import { dbnsfpService, dbnsfpStatus, finiteDisplay, histogramBins, recordPageProgress } from '../services/dbnsfpService';
import type { DbnsfpBatch, DbnsfpCatalog, DbnsfpExport, DbnsfpHistogram, DbnsfpRecords } from '../services/dbnsfpService';
import { openTaskFile } from '../services/taskService';
import type { ResultVariant } from '../types';

const { Text, Paragraph } = Typography;
const ready = (status: string) => ['READY', 'COMPLETED'].includes(status);
const active = (status: string) => ['QUEUED', 'RUNNING'].includes(status);
const errorText = (error: unknown) => error instanceof Error ? error.message : 'Request unavailable. Please retry.';

export function useDbnsfpSummaries(taskId: string | undefined, variantKeys: string[]) {
  const key = JSON.stringify(variantKeys);
  const identity = `${taskId || ''}:${key}`;
  const [result, setResult] = useState<{ identity: string; batch: DbnsfpBatch | null; error: string } | null>(null);
  useEffect(() => {
    if (!taskId || !variantKeys.length) return;
    const controller = new AbortController();
    dbnsfpService.summary(taskId, variantKeys, controller.signal).then((batch) => {
      if (!controller.signal.aborted) setResult({ identity, batch, error: '' });
    }).catch((e) => { if (!controller.signal.aborted) setResult({ identity, batch: null, error: errorText(e) }); });
    return () => controller.abort();
  }, [taskId, key]);
  return result?.identity === identity ? result : { batch: null, error: '' };
}

export default function DbnsfpContextPanel({ taskId, variant, taskExpiresAt, onClose }: { taskId: string; variant: ResultVariant; taskExpiresAt?: string; onClose: () => void }) {
  return <Drawer open title={`Reference region background · ${variant.id}`} width="min(1050px, 100vw)" onClose={onClose} destroyOnClose>
    <Context key={`${taskId}-${variant.variantKey}`} taskId={taskId} variant={variant} taskExpiresAt={taskExpiresAt} />
  </Drawer>;
}

function Context({ taskId, variant, taskExpiresAt }: { taskId: string; variant: ResultVariant; taskExpiresAt?: string }) {
  const variantKey = variant.variantKey!;
  const [catalog, setCatalog] = useState<DbnsfpCatalog | null>(null);
  const [batch, setBatch] = useState<DbnsfpBatch | null>(null);
  const [selectedSubEvent, setSelectedSubEvent] = useState('');
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [fields, setFields] = useState(['CADD_raw']);
  const [previewFields, setPreviewFields] = useState(['CADD_raw']);
  const [policy, setPolicy] = useState(false);
  const [cursors, setCursors] = useState<Array<{ cursor?: string; recordsBefore: number }>>([{ recordsBefore: 0 }]);
  const [records, setRecords] = useState<DbnsfpRecords | null>(null);
  const [recordsError, setRecordsError] = useState('');
  const [recordsLoading, setRecordsLoading] = useState(false);
  const [artifacts, setArtifacts] = useState<DbnsfpExport[]>([]);
  const [exportError, setExportError] = useState('');
  const [exportReload, setExportReload] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [histogram, setHistogram] = useState<DbnsfpHistogram | null>(null);
  const [histogramError, setHistogramError] = useState('');
  const [histogramLoading, setHistogramLoading] = useState(false);
  const histogramRequest = useRef<AbortController | null>(null);
  const eventSummaries = batch?.items.filter((item) => item.variantKey === variantKey) || [];
  const summary = eventSummaries.find((item) => item.subEvent === selectedSubEvent) || eventSummaries[0];
  const subEvent = summary?.subEvent || '';
  const status = summary?.status || batch?.status;
  const canRead = !!status && ready(status) && catalog?.available;
  const generation = batch?.generation;
  const currentPage = cursors[cursors.length - 1];
  const cursor = currentPage.cursor;
  const progress = records ? recordPageProgress(records.sourceRecords, currentPage.recordsBefore, records.items.length) : null;

  useEffect(() => {
    const controller = new AbortController(); setError(''); setBatch(null); setCatalog(null);
    Promise.all([dbnsfpService.fields(taskId, controller.signal), dbnsfpService.summary(taskId, [variantKey], controller.signal)]).then(([nextCatalog, nextBatch]) => {
      if (!controller.signal.aborted) { setCatalog(nextCatalog); setBatch(nextBatch); }
    }).catch((e) => { if (!controller.signal.aborted) setError(errorText(e)); });
    return () => { controller.abort(); histogramRequest.current?.abort(); };
  }, [taskId, variantKey, reload]);

  useEffect(() => {
    if (!canRead) return;
    const controller = new AbortController(); setRecordsLoading(true); setRecordsError(''); setRecords(null);
    dbnsfpService.records(taskId, variantKey, previewFields, cursor, controller.signal, subEvent).then((next) => {
      if (controller.signal.aborted) return;
      if (generation && next.generation !== generation) { setRecordsError('The resource generation changed. Refresh the reference context.'); return; }
      setRecords(next);
    }).catch((e) => { if (!controller.signal.aborted) setRecordsError(errorText(e)); }).finally(() => { if (!controller.signal.aborted) setRecordsLoading(false); });
    return () => controller.abort();
  }, [taskId, variantKey, subEvent, canRead, generation, previewFields, cursor, reload]);

  useEffect(() => {
    const controller = new AbortController(); let timer: ReturnType<typeof setTimeout> | undefined; let step = 0; let notBefore = 0; let inFlight = false;
    const load = async () => {
      if (document.hidden || controller.signal.aborted || inFlight) return;
      if (Date.now() < notBefore) { timer = setTimeout(load, notBefore - Date.now()); return; }
      inFlight = true;
      let retryAfterMs = 0;
      try {
        const next = await dbnsfpService.exports(taskId, controller.signal);
        if (controller.signal.aborted) return;
        setArtifacts(next.filter((item) => item.mode?.startsWith('dbnsfp-') && item.variantKeys?.includes(variantKey) && (!item.subEvent || item.subEvent === subEvent))); setExportError('');
        if (!next.some((item) => item.mode?.startsWith('dbnsfp-') && active(item.status))) return;
      } catch (e) { if (controller.signal.aborted) return; retryAfterMs = Number((e as { retryAfterMs?: number })?.retryAfterMs) || 0; setExportError(`Export status unknown: ${errorText(e)}`); } finally { inFlight = false; }
      notBefore = Date.now() + retryAfterMs;
      timer = setTimeout(load, Math.max(retryAfterMs, [2000, 5000, 10000, 30000][Math.min(step++, 3)] * (0.9 + Math.random() * 0.2)));
    };
    const visible = () => { if (timer) clearTimeout(timer); if (!document.hidden) void load(); };
    void load(); document.addEventListener('visibilitychange', visible);
    return () => { controller.abort(); if (timer) clearTimeout(timer); document.removeEventListener('visibilitychange', visible); };
  }, [taskId, variantKey, subEvent, exportReload]);

  const queueExport = async (mode: string) => {
    setSubmitting(true);
    try {
      const artifact = await dbnsfpService.createExport(taskId, variantKey, mode, mode === 'dbnsfp-records' ? fields : ['CADD_raw'], mode === 'dbnsfp-summary' ? undefined : subEvent);
      setArtifacts((old) => [artifact, ...old.filter((item) => item.exportId !== artifact.exportId)]); setExportReload((n) => n + 1);
    } catch (e) { message.error(errorText(e)); }
    finally { setSubmitting(false); }
  };
  const showHistogram = async (artifact: DbnsfpExport) => {
    histogramRequest.current?.abort(); const controller = new AbortController(); histogramRequest.current = controller;
    setHistogram(null); setHistogramError(''); setHistogramLoading(true);
    try {
      const next = await dbnsfpService.histogram(taskId, artifact.exportId, controller.signal);
      if (!controller.signal.aborted) {
        if (generation && next.generation && generation !== next.generation) setHistogramError('Histogram generation differs from this query. Refresh the context.');
        else setHistogram(next);
      }
    } catch (e) { if (!controller.signal.aborted) setHistogramError(errorText(e)); }
    finally { if (!controller.signal.aborted) setHistogramLoading(false); }
  };

  return <Space direction="vertical" size="middle" style={{ width: '100%' }}>
    <Alert showIcon type="info" message="dbNSFP reference SNV background" description="These are reference records in the queried region. CADD values describe reference SNVs; they are not an SV pathogenicity score or sample SNV calls." />
    <Text>Task expires: {taskExpiresAt ? new Date(taskExpiresAt).toLocaleString() : 'Not reported'}. Export expiry is shown separately for each artifact.</Text>
    {error ? <Alert type="error" showIcon message="Reference context unavailable" description={error} action={<Button onClick={() => setReload((n) => n + 1)}>Retry</Button>} /> : !batch || !catalog ? <Spin tip="Loading reference context…"><div style={{ height: 60 }} /></Spin> : <>
      {!canRead && <Alert showIcon type={status === 'FAILED' ? 'error' : 'info'} message={dbnsfpStatus((catalog.available ? status : catalog.status) || 'UNAVAILABLE')} description="Unavailable or unfinished reference context is not a zero-hit result." action={<Button onClick={() => setReload((n) => n + 1)}>Refresh context</Button>} />}
      {summary && ready(status || '') && <Card size="small" title="Reference region summary"><Descriptions size="small" column={2} bordered>
        {eventSummaries.length > 1 && <Descriptions.Item label="BND / TRA endpoint" span={2}><Select aria-label="dbNSFP breakpoint endpoint" style={{ minWidth: 260 }} value={subEvent} onChange={(value) => { histogramRequest.current?.abort(); setHistogram(null); setHistogramError(''); setHistogramLoading(false); setSelectedSubEvent(value); setCursors([{ recordsBefore: 0 }]); setRecords(null); }} options={eventSummaries.map((item) => ({ value: item.subEvent || '', label: `${item.subEvent || 'event'} · ${item.chrom}:${item.start.toLocaleString()}-${item.end.toLocaleString()}` }))} /></Descriptions.Item>}
        <Descriptions.Item label="Query interval" span={2}>{summary.chrom}:{summary.start}–{summary.end} · {summary.regionKind}</Descriptions.Item>
        <Descriptions.Item label="Unique chr/pos sites">{finiteDisplay(summary.uniqueSites)}</Descriptions.Item><Descriptions.Item label="Source records">{finiteDisplay(summary.sourceRecords)}</Descriptions.Item>
        <Descriptions.Item label="Scored records">{finiteDisplay(summary.scoredRecords)}</Descriptions.Item><Descriptions.Item label="Missing records">{finiteDisplay(summary.missingRecords)}</Descriptions.Item>
        <Descriptions.Item label="Finite elements">{finiteDisplay(summary.finiteElements)}</Descriptions.Item><Descriptions.Item label="NaN / infinite elements">{finiteDisplay(summary.nanElements)} / {finiteDisplay(summary.infiniteElements)}</Descriptions.Item>
        <Descriptions.Item label="CADD_raw min / mean / max" span={2}>{finiteDisplay(summary.elementMin)} / {finiteDisplay(summary.elementMean)} / {finiteDisplay(summary.elementMax)}</Descriptions.Item>
        <Descriptions.Item label="Numerical source" span={2}>{summary.numericSource || catalog.numericSource} · {catalog.fields.find((f) => f.id === 'CADD_raw')?.type || 'Storage type not reported'}</Descriptions.Item>
        <Descriptions.Item label="Generation" span={2}><Text code style={{ overflowWrap: 'anywhere' }}>{generation || 'Not reported'}</Text></Descriptions.Item>
      </Descriptions><Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>Statistics use every finite numerical element, including zero and negative values. The mean denominator is finiteElements. NaN and infinity are excluded; empty summaries remain unavailable. Parser intervals are inclusive; insertion queries use the breakpoint. DEL coordinates do not establish a confirmed deleted-base span.</Paragraph></Card>}
      {canRead && <>
        <Card size="small" title="Choose reference fields">
          <Select mode="multiple" showSearch optionFilterProp="label" aria-label="dbNSFP fields" style={{ width: '100%' }} value={fields} onChange={setFields} options={catalog.fields.map((f) => ({ value: f.id, label: `${f.label} · ${f.type} · ${f.statistical ? 'statistical' : f.exportable ? 'export only' : 'unavailable'}${f.reason ? ` (${f.reason})` : ''}`, disabled: !f.exportable }))} />
          <Space wrap style={{ marginTop: 12 }}><Button disabled={!fields.length} onClick={() => { setPreviewFields([...fields]); setCursors([{ recordsBefore: 0 }]); }}>Load selected preview fields</Button><Text type="secondary">Changing fields does not compute statistics.</Text></Space>
          <div style={{ marginTop: 12 }}><Checkbox checked={policy} onChange={(e) => setPolicy(e.target.checked)}>Use all finite numerical elements for CADD_raw statistics</Checkbox></div>
          <Space wrap style={{ marginTop: 12 }}><Button loading={submitting} disabled={!policy || !catalog.fields.some((f) => f.id === 'CADD_raw' && f.statistical)} onClick={() => queueExport('dbnsfp-histogram')}>Queue endpoint histogram</Button><Button loading={submitting} onClick={() => queueExport('dbnsfp-summary')}>Export SV endpoint summary</Button><Button loading={submitting} disabled={!fields.length} onClick={() => queueExport('dbnsfp-records')}>Export endpoint source records</Button></Space>
          <Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>Scope: one SV endpoint, {summary ? `${finiteDisplay(summary.sourceRecords)} source records` : 'record count unknown'}. BND and TRA endpoints are queried separately; a zero-hit endpoint does not imply the other endpoint has no reference records.</Paragraph>
        </Card>
        <Card size="small" title="Source records · up to 50 per page">
          {recordsError && <Alert type="error" showIcon message={recordsError} action={<Button onClick={() => setReload((n) => n + 1)}>Retry</Button>} />}
          {records && !ready(records.status) ? <Alert type="info" message={dbnsfpStatus(records.status)} /> : !recordsError && <Table size="small" loading={recordsLoading} rowKey={(r) => `${records?.generation}:${r.ordinal}`} dataSource={records?.items || []} pagination={false} scroll={{ x: 'max-content' }} locale={{ emptyText: recordsLoading ? 'Loading source records…' : 'No source records in this interval.' }} columns={[
            { title: 'Physical ordinal', dataIndex: 'ordinal' }, { title: 'Chr', dataIndex: 'chrom' }, { title: 'Position', dataIndex: 'pos' }, { title: 'REF', dataIndex: 'ref' }, { title: 'ALT', dataIndex: 'alt' },
            ...previewFields.map((field) => ({ title: field, key: field, render: (_: unknown, row: import('../services/dbnsfpService').DbnsfpRecord) => <Text style={{ overflowWrap: 'anywhere', display: 'block', maxWidth: 360 }}>{row.values[field] == null ? 'Missing' : typeof row.values[field] === 'object' ? JSON.stringify(row.values[field]) : String(row.values[field])}</Text> })),
          ]} />}
          <Space wrap style={{ marginTop: 12 }}><Button disabled={cursors.length === 1 || recordsLoading} onClick={() => setCursors((old) => old.slice(0, -1))}>Previous page</Button><Button disabled={!records?.hasMore || !records.nextCursor || recordsLoading} onClick={() => setCursors((old) => [...old, { cursor: records!.nextCursor, recordsBefore: progress!.viewedRecords }])}>Next page</Button><Text>Page {cursors.length} · {records ? `${finiteDisplay(records.uniqueSites)} unique sites / ${finiteDisplay(records.sourceRecords)} source records` : 'Counts unavailable'}</Text>{records && <Text type="secondary">+{progress!.remainingRecords.toLocaleString()} more records after this page</Text>}</Space>
        </Card>
      </>}
    </>}
    <Card size="small" title="Saved reference exports" extra={<Button size="small" onClick={() => setExportReload((n) => n + 1)}>Refresh status</Button>}>
      {exportError && <Alert type="warning" showIcon message={exportError} />}
      {!artifacts.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={exportError ? 'Export list unavailable' : 'No saved exports for this SV'} /> : artifacts.map((item) => <div key={item.exportId} style={{ borderBottom: '1px solid #eee', padding: '12px 0' }}><Space wrap><Text strong>{item.mode || 'dbNSFP export'}</Text><Tag>{dbnsfpStatus(item.status)}</Tag><Text code>{item.exportId}</Text>{ready(item.status) && item.downloadUrl && <Button size="small" onClick={() => openTaskFile(taskId, item.downloadUrl!).catch((e) => message.error(errorText(e)))}>Download {item.mode === 'dbnsfp-histogram' ? 'histogram JSON' : 'TSV.gz'}</Button>}{ready(item.status) && item.mode === 'dbnsfp-histogram' && <Button size="small" onClick={() => showHistogram(item)}>View histogram</Button>}</Space><div><Text type="secondary">Expires: {item.expiresAt ? new Date(item.expiresAt).toLocaleString() : 'Not reported'}{item.sizeBytes != null ? ` · ${item.sizeBytes.toLocaleString()} bytes` : ''}</Text></div>{(item.error || item.message) && <Text type={item.status === 'FAILED' ? 'danger' : 'secondary'}>{item.error || item.message}</Text>}</div>)}
    </Card>
    {histogramLoading && <Spin tip="Loading histogram…"><div style={{ height: 50 }} /></Spin>}
    {histogramError && <Alert type="error" message="Histogram unavailable" description={histogramError} />}
    {histogram && <Histogram value={histogram} />}
  </Space>;
}

function Histogram({ value }: { value: DbnsfpHistogram }) {
  const bins = histogramBins(value);
  const max = Math.max(1, ...bins.map((bin) => bin.count));
  if (!bins.length) return <Alert type={value.finiteElements === 0 ? 'info' : 'error'} message={value.finiteElements === 0 ? 'No finite elements in this reference interval.' : 'Histogram bin metadata is invalid; refresh the export.'} />;
  return <Card size="small" title={`${value.field} · complete reference region`}>
    <svg role="img" aria-label={`${value.field} histogram of ${value.finiteElements} finite numerical elements across the complete query interval`} viewBox="0 0 600 230" style={{ width: '100%', maxHeight: 300 }}>
      <title>{value.field} finite-element histogram</title>
      {bins.map((bin, i) => <rect key={i} x={40 + i * 540 / bins.length} y={190 - bin.count / max * 170} width={Math.max(1, 540 / bins.length - 1)} height={bin.count / max * 170} fill="#1677ff"><title>{bin.lower === null ? '−∞' : bin.lower} to {bin.upper === null ? '+∞' : bin.upper}: {bin.count}</title></rect>)}
      <line x1="40" y1="190" x2="580" y2="190" stroke="currentColor" /><text x="40" y="212" fontSize="12">{bins[0].lower === null ? '−∞' : finiteDisplay(bins[0].lower)}</text><text x="580" y="212" fontSize="12" textAnchor="end">{bins[bins.length - 1].upper === null ? '+∞' : finiteDisplay(bins[bins.length - 1].upper)}</text><text x="35" y="25" fontSize="12" textAnchor="end">{max}</text>
    </svg>
    <Paragraph type="secondary">All {finiteDisplay(value.finiteElements)} finite elements, {finiteDisplay(value.sourceRecords)} source records · {value.numericSource}. This distribution covers the full query interval, independent of the record preview page.</Paragraph>
    <details><summary>Accessible bin counts and boundaries</summary><Table size="small" pagination={false} rowKey="index" dataSource={bins.map((bin, index) => ({ index, lower: bin.lower === null ? '−∞' : bin.lower, upper: bin.upper === null ? '+∞' : bin.upper, count: bin.count }))} columns={[{ title: 'Lower', dataIndex: 'lower' }, { title: 'Upper', dataIndex: 'upper' }, { title: 'Elements', dataIndex: 'count' }]} /></details>
  </Card>;
}
