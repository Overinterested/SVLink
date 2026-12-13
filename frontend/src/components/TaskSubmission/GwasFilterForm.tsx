import { Alert, Button, Card, Checkbox, Divider, InputNumber, Select, Space, Switch, Tag, Typography } from 'antd';
import { ClearOutlined, ExperimentOutlined, InfoCircleOutlined } from '@ant-design/icons';

const { Text } = Typography;

export interface GwasFilterValues {
  min_sv_length?: number;
  max_sv_length?: number;
  min_af?: number;
  max_af?: number;
  min_qual?: number;
  min_carriers?: number;
  max_carriers?: number;
  max_missing_rate?: number;
  min_gq?: number;
  min_dp?: number;
  min_allele_balance?: number;
  pass_only?: boolean;
  sv_types?: string[];
  contigs?: string[];
  min_genotype_quality?: number;
  require_alt_allele?: boolean;
  max_allele_balance_deviation?: number;
  association?: boolean;
  phenotype_column?: number;
  phenotype_type?: 'binary' | 'multiclass' | 'quantitative';
  threads?: number;
}

interface Props {
  value: GwasFilterValues;
  onChange: (value: GwasFilterValues) => void;
}

const svTypes = ['DEL', 'DUP', 'INV', 'INS', 'BND', 'CNV'];
const commonContigs = ['chr1', 'chr2', 'chr3', 'chr4', 'chr5', 'chr6', 'chr7', 'chr8', 'chr9', 'chr10', 'chr11', 'chr12', 'chr13', 'chr14', 'chr15', 'chr16', 'chr17', 'chr18', 'chr19', 'chr20', 'chr21', 'chr22', 'chrX', 'chrY'];

export default function GwasFilterForm({ value, onChange }: Props) {
  const set = (key: keyof GwasFilterValues, next: unknown) => onChange({ ...value, [key]: next == null ? undefined : next });
  const reset = () => onChange({});
  const applyPreset = (preset: 'discovery' | 'strict') => onChange(preset === 'strict' ? {
    min_gq: 20, min_dp: 10, min_allele_balance: 0.2, max_missing_rate: 0.1, min_carriers: 2,
    min_sv_length: 50, max_sv_length: 1000000, min_af: 0.01, max_af: 0.5, min_qual: 30, pass_only: true,
  } : { min_gq: 10, min_dp: 5, max_missing_rate: 0.25, min_sv_length: 30 });
  const activeCount = Object.values(value).filter((item) => Array.isArray(item) ? item.length > 0 : item !== undefined && item !== false).length;
  return <div className="gwas-filter-shell">
    <div className="filter-toolbar">
      <div><Text strong>Filtering strategy</Text><Text type="secondary">Start with a preset, then tune individual thresholds.</Text></div>
      <Space wrap>
        <Button size="small" icon={<ExperimentOutlined />} onClick={() => applyPreset('discovery')}>Discovery preset</Button>
        <Button size="small" onClick={() => applyPreset('strict')}>Strict QC preset</Button>
        <Button size="small" icon={<ClearOutlined />} onClick={reset}>Reset</Button>
        <Tag color={activeCount ? 'blue' : 'default'}>{activeCount} active filters</Tag>
      </Space>
    </div>
    <Alert type="info" showIcon icon={<InfoCircleOutlined />} message="Filters are recorded with the task" description="Genotype-level filters are applied per sample call; SV-level filters are applied once per variant. The report will show how many records each rule removed." />
    <div className="gwas-filter-grid">
    <Card className="gwas-filter-card" title="Genotype-Level Filtration" extra={<Tag color="green">per sample</Tag>}>
      <Text type="secondary">These filters evaluate FORMAT fields for each sample genotype.</Text>
      <Divider />
      <div className="filter-field-grid">
        <label>Minimum GQ <InputNumber placeholder="No minimum" value={value.min_gq} onChange={(v) => set('min_gq', v ?? undefined)} /></label>
        <label>Minimum DP <InputNumber placeholder="No minimum" value={value.min_dp} onChange={(v) => set('min_dp', v ?? undefined)} /></label>
        <label>Minimum allele balance <InputNumber max={1} step={0.05} placeholder="No minimum" value={value.min_allele_balance} onChange={(v) => set('min_allele_balance', v ?? undefined)} /><small>Useful for excluding allelic imbalance.</small></label>
        <label>Maximum balance deviation <InputNumber max={0.5} step={0.05} placeholder="No maximum" value={value.max_allele_balance_deviation} onChange={(v) => set('max_allele_balance_deviation', v ?? undefined)} /><small>Distance from the expected 0.5 allele balance.</small></label>
        <label>Maximum missing genotype rate <InputNumber max={1} step={0.05} placeholder="No maximum" value={value.max_missing_rate} onChange={(v) => set('max_missing_rate', v ?? undefined)} /></label>
        <label>Minimum carrier count <InputNumber placeholder="No minimum" value={value.min_carriers} onChange={(v) => set('min_carriers', v ?? undefined)} /></label>
        <label>Maximum carrier count <InputNumber placeholder="No maximum" value={value.max_carriers} onChange={(v) => set('max_carriers', v ?? undefined)} /></label>
        <label>Minimum genotype quality (strict) <InputNumber placeholder="No minimum" value={value.min_genotype_quality} onChange={(v) => set('min_genotype_quality', v ?? undefined)} /></label>
        <label className="filter-switch">Require an alternate allele <Switch checked={value.require_alt_allele} onChange={(v) => set('require_alt_allele', v)} /></label>
      </div>
    </Card>
      <Card className="gwas-filter-card" title="SV-Level Filtration" extra={<Tag color="purple">per variant</Tag>}>
      <Text type="secondary">These filters evaluate the SV record, INFO fields and caller-level quality.</Text>
      <Divider />
      <div className="filter-field-grid">
        <label>Minimum SV length <InputNumber placeholder="No minimum" value={value.min_sv_length} onChange={(v) => set('min_sv_length', v ?? undefined)} /></label>
        <label>Maximum SV length <InputNumber placeholder="No maximum" value={value.max_sv_length} onChange={(v) => set('max_sv_length', v ?? undefined)} /></label>
        <label>Minimum AF <InputNumber max={1} step={0.01} placeholder="No minimum" value={value.min_af} onChange={(v) => set('min_af', v ?? undefined)} /></label>
        <label>Maximum AF <InputNumber max={1} step={0.01} placeholder="No maximum" value={value.max_af} onChange={(v) => set('max_af', v ?? undefined)} /><small>Set 0.5 to focus on rare variation.</small></label>
        <label>Minimum QUAL <InputNumber placeholder="No minimum" value={value.min_qual} onChange={(v) => set('min_qual', v ?? undefined)} /></label>
        <label className="filter-switch">PASS filter only <Switch checked={value.pass_only} onChange={(v) => set('pass_only', v)} /></label>
      </div>
      <Divider orientation="left">Allowed SV types</Divider>
      <Checkbox.Group options={svTypes} value={value.sv_types} onChange={(v) => set('sv_types', v)} />
      <Divider orientation="left">Allowed contigs</Divider>
      <Select mode="multiple" allowClear maxTagCount="responsive" placeholder="All contigs" value={value.contigs} options={commonContigs.map((contig) => ({ label: contig, value: contig }))} onChange={(v) => set('contigs', v)} style={{ width: '100%' }} />
    </Card>
    </div>
    <Card className="gwas-filter-card gwas-association-card" title="Association scan" extra={<Tag color="gold">requires PED/FAM</Tag>}>
      <Text type="secondary">Filtering is always available. Enable the association scan only when the uploaded PED/FAM file contains a phenotype column.</Text>
      <Divider />
      <div className="filter-field-grid">
        <label className="filter-switch">Run association scan <Switch checked={value.association} onChange={(v) => set('association', v)} /></label>
        <label>Phenotype column (1-based) <InputNumber min={1} placeholder="e.g. 6" value={value.phenotype_column} onChange={(v) => set('phenotype_column', v ?? undefined)} /><small>Standard PED phenotype is often column 6.</small></label>
        <label>Phenotype type <Select allowClear placeholder="Choose type" value={value.phenotype_type} options={[{ label: 'Binary', value: 'binary' }, { label: 'Multiclass', value: 'multiclass' }, { label: 'Quantitative', value: 'quantitative' }]} onChange={(v) => set('phenotype_type', v)} /></label>
        <label>Calculation threads <InputNumber min={1} max={32} value={value.threads ?? 4} onChange={(v) => set('threads', v ?? 4)} /><small>Parallelizes per-SV statistics; default 4.</small></label>
      </div>
      {value.association && <Alert style={{ marginTop: 12 }} type="warning" showIcon message="Association scan needs all three settings" description="Upload a PED/FAM file and provide a valid 1-based phenotype column and phenotype type. Without them, the task remains a filtering-only report." />}
    </Card>
    <div className="filter-summary-strip"><Text type="secondary">Current rules</Text><span>{activeCount ? Object.entries(value).map(([key, item]) => `${key.replace(/_/g, ' ')}: ${Array.isArray(item) ? item.join(', ') : String(item)}`).join(' · ') : 'No additional filtering; the original caller FILTER is retained.'}</span></div>
  </div>;
}
