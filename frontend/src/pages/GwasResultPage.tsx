import { useEffect, useState } from 'react';
import { Alert, Card, Col, Descriptions, Empty, Row, Spin, Statistic, Table, Tag, Tabs, Typography } from 'antd';
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useParams } from 'react-router-dom';
import { taskService } from '../services/taskService';
import type { ResultOverview } from '../types';

const { Title, Paragraph, Text } = Typography;
const COLORS = ['#7d9bb5', '#9fcfc3', '#c9b9dc', '#efc4b6', '#e8d99a', '#a7c5df'];
function chartData(values: Record<string, number> | undefined) { return Object.entries(values || {}).map(([name, value]) => ({ name, value })); }
function fmt(value: unknown) { return Number(value || 0).toLocaleString(); }

export default function GwasResultPage() {
  const { taskId } = useParams<{ taskId: string }>();
  const [overview, setOverview] = useState<ResultOverview | null>(null);
  const [gwas, setGwas] = useState<any>(null);
  const [filtering, setFiltering] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!taskId) return;
    setLoading(true);
    Promise.all([taskService.getOverview(taskId), taskService.getGwas(taskId), taskService.getFiltering(taskId)])
      .then(([o, g, f]) => { setOverview(o); setGwas(g); setFiltering(f); })
      .catch((reason) => setError(reason instanceof Error ? reason.message : 'GWAS output is not available.'))
      .finally(() => setLoading(false));
  }, [taskId]);
  if (loading) return <div className="sdfa-page"><Spin /> <span style={{ marginLeft: 8 }}>Reading the GWAS result contract...</span></div>;
  if (error || !overview || !gwas) return <div className="sdfa-page"><Alert type="error" showIcon message="GWAS output is not available" description={error || 'The task may still be running, or its result index has not been generated yet.'} /></div>;

  const reasons = Object.entries(filtering?.reasons || {}).map(([name, value]) => ({ name, value: Number(value) }));
  const parameters = Object.entries(filtering?.parameters || {}).map(([name, value]) => ({ name, value: String(value) }));
  const denovo = gwas.deNovoCandidates || [];
  const hits = gwas.significantVariants || [];
  const qqPoints = (gwas.qq || gwas.qqPlot || []).map((point: any, index: number) => ({ index: index + 1, expected: Number(point.expected ?? point.x ?? 0), observed: Number(point.observed ?? point.y ?? 0) }));
  const retained = filtering?.retainedVariants ?? overview.variantCount;
  const removed = filtering?.removedVariants ?? 0;
  const filterRate = filtering?.inputVariants ? Math.round((removed / filtering.inputVariants) * 100) : 0;

  return <div className="sdfa-page">
    <div className="sdfa-eyebrow">POPULATION SV GWAS · {overview.genomeBuild}</div>
    <div className="sdfa-result-heading"><div><Title level={2} style={{ margin: '4px 0' }}>Population SV GWAS workspace</Title><Paragraph type="secondary" style={{ marginBottom: 0 }}>Read the filtered dataset first. Association statistics are intentionally separated from quality control so a missing phenotype or engine never looks like a null finding.</Paragraph></div><Tag color={gwas.status === 'FILTERED_DATASET_READY' ? 'blue' : 'green'}>{gwas.status || 'RESULT'}</Tag></div>
    <Alert type={gwas.status === 'FILTERED_DATASET_READY' ? 'info' : 'success'} showIcon message={gwas.message || 'Filtering completed.'} description={filtering?.inputVariants ? `${fmt(retained)} of ${fmt(filtering.inputVariants)} SVs were retained (${100 - filterRate}%).` : undefined} style={{ marginBottom: 16 }} />
    {gwas.associationRequested && <Card size="small" title="Association design" style={{ marginBottom: 16 }}><Descriptions size="small" column={{ xs: 1, sm: 2, lg: 4 }}><Descriptions.Item label="Phenotype type">{gwas.phenotypeType || 'Not reported'}</Descriptions.Item><Descriptions.Item label="Phenotype column">{gwas.phenotypeColumn ?? 'Not reported'}</Descriptions.Item><Descriptions.Item label="Threads">{gwas.threads ?? 'Not reported'}</Descriptions.Item><Descriptions.Item label="Tested SVs">{fmt(gwas.testedVariants)}</Descriptions.Item></Descriptions></Card>}
    <Row gutter={[12, 12]}><Col xs={12} lg={6}><Card><Statistic title="Input SVs" value={filtering?.inputVariants ?? overview.variantCount} /></Card></Col><Col xs={12} lg={6}><Card><Statistic title="Retained SVs" value={retained} valueStyle={{ color: '#3f6d64' }} /></Card></Col><Col xs={12} lg={6}><Card><Statistic title="Removed SVs" value={removed} valueStyle={{ color: '#a56b83' }} /></Card></Col><Col xs={12} lg={6}><Card><Statistic title="de novo SV" value={denovo.length} /></Card></Col></Row>
    <Tabs defaultActiveKey="summary" style={{ marginTop: 20 }} items={[
      { key: 'summary', label: 'SV Summary', children: <><div className="sdfa-insight-grid"><Card><Text type="secondary">Most common SV type</Text><strong>{topEntry(overview.svTypeCounts)?.[0] || 'Not reported'}</strong><span>{fmt(topEntry(overview.svTypeCounts)?.[1])} records</span></Card><Card><Text type="secondary">Highest-density contig</Text><strong>{topEntry(overview.chromosomeCounts)?.[0] || 'Not reported'}</strong><span>{fmt(topEntry(overview.chromosomeCounts)?.[1])} records</span></Card><Card><Text type="secondary">Filter removal</Text><strong>{filterRate}%</strong><span>{fmt(removed)} records removed</span></Card></div><Row gutter={[16, 16]}><Col xs={24} lg={12}><Card title="Allele-frequency distribution" extra={<Text type="secondary">retained SVs</Text>}><Chart data={chartData(overview.alleleFrequencyBins)} color="#9fcfc3" /></Card></Col><Col xs={24} lg={12}><Card title="SV type counts"><PieChartPanel data={chartData(overview.svTypeCounts)} /></Card></Col><Col xs={24} lg={12}><Card title="Contig distribution"><Chart data={chartData(overview.chromosomeCounts)} color="#7d9bb5" horizontal /></Card></Col><Col xs={24} lg={12}><Card title="Filter removal counts">{reasons.length ? <Chart data={reasons} color="#d98c78" /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No filter-removal audit was returned." />}</Card></Col></Row><Row gutter={[16, 16]} style={{ marginTop: 16 }}><Col xs={24} lg={12}><Card title="Filter parameters">{parameters.length ? <Table size="small" rowKey="name" pagination={false} dataSource={parameters} columns={[{ title: 'Parameter', dataIndex: 'name' }, { title: 'Value', dataIndex: 'value' }]} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Default caller filters were used." />}</Card></Col><Col xs={24} lg={12}><Card title="Summary metrics"><Descriptions column={1} size="small"><Descriptions.Item label="Mean SV length">{fmt(overview.meanLength)} bp</Descriptions.Item><Descriptions.Item label="PASS / filtered">{fmt(overview.passCount)} / {fmt(overview.filteredCount)}</Descriptions.Item><Descriptions.Item label="AF bins">{fmt(Object.keys(overview.alleleFrequencyBins || {}).length)}</Descriptions.Item><Descriptions.Item label="Carrier bins">{fmt(Object.keys(overview.carrierBins || {}).length)}</Descriptions.Item></Descriptions></Card></Col></Row></> },
      { key: 'denovo', label: `de novo SV · ${denovo.length}`, children: <Card title="Family-level de novo candidates"><Alert type={gwas.deNovoStatus === 'PEDIGREE_REQUIRED' ? 'warning' : 'info'} showIcon message={gwas.deNovoStatus === 'PEDIGREE_REQUIRED' ? 'Pedigree data are required' : 'Candidate calls are not a clinical conclusion'} description="A de novo candidate means the child carries an event that was not observed in the supplied parental genotypes under the current rules. Review genotype quality and read-level evidence before interpretation." style={{ marginBottom: 16 }} />{denovo.length ? <Table rowKey={(row: any) => `${row.id}-${row.child}`} dataSource={denovo} columns={[{ title: 'SV', dataIndex: 'id' }, { title: 'Contig', dataIndex: 'chrom' }, { title: 'Position', dataIndex: 'start' }, { title: 'Child', dataIndex: 'child' }, { title: 'Father', dataIndex: 'father' }, { title: 'Mother', dataIndex: 'mother' }, { title: 'Evidence', dataIndex: 'evidence' }]} /> : <Empty description={gwas.deNovoStatus === 'PEDIGREE_REQUIRED' ? 'Upload a PED/FAM file to evaluate de novo candidates.' : 'No de novo candidates passed the current genotype rules.'} />}</Card> },
      { key: 'association', label: `GWAS Results · ${hits.length}`, children: <><Row gutter={[16, 16]}><Col xs={24} lg={12}><Card title="QQ plot" extra={<Tag color={qqPoints.length ? 'green' : 'default'}>{qqPoints.length ? `${qqPoints.length} points` : 'not available'}</Tag>}>{qqPoints.length ? <ResponsiveContainer width="100%" height={300}><LineChart data={qqPoints}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="expected" type="number" /><YAxis dataKey="observed" type="number" /><Tooltip /><Line type="monotone" dataKey="observed" stroke="#7d9bb5" dot={false} /><Line type="linear" dataKey="expected" stroke="#d98c78" dot={false} /></LineChart></ResponsiveContainer> : <Empty description="QQ points will appear after a phenotype-aware association engine is configured." />}</Card></Col><Col xs={24} lg={12}><Card title="Significant SVs">{hits.length ? <Table rowKey="id" dataSource={hits} columns={[{ title: 'SV', dataIndex: 'id' }, { title: 'P value', dataIndex: 'pValue' }, { title: 'FDR', dataIndex: 'fdr' }]} /> : <Empty description="No association hits are available for this task." />}</Card></Col></Row><Card title="Association status" style={{ marginTop: 16 }}><Tag color="gold">{gwas.associationEngine || 'Not configured'}</Tag><Text type="secondary" style={{ marginLeft: 8 }}>{gwas.message || 'The filtered dataset is ready for an external association engine.'}</Text></Card></> },
    ]} />
  </div>;
}

function topEntry(values: Record<string, number> | undefined) { return Object.entries(values || {}).sort((a, b) => b[1] - a[1])[0]; }
function Chart({ data, color, horizontal = false }: { data: Array<{ name: string; value: number }>; color: string; horizontal?: boolean }) { return data.length ? <ResponsiveContainer width="100%" height={290}><BarChart data={data} layout={horizontal ? 'vertical' : 'horizontal'}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis type={horizontal ? 'number' : 'category'} dataKey={horizontal ? undefined : 'name'} tick={{ fontSize: 11 }} /><YAxis type={horizontal ? 'category' : 'number'} dataKey={horizontal ? 'name' : undefined} tick={{ fontSize: 11 }} /><Tooltip /><Bar dataKey="value" fill={color} radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No values were returned." />; }
function PieChartPanel({ data }: { data: Array<{ name: string; value: number }> }) { return data.length ? <ResponsiveContainer width="100%" height={290}><PieChart><Pie data={data} dataKey="value" nameKey="name" outerRadius={96} label>{data.map((entry, index) => <Cell key={entry.name} fill={COLORS[index % COLORS.length]} />)}</Pie><Tooltip /><Legend /></PieChart></ResponsiveContainer> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No SV type values were returned." />; }
