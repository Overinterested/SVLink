import { forwardRef, lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Col, Descriptions, Empty, Input, InputNumber, Modal, Popover, Row, Select, Space, Spin, Statistic, Switch, Table, Tag, Tabs, Typography, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { DownloadOutlined, EnvironmentOutlined, ReloadOutlined, SearchOutlined, LinkOutlined } from '@ant-design/icons';
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useParams } from 'react-router-dom';
import { openTaskFile, taskService } from '../services/taskService';
import type { AnnotationHit, ExportArtifact, GeneDetail, GeneEvidence, GeneLocus, KnownSvDetail, LocusSegment, ResourceRun, ResultOverview, ResultVariant, Task } from '../types';
import { geneLocusSources } from '../utils/geneLocusSources';
import ResourceRunsTable, { resourceRunCompleted, resourceRunName, resourceRunSelected } from '../components/ResultsViewer/ResourceRunsTable';
import DbnsfpContextPanel, { useDbnsfpSummaries } from '../components/DbnsfpContextPanel';
import { dbnsfpService, dbnsfpStatus, finiteDisplay } from '../services/dbnsfpService';
import type { DbnsfpCatalog } from '../services/dbnsfpService';
import AnnotationExportDialog from '../components/ResultsViewer/AnnotationExportDialog';
import PointRecordsDialog from '../components/ResultsViewer/PointRecordsDialog';
import InputSummary from '../components/ResultsViewer/InputSummary';
import { isPointResource, pointLabel, referenceAttributes, referenceFields } from '../utils/pointAnnotations';
import { referenceOverlap, sameContig } from '../utils/genomeLocus';
import { annotationResourceVersion } from '../utils/annotationVersion';
import { showConservation } from '../utils/conservationVisibility';
import { API_BASE_URL } from '../utils/constants';
import './SvSummaryPage.css';

const { Title, Paragraph, Text } = Typography;
const GenomeLocusView = lazy(() => import('../components/ResultsViewer/GenomeLocusView'));
const ReferenceLocusView = lazy(() => import('../components/ResultsViewer/ReferenceLocusView'));
const COLORS = ['#1677ff', '#13c2c2', '#52c41a', '#fa8c16', '#722ed1', '#eb2f96', '#f5222d'];

function displayInputType(type: string) { return type === 'UNKNOWN' ? 'Unspecified' : type; }
function chartData(values: Record<string, number> | undefined, formatName = (name: string) => name) { return Object.entries(values || {}).map(([name, value]) => ({ name: formatName(name), value })); }
function formatNumber(value: number) { return value.toLocaleString(); }
const GENE_RESOURCES = new Set(['gene', 'gencode', 'refseq']);
const GENE_EVIDENCE_OPTIONS = [
  { value: 'protein_coding', label: 'Protein-coding genes' },
  { value: 'open_targets_disease', label: 'Open Targets disease-associated genes' },
] as const;
const BASE_COLUMNS = [{ key: 'id', label: 'SV ID' }, { key: 'variantKey', label: 'Input record key' }, { key: 'position', label: 'Input coordinates' }, { key: 'type', label: 'SV type' }, { key: 'length', label: 'Length (bp)' }, { key: 'gene', label: 'Reference gene' }];
function variantIdentity(record: ResultVariant) { return record.variantKey || record.id; }
function uniqueHits(record: ResultVariant, resourceName: string) {
  const hits = record.annotations.filter((hit) => (hit.resourceId || hit.resource || 'Unspecified resource').toLowerCase() === resourceName.toLowerCase());
  return Array.from(new Map(hits.map((hit) => [JSON.stringify([hit.resourceId || hit.resource, hit.recordKey, hit.recordId, hit.subEvent, hit.chrom, hit.start, hit.end, hit.type, hit.referenceCoordinates, hit.referenceType, hit.frequency, hit.rawAttributes, hit.parsedAttributes, hit.fields]), hit])).values());
}
function geneValues(record: ResultVariant, geneResources: Set<string>) {
  const refs = record.geneRefs ?? record.annotations.flatMap((hit) => {
    if (![hit.resourceId, hit.resource].some((name) => name && geneResources.has(name.toLowerCase()))) return [];
    const fields = referenceFields(hit.fields);
    const value = (...values: unknown[]) => values.find((item): item is string => typeof item === 'string' && item.trim() !== '' && item.trim() !== '.')?.trim();
    const id = value(hit.geneId, fields.find((field) => field.field === 'gene_id')?.value);
    const symbol = value(hit.geneSymbol, fields.find((field) => ['gene_name', 'gene_symbol', 'symbol'].includes(field.field))?.value, id);
    return symbol ? [{ symbol, id: id || symbol, resource: hit.resource || hit.resourceId || '' }] : [];
  });
  const genes = new Map<string, Map<string, string>>();
  for (const { id, symbol, resource } of refs) {
    let sources = genes.get(symbol);
    if (!sources) genes.set(symbol, sources = new Map());
    if (!sources.has(id)) sources.set(id, resource);
  }
  return Array.from(genes, ([symbol, sources]) => ({ symbol, sources: Array.from(sources, ([id, resource]) => ({ id, resource })) }));
}
function useSearchText(value: string) {
  const [settled, setSettled] = useState(value);
  useEffect(() => { const timer = setTimeout(() => setSettled(value), 250); return () => clearTimeout(timer); }, [value]);
  return settled;
}

export default function SvSummaryPage() {
  const { taskId } = useParams<{ taskId: string }>();
  const [dbnsfpOverview, setDbnsfpOverview] = useState<{ status: string; catalog: DbnsfpCatalog | null }>({ status: 'LOADING', catalog: null });
  const [overview, setOverview] = useState<ResultOverview | null>(null);
  const [variants, setVariants] = useState<ResultVariant[]>([]);
  const [total, setTotal] = useState(0);
  const [activeTab, setActiveTab] = useState('overview');
  const [manifest, setManifest] = useState<any>(null);
  const [resources, setResources] = useState<any[]>([]);
  const [resourceRuns, setResourceRuns] = useState<ResourceRun[]>([]);
  const [task, setTask] = useState<Task | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const detailRequest = useRef(0);
  const annotationRequest = useRef<AbortController | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [tableLoading, setTableLoading] = useState(false);
  const [loadedListIdentity, setLoadedListIdentity] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [query, setQuery] = useState('');
  const [geneEvidence, setGeneEvidence] = useState<GeneEvidence>();
  const [type, setType] = useState<string>();
  const [chrom, setChrom] = useState<string>();
  const [resource, setResource] = useState<string>();
  const [annotatedOnly, setAnnotatedOnly] = useState(false);
  const [minLength, setMinLength] = useState<number | null>(null);
  const [maxLength, setMaxLength] = useState<number | null>(null);
  const [resourceQuery, setResourceQuery] = useState('');
  const searchText = useSearchText(query);
  const resourceSearchText = useSearchText(resourceQuery);
  const searchPending = query !== searchText || (Boolean(resource) && resourceQuery !== resourceSearchText);
  const [visibleColumns, setVisibleColumns] = useState<string[] | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportFormat, setExportFormat] = useState<ExportArtifact['format']>('tsv.gz');
  const [exportDialog, setExportDialog] = useState(false);
  const [artifact, setArtifact] = useState<ExportArtifact | null>(null);
  const [exportScope, setExportScope] = useState<number | null>(null);
  const exportRequest = useRef(0);
  const overviewRequest = useRef(0);
  const [drawer, setDrawer] = useState<{ kind: 'variant' | 'gene' | 'known' | 'annotation'; value: ResultVariant | GeneDetail | KnownSvDetail | AnnotationHit; contextVariant?: ResultVariant; geneReady?: boolean } | null>(null);
  const [dbnsfpVariant, setDbnsfpVariant] = useState<ResultVariant | null>(null);
  const dbnsfpSelected = ['READY', 'COMPLETED', 'RUNNING', 'QUEUED', 'FAILED', 'RESOURCE_UNAVAILABLE', 'EXPIRED', 'CANCELLED'].includes(dbnsfpOverview.status);
  const dbnsfp = useDbnsfpSummaries(taskId, dbnsfpSelected && activeTab === 'variants' ? variants.flatMap((item) => item.variantKey ? [item.variantKey] : []) : []);
  const [genomeContext, setGenomeContext] = useState<{ variant: ResultVariant; resource?: string } | null>(null);
  const [pointContext,setPointContext]=useState<{variant: ResultVariant; resource: any}|null>(null);

  const loadOverview = async (forceInitial = false) => {
    if (!taskId) return;
    const request = ++overviewRequest.current;
    const initialLoad = forceInitial || !overview;
    if (initialLoad) setLoading(true); else setRefreshing(true);
    try {
      // Auxiliary services must not hold the usable overview behind a slow request.
      void taskService.getManifest(taskId).then((value) => { if (request === overviewRequest.current) setManifest(value); }).catch(() => {});
      void taskService.getResources(taskId).then((value) => { if (request === overviewRequest.current) setResources(value); }).catch(() => {});
      void taskService.getResourceRuns(taskId).then((value) => { if (request === overviewRequest.current) setResourceRuns(value); }).catch(() => {});
      void taskService.getTaskStatus(taskId).then((value) => { if (request === overviewRequest.current) setTask(value); }).catch(() => {});
      void dbnsfpService.summary(taskId, []).then(async (state) => {
        const catalog = state.status === 'NOT_SELECTED' ? null : await dbnsfpService.fields(taskId);
        if (request === overviewRequest.current) setDbnsfpOverview({ catalog, status: state.status });
      }).catch(() => { if (request === overviewRequest.current) setDbnsfpOverview({ catalog: null, status: 'UNKNOWN' }); });
      const nextOverview = await taskService.getOverview(taskId);
      if (request === overviewRequest.current) setOverview(nextOverview);
    } catch (error) { if (request === overviewRequest.current) message.error(error instanceof Error ? error.message : 'Summary is not available.'); }
    finally { if (request === overviewRequest.current) { if (initialLoad) setLoading(false); setRefreshing(false); } }
  };

  const filterError = [minLength, maxLength].some((value) => value != null && (!Number.isSafeInteger(value) || value < 0)) ? 'Lengths must be non-negative whole numbers.' : minLength != null && maxLength != null && minLength > maxLength ? 'Minimum length must not exceed maximum length.' : '';
  const filters = useMemo(() => ({ chrom, gene: searchText.trim() || undefined, geneEvidence, svType: type, resource, resourceQuery: resource ? resourceSearchText.trim() || undefined : undefined, annotatedOnly: annotatedOnly || undefined, minLength: minLength ?? undefined, maxLength: maxLength ?? undefined }), [chrom, searchText, geneEvidence, type, resource, resourceSearchText, annotatedOnly, minLength, maxLength]);
  const listIdentity = JSON.stringify([taskId, page, pageSize, filters]);
  const tablePending = tableLoading || searchPending || (!filterError && loadedListIdentity !== listIdentity);
    useEffect(() => { setOverview(null); setManifest(null); setResources([]); setResourceRuns([]); setTask(null); setDbnsfpOverview({ status: 'LOADING', catalog: null }); setPage(1); setGeneEvidence(undefined); setActiveTab('overview'); setVariants([]); setArtifact(null); setExporting(false); setDrawer(null); setPointContext(null); setGenomeContext(null); setDbnsfpVariant(null); setVisibleColumns(null); loadOverview(true); return () => { overviewRequest.current++; detailRequest.current++; exportRequest.current++; }; }, [taskId]);
  useEffect(() => {
    if (!taskId || activeTab !== 'variants') return;
    if (filterError) { setVariants([]); setTotal(0); setTableLoading(false); return; }
    if (searchPending) { setVariants([]); setTableLoading(true); return; }
    const controller = new AbortController();
    setTableLoading(true);
    taskService.getVariants(taskId, { ...filters, page, pageSize }, controller.signal).then((next) => {
        if (controller.signal.aborted) return;
        setVariants(next.items); setTotal(next.total); setLoadedListIdentity(listIdentity);
        const totalPages = Math.max(1, Math.ceil(next.total / pageSize));
        if (page > totalPages) setPage(totalPages);
      }).catch((error) => {
        if (!controller.signal.aborted) { setVariants([]); setTotal(0); setLoadedListIdentity(listIdentity); message.error(error instanceof Error ? error.message : 'Variant list is not available.'); }
      }).finally(() => { if (!controller.signal.aborted) setTableLoading(false); });
    return () => controller.abort();
  }, [taskId, activeTab, page, pageSize, filters, filterError, searchPending]);
  useEffect(() => {
    if (!taskId || !artifact || !['QUEUED', 'RUNNING'].includes(artifact.status)) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      taskService.getExport(taskId, artifact.exportId, controller.signal).then((next) => {
        if (controller.signal.aborted) return;
        setArtifact(next); setExporting(next.status === 'QUEUED' || next.status === 'RUNNING');
      }).catch((error) => { if (!controller.signal.aborted) { setExporting(false); setArtifact({ ...artifact, status: 'FAILED', error: error instanceof Error ? error.message : 'Export status unavailable.' }); } });
    }, 2000);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [taskId, artifact]);

  const resourceNames = useMemo(() => {
    const names = [...(overview?.annotationResources || []), ...Object.keys(overview?.resourceCounts || {}), ...resources.map((item) => item.id || item.name).filter(Boolean), ...resourceRuns.map(resourceRunName).filter(Boolean)];
    const canonical = names.map((name: string) => {
      const snapshot = resources.find((item) => [item.id, item.name, item.label].some((value) => value && String(value).toLowerCase() === name.toLowerCase()));
      const run = resourceRuns.find((item) => [resourceRunName(item), item.label].some((value) => value && value.toLowerCase() === name.toLowerCase()));
      return snapshot?.id || (run ? resourceRunName(run) : '') || name;
    });
    return Array.from(new Map(canonical.map((name: string) => [name.toLowerCase(), name])).values()).filter((name) => {
      const run = resourceRuns.find(item => resourceRunName(item).toLowerCase() === name.toLowerCase());
      const snapshot = resources.find(item => String(item.id || item.name || '').toLowerCase() === name.toLowerCase());
      return run ? resourceRunSelected(run) : snapshot?.selected !== false && snapshot?.status !== 'NOT_SELECTED';
    });
  }, [overview, resources, resourceRuns]);
  const resourceLabel = (name: string) => resourceRuns.find((run) => resourceRunName(run).toLowerCase() === name.toLowerCase())?.label || resources.find((item) => String(item.id || item.name || '').toLowerCase() === name.toLowerCase())?.label || name;
  const resourceInfo = (name: string) => resources.find((item)=>[item.id,item.name,item.label].some(value=>String(value||'').toLowerCase()===name.toLowerCase())) || {id:name,label:resourceLabel(name)};
  const pointHit = (hit: AnnotationHit) => isPointResource(resourceInfo(hit.resourceId || hit.resource)) || ['SNP','SNV'].includes(String(hit.referenceType||'').toUpperCase());
  const resourceState = (name: string) => resourceRuns.find((run) => resourceRunName(run).toLowerCase() === name.toLowerCase());
  const resourceCountLabel = (name: string) => { const run = resourceState(name); return run && !resourceRunSelected(run) ? 'Not selected' : run && !resourceRunCompleted(run) ? run.status.replace(/_/g, ' ') : `${formatNumber(run?.retainedHitCount ?? run?.hitCount ?? overview?.resourceCounts?.[resourceLabel(name)] ?? overview?.resourceCounts?.[name] ?? run?.rawHitCount ?? 0)} hits`; };
  const geneResourceNames = new Set(GENE_RESOURCES);
  for (const name of resourceNames) {
    if (resourceInfo(name).category === 'gene' || /^((gene|gencode|refseq)_(grch37|chm13))$/i.test(name)) {
      geneResourceNames.add(name.toLowerCase());
      geneResourceNames.add(resourceLabel(name).toLowerCase());
    }
  }
  const annotationResourceNames = resourceNames.filter((name) => !geneResourceNames.has(name.toLowerCase()) && name.toLowerCase() !== 'dbnsfp');
  const columnOptions = [...BASE_COLUMNS, ...annotationResourceNames.map((name) => ({ key: `resource-${name}`, label: resourceLabel(name) }))];
  const selectedColumns = visibleColumns ?? columnOptions.map((column) => column.key);
  const resourceOptions = resourceNames.map((value) => { const run = resourceState(value); return { label: `${resourceLabel(value)} (${resourceCountLabel(value)})`, value, disabled: run != null && (!resourceRunSelected(run) || !resourceRunCompleted(run)) }; });
  const locusResourceOptions = resourceNames.filter((name) => {
    if(isPointResource(resourceInfo(name)) || resourceInfo(name)?.kind === 'score')return false;
    const item = resources.find((candidate) => String(candidate.id || candidate.name || '').toLowerCase() === name.toLowerCase());
    return !['lookup', 'gene_mapping', 'transcript_mapping', 'gene_constraint', 'gene_disease'].includes(String(item?.category || '').toLowerCase());
  }).map((value) => ({ label: resourceLabel(value), value }));
  const typeOptions = useMemo(() => Object.keys(overview?.svTypeCounts || {}).map((value) => ({ label: displayInputType(value), value })), [overview]);
  const limitedOffline = ['server_only', 'summary_only'].includes(manifest?.offlineScope);
  if (loading) return <div className="sdfa-page"><Spin /> <span style={{ marginLeft: 8 }}>Reading the result contract...</span></div>;
  if (!overview) return <div className="sdfa-page"><Empty description="This task has no result JSON yet." /></div>;
  const openVariant = async (record: ResultVariant) => {
    if (!taskId) return;
    const request = ++detailRequest.current;
    setDetailLoading(true); setDrawer({ kind: 'variant', value: record });
    try {
      const fullRecord = record.variantKey ? await taskService.getVariantByKey(taskId, record.variantKey) : await taskService.getVariant(taskId, record.id);
      if (request === detailRequest.current) setDrawer({ kind: 'variant', value: fullRecord });
    } catch (error) { if (request === detailRequest.current) message.warning(error instanceof Error ? error.message : 'Full variant details are unavailable; showing the returned row.'); }
    finally { if (request === detailRequest.current) setDetailLoading(false); }
  };
  const closeDetail = () => { annotationRequest.current?.abort(); detailRequest.current++; setDetailLoading(false); setDetailError(''); setDrawer(null); };
  const openAnnotation = async (hit: AnnotationHit, contextVariant: ResultVariant) => {
    if (!taskId) return;
    annotationRequest.current?.abort();
    const controller = new AbortController(); annotationRequest.current = controller;
    const request = ++detailRequest.current;
    setDrawer({ kind: 'annotation', value: hit, contextVariant }); setDetailError(''); setDetailLoading(true);
    try {
      const resourceId = hit.resourceId || hit.resource;
      const next = contextVariant.variantKey
        ? await taskService.getAnnotationHitByKey(taskId, contextVariant.variantKey, resourceId, hit.recordKey || hit.recordId, controller.signal)
        : await taskService.getAnnotationHit(taskId, contextVariant.id, resourceId, hit.recordKey || hit.recordId);
      if (!controller.signal.aborted && request === detailRequest.current) {
        const relation = {
          ...(hit.subEvent && hit.inputCoordinates ? {
            subEvent: hit.subEvent, inputCoordinates: hit.inputCoordinates, overlap: hit.overlap,
            retained: hit.retained, filterReasons: hit.filterReasons, typeMatch: hit.typeMatch,
          } : {}),
          ...(hit.matchedSubEvents ? { matchedSubEvents: hit.matchedSubEvents } : {}),
        };
        setDrawer({ kind: 'annotation', value: { ...next, ...relation, resourceVersion: annotationResourceVersion(next, resourceInfo(resourceId)) }, contextVariant });
      }
    } catch (error) { if (!controller.signal.aborted && request === detailRequest.current) setDetailError(error instanceof Error ? error.message : 'Reference record unavailable.'); }
    finally { if (!controller.signal.aborted && request === detailRequest.current) setDetailLoading(false); }
  };
  const openGene = async (id: string, symbol: string, contextVariant?: ResultVariant) => {
    if (!taskId) return;
    const request = ++detailRequest.current;
    setDetailLoading(true); setDrawer({ kind: 'gene', value: { id, symbol, variantCount: 0, variants: [], evidence: [] }, contextVariant, geneReady: false });
    try { const gene = await taskService.getGene(taskId, id); if (request === detailRequest.current) setDrawer({ kind: 'gene', value: gene, contextVariant, geneReady: true }); }
    catch (error) { if (request === detailRequest.current) { setDrawer(null); message.error(error instanceof Error ? error.message : 'Gene evidence unavailable.'); } }
    finally { if (request === detailRequest.current) setDetailLoading(false); }
  };
  const downloadTaskPackage = async () => {
    if (!taskId) return;
    try {
      await taskService.downloadResult(taskId);
      message.success('Task package download started.');
    } catch (error) {
      message.error(error instanceof Error ? error.message : 'Task package download failed.');
    }
  };
  const resetFilters = () => { setPage(1); setChrom(undefined); setQuery(''); setGeneEvidence(undefined); setType(undefined); setResource(undefined); setResourceQuery(''); setAnnotatedOnly(false); setMinLength(null); setMaxLength(null); };
  const requestExport = async (format: ExportArtifact['format'], fullDataset = false, annotationColumns: import('../types').AnnotationExportColumn[] = [], separator = ',', exportColumns?: string[]) => {
    if (!taskId || filterError || tablePending) return;
    const request = ++exportRequest.current;
    setExporting(true);
    setArtifact(null); setExportScope(fullDataset ? overview.variantCount : total);
    try {
      const visibleExportColumns = exportColumns ?? (fullDataset ? columnOptions.map((column) => column.key) : selectedColumns);
      const baseExportColumns = format === 'tsv.gz' ? visibleExportColumns.filter((column) => !column.startsWith('resource-')) : visibleExportColumns;
      const requestedFilters = fullDataset ? {} : filters;
      if (format === 'tsv.gz') {
        await taskService.downloadStreamExport(taskId, baseExportColumns, requestedFilters, annotationColumns, separator, 'variants', error => { if (request === exportRequest.current) message.error(error.message); });
        if (request !== exportRequest.current) return;
        setExporting(false);
        message.success('TSV.gz export started.');
        return;
      }
      const next = await taskService.createExport(taskId, format, requestedFilters, baseExportColumns, annotationColumns, separator);
      if (request !== exportRequest.current) return;
      setArtifact(next); setExporting(next.status === 'QUEUED' || next.status === 'RUNNING');
    } catch (error) { if (request === exportRequest.current) { setExporting(false); message.error(error instanceof Error ? error.message : 'Export failed.'); } }
  };
  const annotationCell = (record: ResultVariant, resourceName: string) => {
    const unique = uniqueHits(record, resourceName);
    const link = (hit: ResultVariant['annotations'][number], index: number) => { const snapshot = resources.find((item) => String(item.id || item.name || '').toLowerCase() === resourceName.toLowerCase()); const detail: AnnotationHit = { ...hit, variantId: record.id, variantKey: record.variantKey, resource: hit.resource || resourceName, recordId: hit.recordId || '', resourceVersion: hit.resourceVersion || snapshot?.release || snapshot?.version || null }; return <Button key={index} type="link" size="small" onClick={() => openAnnotation(detail, record)}>{detail.recordId || 'ID not reported'}</Button>; };
    const run = resourceState(resourceName);
    const summaryNames = [resourceName, resourceLabel(resourceName)].map((name) => name.toLowerCase());
    const resourceSummary = record.resourceSummaries == null ? undefined : Object.entries(record.resourceSummaries).find(([name]) => summaryNames.includes(name.toLowerCase()))?.[1] || { count: 0, previewCount: 0 };
    const count = resourceSummary?.count ?? unique.length;
    if (!count) return <Text type="secondary">{run && !resourceRunSelected(run) ? 'Not selected' : run && !resourceRunCompleted(run) ? 'Not assessed' : 'No association'}</Text>;
    return <div className="sdfa-hit-links"><Text type="secondary">{formatNumber(count)} matches</Text>{unique.slice(0,3).map(link)}{count > Math.min(unique.length,3) && <Button type="link" size="small" disabled={!record.variantKey} onClick={() => setPointContext({variant:record,resource:resourceInfo(resourceName)})}>+{formatNumber(count-Math.min(unique.length,3))} more</Button>}</div>;
  };
  const baseColumns: ColumnsType<ResultVariant> = [
    { title: 'SV ID', dataIndex: 'id', key: 'id', fixed: 'left', width: 170, render: (value: string, record) => <Button type="link" onClick={() => openVariant(record)}>{value}</Button> },
    { title: 'Input record key', dataIndex: 'variantKey', key: 'variantKey', width: 180, render: (value: string | undefined) => value || <Text type="secondary">Not recorded</Text> },
    { title: 'Input coordinates', key: 'position', width: 220, render: (_, record) => <Text code>{record.chrom}:{record.start.toLocaleString()}-{record.end.toLocaleString()}</Text> },
    { title: 'Type', dataIndex: 'type', key: 'type', width: 100, render: (value: string) => <Tag color="blue">{value}</Tag> },
    { title: 'Length (bp)', dataIndex: 'length', key: 'length', width: 130, render: (value: number) => value.toLocaleString() },
    { title: 'Reference gene', key: 'gene', width: 220, render: (_, record) => <Space wrap>{geneValues(record, geneResourceNames).map(({ symbol, sources }) => sources.length === 1
      ? <Button key={symbol} type="link" size="small" onClick={() => openGene(sources[0].id, symbol, record)}>{symbol}</Button>
      : <Popover key={symbol} trigger="click" title={symbol} content={<Space direction="vertical">{sources.map(({ id, resource }) =>
        <Button key={id} type="link" size="small" onClick={() => openGene(id, symbol, record)}>{resource === id || !resource ? id : `${resource} · ${id}`}</Button>,
      )}</Space>}><Button type="link" size="small">{symbol}</Button></Popover>)}</Space> },
  ];
  const annotationColumns = annotationResourceNames.filter((name) => selectedColumns.includes(`resource-${name}`)).map((name) => ({ title: resourceLabel(name), key: `resource-${name}`, width: 200, render: (_: unknown, record: ResultVariant) => annotationCell(record, name) }));
  const columns: ColumnsType<ResultVariant> = [...baseColumns.filter((column) => selectedColumns.includes(String(column.key))), ...(dbnsfpSelected ? [{
    title: 'dbNSFP · reference background', key: 'dbnsfp', width: 270, render: (_: unknown, record: ResultVariant) => {
      if (!record.variantKey) return <Text type="secondary">Input record key unavailable</Text>;
      const summaries = dbnsfp.batch?.items.filter((item) => item.variantKey === record.variantKey) || [];
      const summary = summaries[0];
      const status = summary?.status || dbnsfp.batch?.status;
      return <Space direction="vertical" size={0}><Button type="link" size="small" onClick={() => setDbnsfpVariant(record)}>Reference region background</Button>{dbnsfp.error ? <Text type="warning">Summary unavailable · open to retry</Text> : !dbnsfp.batch ? <Text type="secondary">Loading summary…</Text> : status !== 'READY' ? <Text type="secondary">{dbnsfpStatus(status || 'UNAVAILABLE')}</Text> : summaries.length > 1 ? <Text type="secondary">{summaries.length} BND/TRA endpoint summaries</Text> : summary ? <><Text>{finiteDisplay(summary.uniqueSites)} sites / {finiteDisplay(summary.sourceRecords)} source records</Text><Text type="secondary">{finiteDisplay(summary.scoredRecords)} scored records</Text><Text type="secondary">CADD_raw min / mean / max: {finiteDisplay(summary.elementMin)} / {finiteDisplay(summary.elementMean)} / {finiteDisplay(summary.elementMax)}</Text></> : <Text type="secondary">No summary returned</Text>}</Space>;
    },
  }] : []), ...(annotationColumns.length ? [{ title: 'Annotation', key: 'annotation', children: annotationColumns }] : [])];

  return <div className="sdfa-page sdfa-summary-page">
    <div className="sdfa-result-heading"><div><div className="sdfa-eyebrow">ANNOTATED DATASET · {overview.genomeBuild || 'Genome build not reported'}</div><Title level={2} style={{ margin: '4px 0' }}>Structural variant evidence</Title></div><Space wrap><Button icon={<ReloadOutlined spin={refreshing} />} loading={refreshing} onClick={() => loadOverview()}>Refresh summary</Button><Button icon={<DownloadOutlined />} onClick={downloadTaskPackage}>Download task package</Button><Button type="primary" loading={exporting} onClick={() => { setExportFormat('html'); setActiveTab('variants'); }}>Prepare HTML export</Button></Space></div>
    {limitedOffline && <Alert type="info" showIcon message="Browse the complete results online; prepare a filtered HTML export separately" description="The existing HTML contains a summary only. Select a scope in Variant explorer before requesting HTML export. Default limits are 20,000 SVs and 500,000 annotation relations; a dense selection may require narrower filters. TSV.gz and JSONL support larger scopes." style={{ marginBottom: 16 }} />}
    {(manifest?.inputFiltering || task?.warningMessage) && <InputSummary taskId={taskId} inputFiltering={manifest?.inputFiltering} warningMessage={task?.warningMessage} style={{ marginBottom: 16 }} />}
    {artifact && <Alert style={{ marginBottom: 16 }} showIcon type={artifact.status === 'FAILED' ? 'error' : artifact.status === 'COMPLETED' ? 'success' : 'info'} message={`${artifact.format.toUpperCase()} export: ${artifact.status}`} description={<Space direction="vertical" size={4}><span>Requested scope: {exportScope == null ? 'count unavailable' : `${formatNumber(exportScope)} SVs at request time`}. {artifact.status !== 'COMPLETED' || artifact.sizeBytes == null ? 'File size will be available after preparation.' : `File size: ${formatNumber(artifact.sizeBytes)} bytes.`}</span>{artifact.sha256 && <Text code style={{ overflowWrap: 'anywhere' }}>SHA-256: {artifact.sha256}</Text>}{(artifact.error || artifact.message) && <span>{artifact.error || artifact.message}</span>}{artifact.status === 'COMPLETED' && artifact.downloadUrl && <Button icon={<DownloadOutlined />} onClick={() => taskId && openTaskFile(taskId, artifact.downloadUrl!).catch((error) => message.error(error instanceof Error ? error.message : 'Could not open export.'))}>{artifact.format === 'html' ? 'Download HTML export (ZIP)' : 'Download export'}</Button>}</Space>} />}
    {task?.status === 'COMPLETED_WITH_ERRORS' && <Alert type="warning" showIcon message="Partial annotation results" description="Some selected resources did not complete. Successful annotations and the complete input SV list remain available; failed resources are not zero-hit results." style={{ marginBottom: 16 }} />}
    <Row gutter={[12, 12]}><Col xs={12} lg={4}><Card><Statistic title="SVs" value={overview.variantCount} /></Card></Col><Col xs={12} lg={4}><Card><Statistic title="Annotation hits" value={overview.annotationHitCount} /></Card></Col><Col xs={12} lg={4}><Card><Statistic title="Mean length" value={Number.isFinite(overview.meanLength) ? overview.meanLength : "Not reported"} suffix={Number.isFinite(overview.meanLength) ? "bp" : undefined} precision={0} /></Card></Col><Col xs={12} lg={4}><Card><Statistic title="Genes overlapped" value={overview.geneCount} /></Card></Col><Col xs={12} lg={4}><Card><Statistic title="Known SV records" value={overview.knownSvCount} /></Card></Col><Col xs={12} lg={4}><Card><Statistic title="PASS records" value={Number.isFinite(overview.passCount) ? overview.passCount : "Not reported"} /></Card></Col></Row>
    <Tabs activeKey={activeTab} onChange={setActiveTab} style={{ marginTop: 20 }} items={[
      { key: 'overview', label: 'Overview', children: <OverviewTab overview={overview} manifest={manifest} resources={resources} dbnsfp={dbnsfpOverview} onExplore={() => setActiveTab('variants')} /> },
      { key: 'variants', label: 'Variant explorer', children: <Card title="Candidate SV table" extra={<Text type="secondary">{tablePending ? 'Updating matching SVs…' : `${formatNumber(total)} matching SVs`}</Text>}>
        <div className="sdfa-explorer-filters">
          <label>Gene<Input aria-label="Search genes" prefix={<SearchOutlined />} placeholder="Gene symbol or identifier" value={query} onChange={(event) => { setPage(1); setQuery(event.target.value); }} allowClear /></label>
          <label title="Filters SVs by evidence for overlapping genes.">Gene evidence<Select aria-label="Gene evidence" placeholder={overview.geneEvidenceAvailable?.length ? 'All SVs' : 'Unavailable for this task'} allowClear value={geneEvidence} disabled={!overview.geneEvidenceAvailable?.length} options={GENE_EVIDENCE_OPTIONS.map((option) => ({
            ...option,
            label: option.value === 'open_targets_disease' && overview.openTargetsEvidence?.release
              ? `${option.label} (${overview.openTargetsEvidence.release})`
              : option.label,
            disabled: !overview.geneEvidenceAvailable?.includes(option.value),
          }))} onChange={(value) => { setPage(1); setGeneEvidence(value); }} /></label>
          <label>SV type<Select aria-label="SV type" placeholder="All types" allowClear value={type} options={typeOptions} onChange={(value) => { setPage(1); setType(value); }} /></label>
          <label>Chromosome<Select aria-label="Chromosome" placeholder="All chromosomes" allowClear value={chrom} options={Object.keys(overview.chromosomeCounts || {}).map((value) => ({ label: value, value }))} onChange={(value) => { setPage(1); setChrom(value); }} /></label>
          <label>Annotation resource<Select aria-label="Annotation resource" placeholder="All resources" allowClear value={resource} options={resourceOptions} onChange={(value) => { setPage(1); setResource(value); setResourceQuery(''); }} /></label>
          <label>Resource record search<Input aria-label="Search selected resource records" placeholder={resource ? 'Record ID or attribute' : 'Select a resource'} disabled={!resource} value={resourceQuery} onChange={(event) => { setPage(1); setResourceQuery(event.target.value); }} allowClear /></label>
          <label>Minimum length (bp)<InputNumber aria-label="Minimum length in base pairs" min={0} precision={0} value={minLength} onChange={(value) => { setPage(1); setMinLength(value); }} /></label>
          <label>Maximum length (bp)<InputNumber aria-label="Maximum length in base pairs" min={0} precision={0} value={maxLength} onChange={(value) => { setPage(1); setMaxLength(value); }} /></label>
        </div>
        <div className="sdfa-explorer-actions"><Space wrap>
          <label className="sdfa-toggle-label"><Switch size="small" checked={annotatedOnly} onChange={(checked) => { setPage(1); setAnnotatedOnly(checked); }} /> Annotated SVs only</label>
          <Button onClick={resetFilters} icon={<ReloadOutlined />}>Reset filters</Button>
          <Popover trigger="click" placement="bottomRight" title="Visible columns" content={<Space direction="vertical"><Space><Button size="small" onClick={() => setVisibleColumns(columnOptions.map(c => c.key))}>Select all columns</Button><Button size="small" onClick={() => setVisibleColumns([])}>Reset selection</Button></Space><Checkbox.Group className="sdfa-column-list" value={selectedColumns} options={columnOptions.map((column) => ({ label: column.label, value: column.key }))} onChange={(values) => setVisibleColumns(values as string[])} /></Space>}><Button>Columns ({selectedColumns.length})</Button></Popover>
          <Select aria-label="Export format" value={exportFormat} onChange={setExportFormat} options={[{ label: 'TSV.gz', value: 'tsv.gz' }, { label: 'JSONL', value: 'jsonl' }, { label: 'HTML', value: 'html' }]} />
          <Button icon={<DownloadOutlined />} loading={exporting} disabled={!!filterError || tablePending || (exportFormat !== 'tsv.gz' && !selectedColumns.length)} onClick={() => exportFormat === 'tsv.gz' ? setExportDialog(true) : requestExport(exportFormat)}>{tablePending ? 'Updating matching SVs…' : `Export ${formatNumber(total)} matching SVs`}</Button>
        </Space><Text type="secondary">Page {page} of {Math.max(1, Math.ceil(total / pageSize))}</Text></div>
        {filterError && <Alert style={{ marginBottom: 12 }} type="error" showIcon message={filterError} />}
        {!tablePending && !filterError && total === 0 && <Alert style={{ marginBottom: 12 }} type="info" showIcon message="No SVs match these filters" action={<Button size="small" onClick={resetFilters}>Reset filters</Button>} />}
        {!selectedColumns.length ? <Empty description="Select at least one visible column." /> : <Table rowKey={(record) => record.variantKey || `${record.row}-${record.id}`} loading={tablePending} columns={columns} dataSource={tablePending ? [] : variants} scroll={{ x: 'max-content' }} pagination={{ current: page, pageSize, total, showSizeChanger: true, showQuickJumper: true, pageSizeOptions: ['10', '25', '50', '100'], showTotal: (value, range) => `${range[0]}-${range[1]} of ${value} SVs`, onChange: (next, size) => { setPage(size !== pageSize ? 1 : next); setPageSize(Math.min(size, 100)); } }} />}
      </Card> },
      { key: 'genes', label: `Genes · ${overview.geneCount}`, children: activeTab === 'genes' && <LazyEntityTable taskId={taskId!} kind="genes" onOpen={(item) => openGene(item.id, (item as GeneDetail).symbol)} /> },
      { key: 'known', label: `Known SVs · ${overview.knownSvCount}`, children: activeTab === 'known' && <LazyEntityTable taskId={taskId!} kind="known" onOpen={async (item) => { const request = ++detailRequest.current; setDetailLoading(true); setDrawer({ kind: 'known', value: item }); try { const detail = await taskService.getKnownSv(taskId!, item.id); if(request === detailRequest.current)setDrawer({ kind: 'known', value: detail }); } catch (error) { if(request === detailRequest.current)message.error(error instanceof Error ? error.message : 'Known SV evidence unavailable.'); } finally { if(request === detailRequest.current)setDetailLoading(false); } }} /> },
      { key: 'resources', label: 'Resource execution', children: <ResourceRunsTable taskId={taskId} refreshKey={task?.updatedAt || task?.status} /> },
      ...(showConservation(manifest, resources, resourceRuns) ? [{ key: 'conservation', label: 'Conservation background', children: <Card title="Reference conservation">
        <Paragraph>Annotation hits and conservation tracks are reported separately. Conservation scores describe reference sequence; they are not SV pathogenicity scores. Missing coverage is not zero.</Paragraph>
        {Object.keys(manifest?.conservationSummary || {}).length ? <>
          <Table rowKey="resource" pagination={false} dataSource={Object.entries(manifest.conservationSummary).map(([resource, value]) => ({ resource, ...(value as { scoredVariants?: number; missingVariants?: number; scoredQueries?: number; missingQueries?: number }) }))} columns={[{ title: 'Resource', dataIndex: 'resource' }, { title: 'SVs with covered bases', dataIndex: 'scoredVariants' }, { title: 'SVs without covered bases', dataIndex: 'missingVariants' }, { title: 'Sub-events with coverage', dataIndex: 'scoredQueries', render: (count?: number) => count?.toLocaleString() ?? 'Not recorded' }, { title: 'Sub-events without coverage', dataIndex: 'missingQueries', render: (count?: number) => count?.toLocaleString() ?? 'Not recorded' }]} />
          {!limitedOffline && <Button style={{ marginTop: 16 }} onClick={() => taskId && openTaskFile(taskId, `${API_BASE_URL}/tasks/${taskId}/export/html`, true).catch((error) => message.error(error.message))}>Open existing HTML · check Conservation tab</Button>}
        </> : <Alert type="info" showIcon message="Conservation results are not available" description="A conservation resource was selected, but no summary was produced. Check Resource execution for its status. Missing results are not zero scores." />}
      </Card> }] : []),
    ]} />
    {taskId && pointContext && <PointRecordsDialog key={`${pointContext.variant.variantKey}-${pointContext.resource.id}`} taskId={taskId} variant={pointContext.variant} resource={pointContext.resource} open={!drawer} onClose={()=>setPointContext(null)} onOpenRecord={(hit)=>{void openAnnotation(hit,pointContext.variant);}} />}
    <Modal width={960} open={!!drawer} onCancel={closeDetail} title={drawer ? drawer.kind === 'annotation' && pointHit(drawer.value as AnnotationHit) ? `SNP annotation · ${pointLabel(drawer.value as AnnotationHit)}` : drawerTitle(drawer) : ''} footer={null} destroyOnClose className="sdfa-evidence-modal"><Spin spinning={detailLoading}>{detailError && <Alert type="error" showIcon message="Full reference details unavailable" description={detailError} action={<Button onClick={() => { if (drawer?.contextVariant) void openAnnotation(drawer.value as AnnotationHit, drawer.contextVariant); }}>Retry</Button>} />}{pointContext && drawer?.kind==='annotation' && <Button style={{marginBottom:12}} onClick={closeDetail}>Back to association table</Button>}{dbnsfpSelected && drawer?.kind === 'variant' && (drawer.value as ResultVariant).variantKey && <Button style={{ marginBottom: 12, marginRight: 8 }} onClick={() => setDbnsfpVariant(drawer.value as ResultVariant)}>dbNSFP reference background</Button>}{drawer && locusResourceOptions.length>0 && (drawer.kind === 'variant' || drawer.contextVariant) && !(drawer.kind === 'annotation' && (pointHit(drawer.value as AnnotationHit) || !!(drawer.value as AnnotationHit).associationKind)) && <Button style={{ marginBottom: 12 }} icon={<EnvironmentOutlined />} onClick={() => setGenomeContext({ variant: drawer.kind === 'variant' ? drawer.value as ResultVariant : drawer.contextVariant!, resource: drawer.kind === 'annotation' ? (drawer.value as AnnotationHit).resourceId || (drawer.value as AnnotationHit).resource : undefined })}>Genome locus</Button>}{drawer?.kind === 'variant' && <VariantDetail taskId={taskId} value={drawer.value as ResultVariant} onOpenHit={(hit) => { void openAnnotation(hit, drawer.value as ResultVariant); }} />}{drawer?.kind === 'gene' && (drawer.geneReady ? <LazyGeneDetailView key={`${(drawer.value as GeneDetail).id}-${drawer.contextVariant ? variantIdentity(drawer.contextVariant) : ''}`} taskId={taskId} value={drawer.value as GeneDetail} sources={geneLocusSources(drawer.value as GeneDetail, resources, manifest)} variant={drawer.contextVariant} /> : <Empty description="Loading gene details…" />)}{drawer?.kind === 'known' && <KnownSvDetailView value={drawer.value as KnownSvDetail} />}{drawer?.kind === 'annotation' && <AnnotationDetailView value={drawer.value as AnnotationHit} variant={drawer.contextVariant} point={pointHit(drawer.value as AnnotationHit)} />}</Spin></Modal>
    <Modal width={1100} open={!!genomeContext} onCancel={() => setGenomeContext(null)} title={`Genome locus${genomeContext ? ' · ' + genomeContext.variant.id : ''}`} footer={null} destroyOnClose className="sdfa-evidence-modal">
      {taskId && genomeContext?.variant.variantKey && <Suspense fallback={<Spin />}><GenomeLocusView key={`${taskId}-${genomeContext.variant.variantKey}-${genomeContext.resource || ''}`} taskId={taskId} variantKey={genomeContext.variant.variantKey} resources={locusResourceOptions} initialResource={genomeContext.resource} onOpenRecord={async (record) => {
        const hit = await taskService.getAnnotationHitByKey(taskId, genomeContext.variant.variantKey!, record.resourceId, record.recordKey || record.recordId).catch((error) => { message.error(error instanceof Error ? error.message : 'Reference record unavailable.'); return null; });
        if (hit) { setDetailError(''); setGenomeContext(null); setDrawer({ kind: 'annotation', value: hit, contextVariant: genomeContext.variant }); }
      }} /></Suspense>}
    </Modal>
    {taskId && dbnsfpVariant?.variantKey && <DbnsfpContextPanel taskId={taskId} variant={dbnsfpVariant} taskExpiresAt={task?.expiresAt || task?.retainedUntil} onClose={() => setDbnsfpVariant(null)} />}
    {taskId && <AnnotationExportDialog taskId={taskId} open={exportDialog} count={total} pending={tablePending} baseOptions={BASE_COLUMNS} onCancel={() => setExportDialog(false)} onExport={async (columns, separator, baseColumns) => { setExportDialog(false); await requestExport('tsv.gz', false, columns, separator, baseColumns); }} />}
  </div>;
}

function OverviewTab({ overview, manifest, resources, dbnsfp, onExplore }: { overview: ResultOverview; manifest: any; resources: any[]; dbnsfp: { status: string; catalog: DbnsfpCatalog | null }; onExplore: () => void }) {
  const standardResources = resources.filter((item) => String(item.id || item.name || '').toLowerCase() !== 'dbnsfp');
  const standardResourceCount = standardResources.length || Object.keys(overview.resourceCounts || {}).filter((name) => name.toLowerCase() !== 'dbnsfp').length;
  const chart = (data: Array<{ name: string; value: number }>, color: string, pie = false) => pie ? <ResponsiveContainer width="100%" height={270}><PieChart><Pie data={data} dataKey="value" nameKey="name" outerRadius={92} label>{data.map((entry, index) => <Cell key={entry.name} fill={COLORS[index % COLORS.length]} />)}</Pie><Tooltip /><Legend /></PieChart></ResponsiveContainer> : <ResponsiveContainer width="100%" height={270}><BarChart data={data}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip /><Bar dataKey="value" fill={color} radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer>;
  const topType = Object.entries(overview.svTypeCounts || {}).sort((a, b) => b[1] - a[1])[0]; const topContig = Object.entries(overview.chromosomeCounts || {}).sort((a, b) => b[1] - a[1])[0];
  const typeSummary = topType ? topType[0] === 'UNKNOWN' ? `Input type was not specified (${formatNumber(topType[1])} records). ` : `${topType[0]} is the most frequent input SV type (${formatNumber(topType[1])} records). ` : '';
  return <>{!['NOT_SELECTED', 'LOADING'].includes(dbnsfp.status) && <Alert style={{ marginBottom: 16 }} showIcon type={dbnsfp.status === 'FAILED' ? 'error' : dbnsfp.status === 'UNKNOWN' ? 'warning' : 'info'} message={`dbNSFP reference background: ${dbnsfpStatus(dbnsfp.status)}`} description={<Space direction="vertical" size={4}><span>Reference resource: {dbnsfp.catalog ? dbnsfp.catalog.available ? 'available' : 'unavailable' : 'availability unknown'}. Annotation hits and resource counts exclude dbNSFP reference background; source records and unique sites appear in the variant explorer.</span>{dbnsfp.status === 'UNKNOWN' && <span>Reference background status could not be read. Refresh the summary to retry.</span>}</Space>} action={<Button onClick={onExplore}>Open variant explorer</Button>} />}<Alert className="sdfa-insight-banner" type="info" showIcon message="Read this first" description={`${typeSummary}${topContig ? `${topContig[0]} carries the highest call count (${formatNumber(topContig[1])}). ` : ''}${overview.annotationHitCount ? `${formatNumber(overview.annotationHitCount)} annotation associations are available for evidence review (interval, score or identifier context, as selected).` : 'No annotation associations were reported for the selected resources.'}`} /><Row gutter={[16, 16]}><Col xs={24} lg={12}><Card title="Input record types" extra={<Text type="secondary">count</Text>}>{chart(chartData(overview.svTypeCounts, displayInputType), '#1677ff', true)}</Card></Col><Col xs={24} lg={12}><Card title="Contigs: where are the calls?" extra={<Text type="secondary">count</Text>}>{chart(chartData(overview.chromosomeCounts), '#13c2c2')}</Card></Col><Col xs={24} lg={12}><Card title="Length distribution: how large are events?">{chart(chartData(overview.lengthBins), '#722ed1')}</Card></Col></Row><Row gutter={[16, 16]} style={{ marginTop: 16 }}><Col xs={24} lg={12}><Card title="Standard annotation coverage"><Descriptions column={1} size="small"><Descriptions.Item label="Annotation hits">{formatNumber(overview.annotationHitCount)}</Descriptions.Item><Descriptions.Item label="Genes overlapped">{formatNumber(overview.geneCount)}</Descriptions.Item><Descriptions.Item label="Known SV records">{formatNumber(overview.knownSvCount)}</Descriptions.Item></Descriptions></Card></Col><Col xs={24} lg={12}><Card title="Provenance and resources"><Descriptions column={1} size="small"><Descriptions.Item label="Parser">{manifest?.parser || 'Recorded in task manifest'}</Descriptions.Item><Descriptions.Item label="Generated">{manifest?.generatedAt || 'Recorded in task manifest'}</Descriptions.Item><Descriptions.Item label="Standard annotation resources">{standardResourceCount}</Descriptions.Item><Descriptions.Item label="Genome build">{overview.genomeBuild || 'Not reported'}</Descriptions.Item></Descriptions><Space wrap>{standardResources.slice(0, 8).map((resource: any, index: number) => <Tag key={`${resource.name || resource.id || 'resource'}-${index}`}>{resource.name || resource.id || 'resource'}</Tag>)}</Space></Card></Col></Row></>;
}

function LazyEntityTable({ taskId, kind, onOpen }: { taskId: string; kind: 'genes' | 'known'; onOpen: (value: GeneDetail | KnownSvDetail) => void }) {
  const [rows, setRows] = useState<Array<GeneDetail | KnownSvDetail>>([]);
  const [total, setTotal] = useState(0); const [page, setPage] = useState(1); const [pageSize, setPageSize] = useState(25);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    const load = kind === 'genes' ? taskService.getGenes : taskService.getKnownSvs;
    load(taskId, { page, pageSize }, controller.signal).then((result) => { if (!controller.signal.aborted) { setRows(result.items); setTotal(result.total); } }).catch((error) => { if (!controller.signal.aborted) { setRows([]); setError(error instanceof Error ? error.message : 'List unavailable.'); } }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [taskId, kind, page, pageSize]);
  const columns: ColumnsType<GeneDetail | KnownSvDetail> = kind === 'known' ? [
    { title: 'Reference record ID', key: 'id', render: (_, record) => <Button type="link" onClick={() => onOpen(record)}>{(record as KnownSvDetail).recordId || record.id}</Button> },
    { title: 'Resource', key: 'resource', render: (_, record) => (record as KnownSvDetail).resource || 'Not reported' },
    { title: 'Reference coordinates', key: 'coordinates', render: (_, record) => { const known = record as KnownSvDetail; return known.chrom && known.start != null && known.end != null ? `${known.chrom}:${formatNumber(known.start)}-${formatNumber(known.end)}` : 'Not reported'; } },
    { title: 'Type', key: 'type', render: (_, record) => (record as KnownSvDetail).type || 'Not reported' },
    { title: 'Linked input records', key: 'variants', render: (_, record) => (record as KnownSvDetail).variantCount ?? (record as KnownSvDetail).variantIds?.length ?? 0 },
  ] : [
    { title: 'ID', dataIndex: 'id', render: (value: string, record) => <Button type="link" onClick={() => onOpen(record)}>{value}</Button> },
    { title: 'Linked input records', key: 'variants', render: (_, record) => (record as GeneDetail).variantCount },
    { title: 'Description', key: 'description', render: (_, record) => (record as GeneDetail).symbol },
  ];
  return <Card title={kind === 'genes' ? 'Overlapping reference genes' : 'Known structural variants'}>{error && <Alert type="error" showIcon message={error} />}<Table rowKey="id" loading={loading} dataSource={loading ? [] : rows} scroll={kind === 'known' ? { x: 1100 } : undefined} pagination={{ current: page, pageSize, total, pageSizeOptions: ['25', '50', '100'], showSizeChanger: true, onChange: (next, size) => { setPage(size !== pageSize ? 1 : next); setPageSize(Math.min(size, 100)); } }} columns={columns} /></Card>;
}
function drawerTitle(drawer: { kind: string; value: any }) { return drawer.kind === 'gene' ? `Gene · ${drawer.value.symbol}` : drawer.kind === 'known' ? `Known SV · ${drawer.value.recordId || drawer.value.id}` : drawer.kind === 'annotation' ? `${drawer.value.associationKind === 'identifier_join' ? 'Gene / transcript context' : drawer.value.associationKind === 'reference_background' ? 'Reference score summary' : 'Genome locus'} · ${drawer.value.recordId || 'record'}` : `Variant · ${drawer.value.id}`; }
function VariantDetail({ taskId, value, onOpenHit }: { taskId?: string; value: ResultVariant; onOpenHit: (hit: AnnotationHit) => void }) {
  const [annotations, setAnnotations] = useState(value.annotations);
  const [page, setPage] = useState(1); const [pageSize, setPageSize] = useState(value.annotationPageSize || 100);
  const [total, setTotal] = useState(value.annotationCount ?? value.annotations.length);
  const [loading, setLoading] = useState(false); const [error, setError] = useState('');
  useEffect(() => { setPage(1); setPageSize(value.annotationPageSize || 100); setAnnotations(value.annotations); setTotal(value.annotationCount ?? value.annotations.length); setError(''); }, [value]);
  useEffect(() => {
    if (!taskId || !value.variantKey) return;
    if (page === 1 && pageSize === (value.annotationPageSize || 100)) { setAnnotations(value.annotations); setError(''); setLoading(false); return; }
    const controller = new AbortController(); setLoading(true); setError('');
    taskService.getVariantAnnotations(taskId, value.variantKey, { page, pageSize }, controller.signal).then((result) => { if (!controller.signal.aborted) { setAnnotations(result.items); setTotal(result.total); } }).catch((error) => { if (!controller.signal.aborted) { setAnnotations([]); setError(error instanceof Error ? error.message : 'Annotation records unavailable.'); } }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [taskId, value, page, pageSize]);
  const hits = annotations.map((hit, index) => ({ ...hit, key: `${hit.resourceId || hit.resource}-${hit.recordKey || hit.recordId}-${index}`, variantId: value.id, variantKey: value.variantKey, resource: hit.resource || hit.resourceId || 'Unspecified resource', recordId: hit.recordId || '' }));
  return <Space direction="vertical" style={{ width: '100%' }}>
    <Descriptions bordered column={1} size="small">
      <Descriptions.Item label="Original input ID">{value.id}</Descriptions.Item>
      <Descriptions.Item label="Input record key">{value.variantKey || 'Not recorded'}</Descriptions.Item>
      <Descriptions.Item label="Input coordinates">{value.chrom}:{value.start.toLocaleString()}-{value.end.toLocaleString()}</Descriptions.Item>
      <Descriptions.Item label="Input type / length">{value.type} · {value.length.toLocaleString()} bp</Descriptions.Item>
      <Descriptions.Item label="Caller FILTER / QUAL">{value.filter} · {value.quality || 'Not reported'}</Descriptions.Item>
    </Descriptions>
    {value.annotationsComplete === false && <Alert type="info" showIcon message={`${formatNumber(total)} annotation records; the input row contains a bounded preview.`} />}
    {error && <Alert type="error" showIcon message={error} />}
    <Table size="small" rowKey="key" loading={loading} dataSource={hits} pagination={{ current: page, pageSize, total, showSizeChanger: !!value.variantKey, pageSizeOptions: ['25', '50', '100'], onChange: (next, size) => { setPage(size !== pageSize ? 1 : next); setPageSize(Math.min(size, 100)); }, showTotal: (count) => `${count} annotation records` }} scroll={{ x: 500 }} columns={[{ title: 'Annotation resource', dataIndex: 'resource' }, { title: 'Reference record ID', dataIndex: 'recordId', render: (id: string, hit) => <Button type="link" onClick={() => onOpenHit(hit)}>{id || 'ID not reported'}</Button> }, { title: 'Reference type', dataIndex: 'referenceType', render: (type: string | null) => type || 'Not reported' }]} />
  </Space>;
}
function AnnotationDetailView({ value, variant, point=false }: { value: AnnotationHit; variant?: ResultVariant; point?: boolean }) {
  const input = value.inputCoordinates || variant;
  const reference = value.referenceCoordinates;
  const interval = !point && !value.associationKind;
  const pair = referenceOverlap(input ? { ...input, type: input.type || variant?.type } : null, reference ? { ...reference, type: value.referenceType } : null);
  const coordinates = (item: { chrom: string; start: number | null; end: number | null; convention?: string; coordinateSystem?: string } | undefined | null) => item ? `${item.chrom}:${item.start?.toLocaleString() ?? 'POS not reported'}-${item.end?.toLocaleString() ?? 'END not reported'}${item.coordinateSystem || item.convention ? ` (${item.coordinateSystem || item.convention})` : ''}` : 'Not reported in this result';
  const frequency = typeof value.frequency === 'object' && value.frequency != null ? value.frequency.value == null ? value.frequency.status.replace(/_/g, ' ') : `${value.frequency.value} (${value.frequency.provenance || 'reference AF'})` : value.frequency ?? 'Not reported';
  const fraction = (item?: number | null) => item == null ? 'Not calculated' : `${(item * 100).toFixed(2)}%`;
  const attributes = referenceAttributes(value);
  return <Space direction="vertical" style={{ width: '100%' }}>
    {interval && <Suspense fallback={<Spin />}><ReferenceLocusView key={`${value.recordKey || value.recordId}-${variant?.variantKey || variant?.id}`} value={value} variant={variant} /></Suspense>}
    <Alert type="info" showIcon message={value.associationKind === 'identifier_join' ? 'Identifier-based context' : value.associationKind === 'reference_background' ? 'Reference score summary' : 'Reference overlap evidence'} description={value.associationKind === 'identifier_join' ? (value.identifierPolicy || 'Associated through the selected gene/transcript annotation; not an interval overlap.') : value.associationKind === 'reference_background' ? 'Length-weighted over covered reference bases. Missing bases are not zero; this is not a pathogenicity score for the input SV.' : 'Resource classifications and frequencies describe the reference record. An interval overlap alone does not establish allele identity or clinical significance.'} />
    <Descriptions bordered column={1} size="small">
      <Descriptions.Item label="Resource"><Tag color="blue">{value.resource}</Tag></Descriptions.Item>
      <Descriptions.Item label="Resource version">{annotationResourceVersion(value) || 'Not recorded'}</Descriptions.Item>
      <Descriptions.Item label="Reference assembly">{value.assembly || 'Not recorded'}</Descriptions.Item>
      <Descriptions.Item label="Resource execution">{value.retained === false ? 'Filtered by annotation criteria' : value.filterReasons?.length ? value.filterReasons.join('; ') : value.retained === true ? 'Retained' : 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Reference record ID"><Text code>{value.recordId || 'Not reported'}</Text></Descriptions.Item>
      <Descriptions.Item label="ID source">{value.recordIdType || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Matched input SV">{value.variantId}</Descriptions.Item>
      <Descriptions.Item label="Input record key">{value.variantKey || variant?.variantKey || 'Not recorded'}</Descriptions.Item>
      {(value.matchedSubEvents?.length ?? 0) > 1 && <Descriptions.Item label="Matched input events">
        {value.matchedSubEvents?.map(event => <div key={event.subEvent}>
          {event.subEvent} · {coordinates(event.inputCoordinates)}{event.overlap?.bp != null ? ` · ${event.overlap.bp.toLocaleString()} bp` : ''}
        </div>)}
      </Descriptions.Item>}
      <Descriptions.Item label={variant && variant.subEvents && variant.subEvents.length > 1 && value.associationKind !== 'identifier_join' ? 'Matched sub-event' : 'Input coordinates'}>{coordinates(input)}{variant?.subEvents && variant.subEvents.length > 1 && value.subEvent && value.associationKind !== 'identifier_join' ? ` · ${value.subEvent}` : ''}</Descriptions.Item>
      <Descriptions.Item label="Input SV type">{variant?.type || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Reference coordinates">{coordinates(reference)}</Descriptions.Item>
      {!point && <Descriptions.Item label="Reference SV type">{value.referenceType || 'Not reported'}</Descriptions.Item>}
      <Descriptions.Item label="Reference frequency">{frequency}</Descriptions.Item>
      {interval && <><Descriptions.Item label="Overlap status">{value.overlap?.status || 'Not calculated'}</Descriptions.Item>
      <Descriptions.Item label={pair?.anchor ? 'POS anchor overlap' : 'Overlap length'}>{pair ? `${pair.bp.toLocaleString()} bp` : 'Not calculated'}</Descriptions.Item>
      <Descriptions.Item label="Input / reference overlap">{fraction(value.overlap?.inputFraction)} / {fraction(value.overlap?.referenceFraction)}</Descriptions.Item>
      <Descriptions.Item label="Reciprocal overlap">{fraction(value.overlap?.reciprocal)}</Descriptions.Item></>}
    </Descriptions>
    <Card size="small" title="Resource attributes">{attributes.map(([key, item]) => <div className="sdfa-attribute-row" key={key}><Text type="secondary">{key}</Text><Text code>{typeof item === 'object' ? JSON.stringify(item) : String(item)}</Text></div>)}{value.rawAttributes && <details><summary>Original resource attributes</summary><pre className="sdfa-raw-attributes">{value.rawAttributes}</pre></details>}</Card>
  </Space>;
}

function LazyGeneDetailView({ taskId, value, variant, sources }: { taskId?: string; value: GeneDetail; variant?: ResultVariant; sources: Array<{ label: string; value: string }> }) {
  const [selectedSource, setSource] = useState<string>();
  const source = sources.some(option => option.value === selectedSource) ? selectedSource : sources[0]?.value;
  const [selectedVariantId, setSelectedVariantId] = useState(variant ? variantIdentity(variant) : value.variants[0] || '');
  const [locus, setLocus] = useState<GeneLocus | null>(null);
  const [region, setRegion] = useState<{ start: number; end: number } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const svgRef = useRef<SVGSVGElement | null>(null);
  const evidence = Array.from(new Map(value.evidence.map((item) => [item.variantId + '|' + item.resource + '|' + item.value, item])).values());
  const openTargetsGeneId = value.openTargetsGeneIdStatus === 'ambiguous' ? undefined : value.openTargetsGeneId || (/^ENSG\d+(?:\.\d+)?$/.test(value.id) ? value.id.replace(/\.\d+$/, '') : undefined);
  useEffect(() => {
    if (!taskId || !source) return;
    const controller = new AbortController();
    setLoading(true); setError(''); setLocus(null);
    taskService.getGeneLocus(taskId, value.id, source, selectedVariantId || undefined, controller.signal)
      .then((next) => { if (!controller.signal.aborted) { setLocus(next); setRegion(next.region); } })
      .catch((reason) => { if (!controller.signal.aborted) { setLocus(null); setError(reason instanceof Error ? reason.message : 'Locus data is unavailable.'); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [taskId, value.id, source, selectedVariantId]);
  return <Space direction="vertical" style={{ width: '100%' }}>
    <Alert type="success" showIcon message="Gene evidence" description="Reference transcripts and overlap evidence use the annotation sources recorded for this task." />
    <Descriptions bordered column={1} size="small"><Descriptions.Item label="Gene symbol"><Tag color="blue">{value.symbol}</Tag></Descriptions.Item><Descriptions.Item label="Stable identifier">{value.id}</Descriptions.Item><Descriptions.Item label="Linked input records">{value.variantCount}</Descriptions.Item><Descriptions.Item label={<Popover content="Counts explicit field evidence. Coordinate overlaps and transcript models are shown separately."><span>Field evidence entries</span></Popover>}>{evidence.length}</Descriptions.Item></Descriptions>
    <Card size="small" title="Genome locus" extra={sources.length > 0 ? <Select aria-label="Transcript annotation source" size="small" value={source} onChange={setSource} options={sources} /> : undefined}>
      {!sources.length && <Empty description="No transcript source is recorded for this gene." />}
      {!variant && value.variants.length > 0 && <Select aria-label="Input record shown in genome locus" style={{ minWidth: 240, marginBottom: 10 }} placeholder="Select a linked input record" value={selectedVariantId || undefined} onChange={setSelectedVariantId} options={value.variants.map((id) => ({ label: id, value: id }))} allowClear />}
      {loading && <div className="sdfa-locus-loading"><Spin /> Loading transcript coordinates…</div>}
      {error && <Alert type="warning" showIcon message="Locus data unavailable" description={error} />}
      {!loading && locus && <>{locus.selectedSvOutsideContig && <Alert type="info" showIcon message={locus.selectedSv?.type && locus.selectedSv.type !== 'UNKNOWN' ? 'Selected SV is on a different contig' : 'Selected input interval is on a different contig'} description={`The transcript model is on ${locus.chrom}; the selected input is on another contig and is not overlaid.`} />}{locus.fallback ? <Alert type="warning" showIcon message={`${source} transcript coordinates unavailable`} description={locus.unavailableReason || 'This result does not contain a verified transcript structure for the selected source. Overlap evidence remains available below.'} /> : <><Descriptions size="small" column={1}><Descriptions.Item label="Assembly / source">{locus.assembly || 'Not recorded'} / {locus.source}{locus.sourceVersion ? ` ${locus.sourceVersion}` : ' (version not recorded)'}</Descriptions.Item><Descriptions.Item label="Genome coordinates">{locus.chrom}:{locus.start.toLocaleString()}-{locus.end.toLocaleString()} · {locus.strand}</Descriptions.Item>{locus.selectedSv && <Descriptions.Item label={locus.selectedSv.type && locus.selectedSv.type !== 'UNKNOWN' ? 'Selected input SV' : 'Selected input interval'}>{locus.selectedSv.id}{locus.selectedSv.type && locus.selectedSv.type !== 'UNKNOWN' ? ` · ${locus.selectedSv.type}` : ''} · {locus.selectedSv.length.toLocaleString()} bp</Descriptions.Item>}</Descriptions><Space wrap style={{ marginBottom: 8 }}><Button size="small" onClick={() => setRegion(locus.region)}>Fit gene + input</Button><Button size="small" aria-label="Zoom in" onClick={() => setRegion((current) => zoomLocusRegion(current || locus.region, 0.5))}>+</Button><Button size="small" aria-label="Zoom out" onClick={() => setRegion((current) => zoomLocusRegion(current || locus.region, 2))}>−</Button><Button size="small" icon={<DownloadOutlined />} onClick={() => downloadGeneLocusSvg(svgRef.current, value.id, locus.source)}>Download SVG</Button></Space><TranscriptLocusSvg ref={svgRef} locus={locus} region={region || locus.region} /></>}</>}
      {!loading && !error && !locus && <Empty description="No transcript coordinates were found for this source." />}
    </Card>
    <OpenTargetsEvidence gene={value} targetGeneId={openTargetsGeneId} />
    <Card size="small" title="External records"><Space wrap>{openTargetsGeneId && <Button type="link" icon={<LinkOutlined />} href={'https://platform.opentargets.org/target/' + encodeURIComponent(openTargetsGeneId)} target="_blank">Open OpenTargets page</Button>}<Button type="link" icon={<LinkOutlined />} href={'https://www.ncbi.nlm.nih.gov/gene/?term=' + encodeURIComponent(value.symbol)} target="_blank">NCBI Gene</Button>{openTargetsGeneId && <Button type="link" icon={<LinkOutlined />} href={'https://www.ensembl.org/Homo_sapiens/Gene/Summary?g=' + encodeURIComponent(openTargetsGeneId)} target="_blank">Ensembl</Button>}</Space></Card>
    <Table size="small" rowKey={(row) => row.variantId + '-' + row.resource + '-' + row.value} dataSource={evidence} pagination={{ pageSize: 8 }} columns={[{ title: 'Input record', dataIndex: 'variantId' }, { title: 'Resource field', dataIndex: 'resource' }, { title: 'Normalized value', dataIndex: 'value', render: (item: string) => <Text code>{item}</Text> }]} />
  </Space>;
}

const LOCUS_COLORS: Record<string, string> = { UTR5: '#efb4bd', EXON: '#a9d8c4', UTR3: '#aecfe5' };
const SV_COLORS: Record<string, string> = { DEL: '#cf687c', DUP: '#9a78be', INV: '#648fba', INS: '#8b7aa5', BND: '#8b7aa5', TRA: '#8b7aa5' };

function zoomLocusRegion(region: { start: number; end: number }, factor: number) {
  const center = (region.start + region.end) / 2;
  const half = Math.max(10, (region.end - region.start) * factor / 2);
  return { start: Math.max(1, Math.round(center - half)), end: Math.round(center + half) };
}

function downloadGeneLocusSvg(svg: SVGSVGElement | null, geneId: string, source: string) {
  if (!svg) return;
  const copy = svg.cloneNode(true) as SVGSVGElement;
  const styles = document.createElementNS('http://www.w3.org/2000/svg', 'style');
  styles.textContent = '.sdfa-locus-tick{font:11px sans-serif;fill:#64748b}.sdfa-locus-transcript-label{font:650 12px sans-serif;fill:#17324d}.sdfa-locus-transcript-meta{font:10px sans-serif;fill:#64748b}.sdfa-locus-legend-svg{font:11px sans-serif;fill:#617279}';
  copy.insertBefore(styles, copy.firstChild);
  const blob = new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${geneId}-${source}-locus.svg`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

const TranscriptLocusSvg = forwardRef<SVGSVGElement, { locus: GeneLocus; region: { start: number; end: number } }>(function TranscriptLocusSvg({ locus, region }, ref) {
  const [hover, setHover] = useState<{ title: string; lines: string[] } | null>(null);
  const width = 1000; const labelWidth = 240; const right = 980; const rowHeight = 46; const top = 110;
  const min = region.start; const max = region.end; const span = Math.max(1, max - min + 1);
  const x = (value: number) => labelWidth + ((Math.min(max, Math.max(min, value)) - min) / span) * (right - labelWidth);
  const ticks = Array.from({ length: 6 }, (_, index) => Math.round(min + ((max - min) * index) / 5));
  const transcriptRows = locus.transcripts || [];
  const height = top + Math.max(1, transcriptRows.length) * rowHeight + 42;
  const selected = locus.selectedSv;
  const svType = selected?.type?.toUpperCase() || '';
  const selectedSameContig = selected != null && sameContig(selected.chrom, locus.chrom);
  const svColor = SV_COLORS[svType] || '#C9CCD6';
  const pointVariant = /INS|BND|TRA/.test(svType);
  const selectedVisible = selectedSameContig && selected && (pointVariant
    ? selected.start >= min && selected.start <= max
    : selected.start <= max && selected.end >= min);
  const svStart = selected && selectedVisible ? x(pointVariant ? selected.start : Math.max(min, selected.start)) : 0;
  const svEnd = selected && selectedVisible ? x(Math.min(max, selected.end)) : 0;
  const featureTip = (transcript: string, segment: LocusSegment) => [locus.symbol, 'Transcript: ' + transcript, 'Feature: ' + segment.kind, 'Exon: ' + (segment.exonNumber || 'not reported'), 'Start: ' + segment.start.toLocaleString(), 'End: ' + segment.end.toLocaleString(), 'Length: ' + segment.length.toLocaleString() + ' bp', 'Strand: ' + locus.strand, 'Source: ' + locus.source];
  const selectedHasSvType = !!selected?.type && selected.type !== 'UNKNOWN';
  const inputLabel = selectedHasSvType ? 'Selected input SV' : 'Selected input interval';
  const svTip = selected ? { title: inputLabel, lines: ['ID: ' + selected.id, ...(selectedHasSvType ? ['Type: ' + selected.type] : []), 'Start: ' + selected.start.toLocaleString(), 'End: ' + selected.end.toLocaleString(), 'Length: ' + selected.length.toLocaleString() + ' bp'] } : null;
  useEffect(() => setHover(null), [locus]);
  return <><div className="sdfa-locus-scroll"><div className="sdfa-locus-svg-wrap" style={{ minWidth: 760 }}>
    <svg ref={ref} xmlns="http://www.w3.org/2000/svg" viewBox={'0 0 ' + width + ' ' + height} role="img" aria-label={locus.symbol + ' transcript and input locus view'} className="sdfa-locus-svg">
      <text x="12" y="20" className="sdfa-locus-transcript-label">{locus.symbol} · {locus.source}</text>
      <text x="12" y="38" className="sdfa-locus-transcript-meta">{transcriptRows.length} transcripts · {locus.strand} strand</text>
      <line x1={labelWidth} x2={right} y1={43} y2={43} stroke="#879aa2" />
      {ticks.map((tick, index) => <g key={tick}><line x1={x(tick)} x2={x(tick)} y1={38} y2={47} stroke="#879aa2" /><text x={x(tick)} y={30} textAnchor={index === 0 ? 'start' : index === ticks.length - 1 ? 'end' : 'middle'} className="sdfa-locus-tick">{tick.toLocaleString()}</text></g>)}
      {selectedVisible && selected && svTip && <g className="sdfa-locus-sv-overlay" pointerEvents="none">
        {pointVariant ? <line x1={svStart} x2={svStart} y1={top - 6} y2={top + Math.max(1, transcriptRows.length) * rowHeight} stroke={svColor} strokeWidth="6" strokeDasharray="4 3" opacity="0.75" /> : <rect x={svStart} y={top - 2} width={Math.max(4, svEnd - svStart)} height={Math.max(1, transcriptRows.length * rowHeight + 4)} fill={svColor} fillOpacity="0.16" stroke={svColor} strokeWidth="1.4" strokeDasharray="5 3" />}
        <title>{inputLabel + ' ' + selected.id + ': ' + (selectedHasSvType ? selected.type + ' ' : '') + selected.start + '-' + selected.end + ' (' + selected.length + ' bp)'}</title>
      </g>}
      {transcriptRows.map((transcript, rowIndex) => {
        const y = top + rowIndex * rowHeight;
        return <g key={transcript.transcriptId}>
          <text x="12" y={y + 10} className="sdfa-locus-transcript-label">{transcript.transcriptId}</text>
          <text x="12" y={y + 25} className="sdfa-locus-transcript-meta">{transcript.strand} · {transcript.start.toLocaleString()}–{transcript.end.toLocaleString()}</text>
          {transcript.end >= min && transcript.start <= max && <line x1={x(transcript.start)} x2={x(transcript.end)} y1={y + 12} y2={y + 12} stroke="#b5c4ca" />}
          {transcript.segments.map((segment, index) => { if (segment.end < min || segment.start > max) return null; const start = Math.max(min, segment.start); const end = Math.min(max, segment.end); const detail = { title: segment.kind, lines: featureTip(transcript.transcriptId, segment) }; return <rect key={transcript.transcriptId + '-' + segment.kind + '-' + segment.start + '-' + index} x={x(start)} y={y} width={Math.max(0.45, x(end + 1) - x(start))} height={24} fill={LOCUS_COLORS[segment.kind] || '#cec1e2'} stroke="#78939b" strokeWidth=".5" role="button" tabIndex={0} aria-label={detail.lines.join('. ')} onMouseEnter={() => setHover(detail)} onFocus={() => setHover(detail)} onClick={() => setHover(detail)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setHover(detail); } }}><title>{detail.lines.join(' · ')}</title></rect>; })}
        </g>;
      })}
      {selectedVisible && selected && svTip && <g className="sdfa-locus-sv-marker" role="button" tabIndex={0} aria-label={svTip.lines.join('. ')} onMouseEnter={() => setHover(svTip)} onFocus={() => setHover(svTip)} onClick={() => setHover(svTip)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setHover(svTip); } }}>
        <title>{svTip.lines.join(' · ')}</title>
        <text x={labelWidth} y={65} className="sdfa-locus-tick">{(selectedHasSvType ? selected.type : 'Interval') + ' · ' + selected.id + ' · ' + selected.length.toLocaleString() + ' bp' + (pointVariant ? ' · anchor' : '')}</text>
        <line x1={svStart} x2={pointVariant ? svStart : svEnd} y1={70} y2={70} stroke={svColor} strokeWidth="3" />
        <line x1={svStart} x2={svStart} y1={64} y2={79} stroke={svColor} strokeWidth="2" />
        {pointVariant && <polygon className="sv-marker-arrow" points={(svStart - 6) + ',77 ' + (svStart + 6) + ',77 ' + svStart + ',89'} fill={svColor} />}
      </g>}
      <g className="sdfa-locus-legend-svg" transform={`translate(12 ${top + Math.max(1, transcriptRows.length) * rowHeight + 26})`}>
        <rect x="0" y="-11" width="12" height="12" rx="2" fill={LOCUS_COLORS.UTR5} stroke="#78939b" strokeWidth=".5" /><text x="18" y="0">5′ UTR</text>
        <rect x="105" y="-11" width="12" height="12" rx="2" fill={LOCUS_COLORS.EXON} stroke="#78939b" strokeWidth=".5" /><text x="123" y="0">Exon</text>
        <rect x="190" y="-11" width="12" height="12" rx="2" fill={LOCUS_COLORS.UTR3} stroke="#78939b" strokeWidth=".5" /><text x="208" y="0">3′ UTR</text>
        {selected && <><rect x="285" y="-11" width="12" height="12" rx="2" fill={svColor} fillOpacity=".16" stroke={svColor} strokeWidth="1.4" strokeDasharray="4 2" /><text x="303" y="0">Dashed overlay: selected {selectedHasSvType ? 'SV' : 'interval'}{pointVariant ? ' · anchor' : ''}</text></>}
      </g>
    </svg>
  </div></div>{hover && <div className="sdfa-locus-detail" role="status"><b>{hover.title}</b>{hover.lines.map((line) => <span key={line}>{line}</span>)}</div>}</>;
});

function OpenTargetsEvidence({ gene, targetGeneId }: { gene: GeneDetail; targetGeneId?: string }) {
  const [state, setState] = useState<{ status: 'idle' | 'loading' | 'live' | 'unavailable'; data?: any; error?: string; fetchedAt?: string }>({ status: 'idle' });
  const request = useRef<AbortController | null>(null);
  const stableId = targetGeneId?.replace(/\.\d+$/, '') || '';
  const validId = /^ENSG\d+$/.test(stableId);
  useEffect(() => { setState({ status: 'idle' }); return () => request.current?.abort(); }, [gene.id, stableId]);
  const load = async () => {
    if (!validId) return;
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    setState({ status: 'loading' });
    const timeout = window.setTimeout(() => {
      if (request.current !== controller || controller.signal.aborted) return;
      controller.abort();
      setState({ status: 'unavailable', error: 'Open Targets did not respond in time.' });
    }, 10000);
    try {
      const response = await fetch('https://api.platform.opentargets.org/api/v4/graphql', { method: 'POST', signal: controller.signal, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ query: 'query GeneEvidence($id:String!){ target(ensemblId:$id){ id approvedSymbol approvedName biotype associatedDiseases(page:{index:0,size:5}){count rows{score disease{id name}}} } }', variables: { id: stableId } }) });
      const body = await response.json();
      if (!response.ok || body.errors) throw new Error(body.errors?.[0]?.message || 'OpenTargets returned no target.');
      const target = body.data?.target;
      if (!target || target.id !== stableId) throw new Error('OpenTargets returned no exact match for this Ensembl gene identifier.');
      if (!controller.signal.aborted) setState({ status: 'live', data: target, fetchedAt: new Date().toISOString() });
    } catch (error) { if (!controller.signal.aborted) setState({ status: 'unavailable', error: error instanceof Error ? error.message : 'OpenTargets is unavailable.' }); }
    finally { window.clearTimeout(timeout); }
  };
  const target = state.data;
  const unavailableReason = gene.openTargetsGeneIdStatus === 'ambiguous'
    ? 'Conflicting gene identifiers. Open Targets lookup is unavailable.'
    : 'No exact Ensembl gene ID is available for this record.';
  const associations = target?.associatedDiseases;
  const rows = associations?.rows || [];
  return (
    <Card size="small" title="OpenTargets evidence" extra={<Tag color={state.status === 'live' ? 'green' : state.status === 'unavailable' ? 'red' : 'default'}>{state.status === 'idle' ? 'not loaded' : state.status}</Tag>}>
      <Paragraph type="secondary">The gene filter uses the task’s saved release. Live associations describe evidence for this gene; SV classification requires separate evidence.</Paragraph>
      <Button disabled={!validId} icon={<LinkOutlined />} loading={state.status === 'loading'} onClick={load}>
        {state.status === 'live' ? 'Refresh OpenTargets evidence' : 'Load OpenTargets evidence'}
      </Button>
      {!validId && <Paragraph type="secondary">{unavailableReason}</Paragraph>}
      {state.status === 'unavailable' && <Alert style={{ marginTop: 12 }} type="warning" showIcon message="OpenTargets unavailable" description={state.error} />}
      {target && <div style={{ marginTop: 14 }}>
        <Descriptions size="small" column={1}>
          <Descriptions.Item label="Live lookup">{state.fetchedAt}</Descriptions.Item>
          <Descriptions.Item label="Matched Ensembl ID">{target.id}</Descriptions.Item>
          <Descriptions.Item label="Approved symbol">{target.approvedSymbol || gene.symbol}</Descriptions.Item>
          <Descriptions.Item label="Approved name">{target.approvedName || 'Not reported'}</Descriptions.Item>
          <Descriptions.Item label="Biotype">{target.biotype || 'Not reported'}</Descriptions.Item>
          <Descriptions.Item label="Disease associations">
            {Number.isInteger(associations?.count)
              ? `Showing ${rows.length.toLocaleString()} of ${associations.count.toLocaleString()}`
              : `${rows.length.toLocaleString()} shown`}
          </Descriptions.Item>
        </Descriptions>
        <Table size="small" rowKey={(row: any) => row.disease.id} pagination={false} dataSource={rows} columns={[
          { title: 'Disease / phenotype', render: (_: unknown, row: any) => row.disease.name },
          { title: 'Association score', dataIndex: 'score', render: (score: number) => score.toFixed(3) },
        ]} />
      </div>}
    </Card>
  );
}
function KnownSvDetailView({ value }: { value: KnownSvDetail }) {
  const coordinates = value.chrom && value.start != null && value.end != null ? `${value.chrom}:${formatNumber(value.start)}-${formatNumber(value.end)}` : 'Not reported';
  const attributes = Object.entries(value.attributes || {});
  return <Space direction="vertical" style={{ width: '100%' }}>
    <Descriptions bordered column={1} size="small">
      <Descriptions.Item label="Known SV ID"><Tag color="purple">{value.recordId || value.id}</Tag></Descriptions.Item>
      <Descriptions.Item label="Resource">{value.resource || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Release">{value.release || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Assembly">{value.assembly || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Coordinates">{coordinates}</Descriptions.Item>
      <Descriptions.Item label="Type">{value.type || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Clinical significance">{value.clinicalSignificance || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Review status">{value.reviewStatus || 'Not reported'}</Descriptions.Item>
      <Descriptions.Item label="Linked input records">{value.variantCount ?? value.variantIds?.length ?? 0}</Descriptions.Item>
      <Descriptions.Item label="Matched variants">{value.variantIds?.join(', ') || 'Not loaded'}{value.variantsTruncated && ` (showing first ${value.variantIds.length})`}</Descriptions.Item>
    </Descriptions>
    <Card size="small" title="Original resource attributes">{attributes.length ? attributes.map(([key, item]) => <div className="sdfa-attribute-row" key={key}><Text type="secondary">{key}</Text><Text code>{typeof item === 'string' ? item : JSON.stringify(item)}</Text></div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No additional attributes were returned by the resource." />}</Card>
    <Space wrap>{(value.externalLinks || []).map((link) => <Button key={link} type="link" icon={<LinkOutlined />} href={link} target="_blank">Open official record</Button>)}</Space>
  </Space>;
}
