import { InputNumber, Switch, Typography } from 'antd';
import type { KnownSvFilters } from '../../types';
import './KnownSvFilterForm.css';

export const DEFAULT_KNOWN_SV_FILTERS: KnownSvFilters = { require_type_match: false, min_overlap_bp: 0, min_input_fraction: 0, min_reference_fraction: 0, min_reciprocal_overlap: 0 };

export function knownSvFilterError(value: KnownSvFilters): string {
  if (!Number.isSafeInteger(value.min_overlap_bp) || value.min_overlap_bp < 0) return 'Minimum overlap must be a non-negative whole number.';
  if ([value.min_input_fraction, value.min_reference_fraction, value.min_reciprocal_overlap].some((item) => !Number.isFinite(item) || item < 0 || item > 1)) return 'Overlap fractions must be between 0 and 1.';
  return '';
}

export default function KnownSvFilterForm({ value, onChange }: { value: KnownSvFilters; onChange: (value: KnownSvFilters) => void }) {
  const set = (key: keyof KnownSvFilters, next: number | boolean) => onChange({ ...value, [key]: next });
  return <div className="sdfa-known-sv-filters">
    <Typography.Paragraph type="secondary">These rules filter known-SV annotation matches.</Typography.Paragraph>
    <label className="sdfa-known-type-switch"><Switch checked={value.require_type_match} onChange={(next) => set('require_type_match', next)} /> Require matching SV type</label>
    <div className="sdfa-known-filter-grid">
      <label>Minimum overlap (bp)<InputNumber aria-label="Minimum known SV overlap in base pairs" min={0} precision={0} value={value.min_overlap_bp} onChange={(next) => set('min_overlap_bp', next ?? 0)} /></label>
      <label>Minimum input fraction<InputNumber aria-label="Minimum input overlap fraction" step={0.05} value={value.min_input_fraction} onChange={(next) => set('min_input_fraction', next ?? 0)} /></label>
      <label>Minimum reference fraction<InputNumber aria-label="Minimum reference overlap fraction" step={0.05} value={value.min_reference_fraction} onChange={(next) => set('min_reference_fraction', next ?? 0)} /></label>
      <label>Minimum reciprocal overlap<InputNumber aria-label="Minimum reciprocal overlap" step={0.05} value={value.min_reciprocal_overlap} onChange={(next) => set('min_reciprocal_overlap', next ?? 0)} /></label>
    </div>
  </div>;
}
