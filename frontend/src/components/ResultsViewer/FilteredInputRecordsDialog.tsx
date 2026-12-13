import { useEffect, useState } from 'react';
import { Alert, Button, Modal, Table } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { taskService } from '../../services/taskService';
import type { FilteredVcfRecord } from '../../types';

export type FilteredInputReason = 'length' | 'invalid_interval';

const columns: ColumnsType<FilteredVcfRecord> = [
  { title: 'CHROM', dataIndex: 'chrom', key: 'chrom' },
  { title: 'POS', dataIndex: 'pos', key: 'pos' },
  { title: 'ID', dataIndex: 'id', key: 'id' },
  { title: 'REF', dataIndex: 'ref', key: 'ref' },
  { title: 'ALT', dataIndex: 'alt', key: 'alt', render: (value?: string) => value ?? 'Not recorded' },
];

export default function FilteredInputRecordsDialog({ taskId, reason, onClose }: {
  taskId: string;
  reason: FilteredInputReason | null;
  onClose: () => void;
}) {
  const title = reason === 'length'
    ? 'VCF records excluded by SV length'
    : 'VCF records excluded for invalid intervals';
  return <Modal title={title} open={reason !== null} onCancel={onClose} footer={null} width="min(900px, 96vw)">
    {reason && <FilteredRecordsTable key={`${taskId}:${reason}`} taskId={taskId} reason={reason} />}
  </Modal>;
}

function FilteredRecordsTable({ taskId, reason }: { taskId: string; reason: FilteredInputReason }) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [reload, setReload] = useState(0);
  const [rows, setRows] = useState<FilteredVcfRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    taskService.getFilteredInputRecords(taskId, reason, page, pageSize, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setRows(result.items);
        setTotal(result.total);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Filtered VCF records are unavailable.');
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [taskId, reason, page, pageSize, reload]);

  return <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 12 }}>
      {error && <Alert type="error" showIcon message="Filtered records could not be loaded" description={error} />}
      <Table<FilteredVcfRecord>
        rowKey={(_, index) => `${page}-${index}`}
        size="small"
        tableLayout="auto"
        style={{ whiteSpace: 'nowrap' }}
        columns={columns}
        dataSource={rows}
        loading={loading}
        scroll={{ x: 'max-content', y: 'min(48vh, 420px)' }}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          pageSizeOptions: ['25', '50', '100'],
          showTotal: (count) => `${count.toLocaleString()} records`,
          onChange: (nextPage, nextSize) => {
            setPage(nextSize !== pageSize ? 1 : nextPage);
            setPageSize(nextSize);
          },
        }}
        locale={{ emptyText: error ? 'Records unavailable' : 'No filtered records' }}
      />
      {error && <Button type="link" onClick={() => setReload((value) => value + 1)}>Retry</Button>}
  </div>;
}
