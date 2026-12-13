import { Alert, Button, Typography } from 'antd';
import { useState } from 'react';
import FilteredInputRecordsDialog from './FilteredInputRecordsDialog';
import type { FilteredInputReason } from './FilteredInputRecordsDialog';

const { Text } = Typography;

type InputFiltering = {
  originalRecords?: number;
  consideredRecords?: number;
  annotatedRecords?: number;
  removedByLength?: number;
  removedByInvalidInterval?: number;
  skippedByRecordLimit?: number;
  maxSvLengthBp?: number;
  lastIncludedSvId?: string;
  filteredVcfRecordsAvailable?: boolean;
};

function count(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toLocaleString() : 'Not reported';
}

function fromWarning(value?: string): InputFiltering | undefined {
  if (!value) return undefined;
  const match = value.match(/Input contained ([\d,]+) SV records\. Selected the first ([\d,]+); removed ([\d,]+) with length > ([\d,]+) bp;(?: removed ([\d,]+) with invalid intervals;)? annotated ([\d,]+)\. Last included SV ID: (.+)$/);
  if (!match) return undefined;
  const number = (item: string) => Number(item.replace(/,/g, ''));
  return {
    originalRecords: number(match[1]),
    consideredRecords: number(match[2]),
    removedByLength: number(match[3]),
    maxSvLengthBp: number(match[4]),
    removedByInvalidInterval: match[5] === undefined ? undefined : number(match[5]),
    annotatedRecords: number(match[6]),
    lastIncludedSvId: match[7],
    skippedByRecordLimit: Math.max(0, number(match[1]) - number(match[2])),
  };
}

export default function InputSummary({ taskId, inputFiltering, warningMessage, style }: {
  taskId?: string;
  inputFiltering?: InputFiltering;
  warningMessage?: string;
  style?: React.CSSProperties;
}) {
  const [reason, setReason] = useState<FilteredInputReason | null>(null);
  const summary = inputFiltering || fromWarning(warningMessage);
  if (!summary && !warningMessage) return null;
  if (!summary) return <Alert type="info" showIcon message="Input Summary" description={warningMessage} style={style} />;
  const skipped = summary.skippedByRecordLimit || 0;
  const max = summary.maxSvLengthBp;
  const lengthLimit = max && max % 1_000_000 === 0 ? count(max / 1_000_000) + 'M' : count(max);
  const canOpenFilteredRecords = Boolean(taskId && summary.filteredVcfRecordsAvailable);
  const lengthCount = summary.removedByLength || 0;
  const lengthLabel = `${count(lengthCount)} with length > ${lengthLimit} bp`;
  const invalidCount = summary.removedByInvalidInterval || 0;
  return <>
    <Alert type="info" showIcon message="Input Summary" description={<div className="sdfa-input-summary-grid">
    <div><Text type="secondary">Input SV Records</Text><strong>{count(summary.originalRecords)}</strong><Text type="secondary">Analysis SV Records: {count(summary.annotatedRecords)}</Text></div>
    <div>
      <Text type="secondary">Filter SV Records</Text>
      {canOpenFilteredRecords && lengthCount > 0
        ? <Button type="link" size="small" className="sdfa-input-summary-filter-link" onClick={() => setReason('length')}>{lengthLabel}</Button>
        : <strong>{lengthLabel}</strong>}
      {summary.removedByInvalidInterval !== undefined && (canOpenFilteredRecords && invalidCount > 0
        ? <Button type="link" size="small" className="sdfa-input-summary-filter-link" onClick={() => setReason('invalid_interval')}>Invalid Interval Count: {count(invalidCount)}</Button>
        : <Text type="secondary">Invalid Interval Count: {count(invalidCount)}</Text>)}
      {skipped > 0 && <Text type="secondary">Outside the first {count(summary.consideredRecords)} records: {count(skipped)}</Text>}
    </div>
    <div><Text type="secondary">Last included SV ID</Text><strong className="sdfa-input-summary-id">{summary.lastIncludedSvId || 'Not reported'}</strong></div>
  </div>} style={style} />
    {taskId && <FilteredInputRecordsDialog taskId={taskId} reason={reason} onClose={() => setReason(null)} />}
  </>;
}
