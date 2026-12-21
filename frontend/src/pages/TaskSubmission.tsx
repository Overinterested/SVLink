import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Col, Collapse, Row, Select, Space, Spin, Steps, Tag, Typography, Upload, message } from 'antd';
import { ArrowRightOutlined, CheckCircleOutlined, InboxOutlined, FileTextOutlined, ClearOutlined, ReloadOutlined } from '@ant-design/icons';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { taskService } from '../services/taskService';
import type { AnnotationResource, UploadedFile } from '../types';
import KnownSvFilterForm, { DEFAULT_KNOWN_SV_FILTERS, knownSvFilterError } from '../components/TaskSubmission/KnownSvFilterForm';
import { ENABLE_GWAS } from '../utils/features';
import { groupAnnotationResources, INPUT_ASSEMBLIES, reconcileResourceSelection, resourceMatchesAssembly, resourceNotice, resourceSourceLabel, resourceVersionLabel } from '../utils/annotationResources';
import { DEFAULT_SVLINK_CONFIG, getSystemConfig, type SvlinkPublicConfig } from '../services/systemConfigService';
import { formatLimitBytes, formatLimitLength } from '../utils/limitFormatting';
import ResourceLicense, { publicUrl } from '../components/ResourceLicense';

const { Title, Paragraph, Text } = Typography;

export default function TaskSubmission() {
  const { type } = useParams<{ type?: string }>();
  const navigate = useNavigate();
  const mode = type === 'annotate' ? 'annotate' : null;
  const [files, setFiles] = useState<UploadedFile[]>([]);
  const [resources, setResources] = useState<string[]>([]);
  const [assembly, setAssembly] = useState<string>('GRCh38');
  const [catalog, setCatalog] = useState<AnnotationResource[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [catalogReload, setCatalogReload] = useState(0);
  const catalogInitialized = useRef(false);
  const [knownSvFilters, setKnownSvFilters] = useState(DEFAULT_KNOWN_SV_FILTERS);
  const [busy, setBusy] = useState(false);
  const [limits, setLimits] = useState<SvlinkPublicConfig>(DEFAULT_SVLINK_CONFIG);
  const matchFilterError = knownSvFilterError(knownSvFilters);
  const availableResources = catalog.filter((item) => item.available && resourceMatchesAssembly(item, assembly));
  const resourceGroups = groupAnnotationResources(catalog.filter((item) => resourceMatchesAssembly(item, assembly)));
  useEffect(() => {
    if (mode !== 'annotate') { setCatalogLoading(false); return; }
    const controller = new AbortController();
    setCatalogLoading(true); setCatalogError('');
    taskService.getAnnotationResources(controller.signal).then((items) => {
      if (controller.signal.aborted) return;
      setCatalog(items);
      const initial = !catalogInitialized.current;
      catalogInitialized.current = true;
      setResources((selected) => reconcileResourceSelection(items, selected, initial, assembly));
    }).catch((error) => { if (!controller.signal.aborted) setCatalogError(error instanceof Error ? error.message : 'Annotation resources are unavailable.'); }).finally(() => { if (!controller.signal.aborted) setCatalogLoading(false); });
    return () => controller.abort();
  }, [mode, catalogReload, assembly]);
  useEffect(() => { void getSystemConfig().then(setLimits); }, []);

  if (!mode) return <div className="sdfa-page sdfa-submit-choice"><div className="sdfa-eyebrow">START AN ANALYSIS</div><Title level={2}>Inspect structural variant evidence</Title><Paragraph type="secondary">Annotation preserves input coordinates and resource records, and produces browser and offline reports.</Paragraph><Row gutter={[18, 18]}><Col xs={24} md={ENABLE_GWAS ? 12 : 24}><Card className="sdfa-choice-card annotation" hoverable onClick={() => navigate('/submit/annotate')}><Tag color="green">ANNOTATION</Tag><Title level={3}>Where are my SVs, and what overlaps them?</Title><Paragraph>Annotate SV VCF or BED against genes, cytobands and known SV resources. Open evidence one record at a time.</Paragraph><div className="sdfa-choice-footer"><span><CheckCircleOutlined /> Gene and ClinVar evidence</span><Button type="primary">Start annotation <ArrowRightOutlined /></Button></div></Card></Col>{ENABLE_GWAS && <Col xs={24} md={12}><Card className="sdfa-choice-card gwas" hoverable onClick={() => navigate('/submit/gwas')}><Tag color="purple">POPULATION GWAS</Tag><Title level={3}>Which filtered SVs are ready for association?</Title><Paragraph>Filter calls at genotype and SV level, optionally add pedigree data, then inspect retained variants, de novo candidates and association output.</Paragraph><div className="sdfa-choice-footer"><span><CheckCircleOutlined /> Filter audit and QQ plot</span><Button type="primary">Start GWAS <ArrowRightOutlined /></Button></div></Card></Col>}</Row></div>;

  const accepts = ['.vcf', '.vcf.gz', '.vcf.bgz', '.bed'];
  const uploadProps = { accept: accepts.join(','), multiple: false, fileList: files.map((file) => ({ uid: file.fileId, name: file.fileName, status: 'done' as const })), beforeUpload: async (file: File) => {
    const lower = file.name.toLowerCase();
    const valid = accepts.some((suffix) => lower.endsWith(suffix));
    if (!valid) { message.error(`Unsupported format. Please choose ${accepts.join(', ')}`); return Upload.LIST_IGNORE; }
    setBusy(true); try { const uploaded = await taskService.uploadFile(file); setFiles([uploaded]); return false; } catch (error) { message.error(error instanceof Error ? error.message : `Upload failed: ${file.name}`); return Upload.LIST_IGNORE; } finally { setBusy(false); }
  }, onRemove: () => setFiles([]) };
  const submit = async () => {
    if (!files.length) { message.warning('Choose an input file first.'); return; }
    if (mode === 'annotate' && (catalogLoading || catalogError || !resources.length || resources.some((id) => !availableResources.some((item) => item.id === id)))) { message.warning(`Choose at least one available ${assembly} annotation resource.`); return; }
    if (mode === 'annotate' && matchFilterError) { message.warning(matchFilterError); return; }
    setBusy(true);
    try {
      const parameters: Record<string, unknown> = { annotation_resources: resources, assembly, known_sv_filters: knownSvFilters };
      const response = await taskService.submitAnnotateTask({ inputFileIds: [files[0].fileId], parameters });
      navigate(`/monitor/${response.taskId}`);
    } catch (error) { message.error(error instanceof Error ? error.message : 'Task submission failed.'); } finally { setBusy(false); }
  };
  const runExample = async () => {
    setBusy(true);
    try { const response = await taskService.submitExample('annotate'); navigate(`/monitor/${response.taskId}`); }
    catch (error) { message.error(error instanceof Error ? error.message : 'Example task failed.'); }
    finally { setBusy(false); }
  };

  const selectAllResources = () => setResources(availableResources.map((item) => item.id));
  const clearResources = () => setResources([]);
  const canRun = files.length > 0 && !catalogLoading && !catalogError && resources.length > 0 && resources.every((id) => availableResources.some((item) => item.id === id)) && !matchFilterError;
  const currentStep = canRun ? 2 : files.length > 0 ? 1 : 0;
  return <div className="sdfa-page"><div className="sdfa-submit-head"><div><div className="sdfa-eyebrow">ANNOTATION WORKFLOW</div><Title level={2}>Annotate structural variants</Title></div></div>
    <Steps className="sdfa-submit-steps" current={currentStep} items={[{ title: 'Choose input', description: 'SV VCF / BED' }, { title: 'Select evidence', description: 'Resources and filters' }, { title: 'Run analysis', description: canRun ? 'Ready to submit' : 'Complete required fields' }]} />
    <Card className="sdfa-submit-card"><Upload.Dragger {...uploadProps} disabled={busy}><p className="ant-upload-drag-icon"><InboxOutlined /></p><p className="ant-upload-text">Drop an SV VCF or BED file here</p><p className="ant-upload-hint">Accepted: {accepts.join(', ')}</p></Upload.Dragger>
      <aside className="sdfa-input-notes" aria-label="Annotation input limits"><p>* To limit memory use: ① files must be smaller than {formatLimitBytes(limits.maxUploadBytes, 'decimal')}; ② only the first {limits.maxInputRecords % 1000 === 0 ? `${limits.maxInputRecords / 1000}k` : limits.maxInputRecords.toLocaleString('en-US')} SVs are considered; ③ SVs longer than {formatLimitLength(limits.maxSvLengthBp)} are excluded.</p><p>* These limits can be changed by the local deployment administrator.</p></aside>
      {files[0]?.recordCount != null && <Alert type={files[0].recordCount > limits.maxInputRecords ? 'warning' : 'info'} showIcon message={`${files[0].recordCount.toLocaleString()} input records validated`} description={`The first ${Math.min(files[0].recordCount, limits.maxInputRecords).toLocaleString()} records will be checked; SVs longer than ${formatLimitLength(limits.maxSvLengthBp)} will be removed before annotation.`} style={{ marginTop: 12 }} />}
      {files.length > 0 && <div className="sdfa-file-confirm"><FileTextOutlined /><div><strong>{files[0].fileName}</strong><span>Uploaded and ready for analysis</span></div><Button type="text" danger icon={<ClearOutlined />} onClick={() => setFiles([])}>Remove</Button></div>}
      {mode === 'annotate' ? <><h3 className="sdfa-submit-section-title">Input assembly</h3><Select aria-label="Input assembly" value={assembly} disabled={busy} style={{ minWidth: 220 }} options={INPUT_ASSEMBLIES.map((value) => ({ value, label: value }))} onChange={(value) => { catalogInitialized.current = false; setAssembly(value); setResources(reconcileResourceSelection(catalog, [], true, value)); }} /><Paragraph type="secondary">Input coordinates must match the selected assembly.</Paragraph><h3 className="sdfa-submit-section-title">Annotation Resources</h3><div className="sdfa-resource-actions"><Text type="secondary" aria-live="polite">{resources.length} of {availableResources.length} resources selected for {assembly}</Text><Space wrap><Button size="small" icon={<ReloadOutlined />} loading={catalogLoading} disabled={busy} onClick={() => setCatalogReload((value) => value + 1)}>Refresh resources</Button><Button size="small" disabled={catalogLoading || !!catalogError} onClick={selectAllResources}>Select all available</Button><Button size="small" onClick={clearResources}>Clear</Button></Space></div>
      {catalogLoading && <Spin />}{catalogError && <Alert type="error" showIcon message="Resource catalog unavailable" description={catalogError} action={<Button onClick={() => setCatalogReload((value) => value + 1)}>Retry</Button>} />}
      <Paragraph type="secondary"><Link to="/help#help-resources">Sources, licenses and downloads</Link> · <Link to="/help#help-licenses">Software licenses</Link></Paragraph>
      <Collapse className="sdfa-resource-groups" items={resourceGroups.map((group) => ({
        key: group.key, label: group.label,
        extra: <Text type="secondary">{group.resources.filter((item) => resources.includes(item.id)).length} / {group.resources.filter((item) => item.available).length} selected</Text>,
        children: <Checkbox.Group value={resources.filter((id) => group.resources.some((item) => item.id === id))}
            onChange={(value) => setResources((selected) => [...selected.filter((id) => !group.resources.some((item) => item.id === id)), ...(value as string[]).filter((id) => availableResources.some((item) => item.id === id))])}>
            <Row gutter={[12, 12]}>{group.resources.map((item) => {
              const source = publicUrl(item.sourceUrl);
              const sourceLabel = resourceSourceLabel(item);
              return (
              <Col xs={24} md={12} key={item.id}>
                <div className={`sdfa-resource-option ${resources.includes(item.id) ? 'selected' : ''}`}>
                  <Checkbox value={item.id} disabled={!item.available}>
                    <strong>{item.label}</strong>
                  </Checkbox>
                  <small>{resourceVersionLabel(item)} · {item.assembly}</small>
                  {source && <small><a href={source} target="_blank" rel="noopener noreferrer" aria-label={`${item.label}: ${sourceLabel}`}>{sourceLabel}</a></small>}
                  <small>Data use: <ResourceLicense resource={item} /></small>
                  {!item.available && <small role="note">Unavailable: {resourceNotice(item.unavailableReason || 'Resource file is not available')}</small>}
                </div>
              </Col>
            ); })}</Row>
          </Checkbox.Group>,
      }))} />
      {!catalogLoading && !catalogError && availableResources.length === 0 && <Alert type="warning" showIcon message={`No annotation resources are available for ${assembly} in this deployment.`} />}
      <h3 className="sdfa-submit-section-title">Known-SV annotation filtration</h3><KnownSvFilterForm value={knownSvFilters} onChange={setKnownSvFilters} />{matchFilterError && <Alert type="error" showIcon message={matchFilterError} style={{ marginTop: 12 }} />}</> : <Alert type="info" showIcon message="GWAS is disabled in this release" description="Submit SV VCF or BED through the Annotation workflow. FORMAT and sample columns are discarded; FAM/PED inputs are not accepted." />}
      <div className="sdfa-submit-actions"><Space wrap><Button type="primary" size="large" icon={<ArrowRightOutlined />} loading={busy} disabled={!canRun} onClick={submit}>{mode === 'annotate' ? 'Submit annotation task' : 'Submit GWAS task'}</Button><Button size="large" onClick={() => navigate('/help#help-examples')}>View worked examples</Button><Button size="large" loading={busy} onClick={runExample}>Run GRCh38 example</Button><a href={`${import.meta.env.BASE_URL}help/annotation-example.vcf`} download>Download example VCF · 2,000 SVs</a></Space><Text type="secondary">Keep your Task ID to monitor, view and download results. Results expire after {limits.retentionDays} {limits.retentionDays === 1 ? 'day' : 'days'}.</Text></div>
    </Card></div>;
}
