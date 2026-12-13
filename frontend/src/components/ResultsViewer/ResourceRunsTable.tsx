import { useEffect, useState } from 'react';
import { Alert, Button, Table, Tag, Typography } from 'antd';
import { taskService } from '../../services/taskService';
import type { ResourceRun } from '../../types';

export function resourceRunName(run: ResourceRun) { return run.resourceId || run.id || run.resource || ''; }
export function resourceRunSelected(run: ResourceRun) { return run.selected !== false && run.status.toUpperCase() !== 'NOT_SELECTED'; }
export function resourceRunCompleted(run: ResourceRun) { return ['COMPLETED', 'SUCCESS', 'SUCCEEDED', 'SUCCEEDED_ZERO_HITS'].includes(run.status.toUpperCase()); }

export default function ResourceRunsTable({ taskId, refreshKey }: { taskId?: string; refreshKey?: string | number }) {
  const [runs, setRuns] = useState<ResourceRun[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!taskId) return;
    const controller = new AbortController();
    setLoading(true); setError('');
    taskService.getResourceRuns(taskId, controller.signal).then((result) => {
      if (!controller.signal.aborted) setRuns(result.filter(resourceRunSelected));
    }).catch((reason) => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Resource run metadata is unavailable.');
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [taskId, refreshKey, retry]);
  return <div>
    {error && <Alert type="warning" showIcon message="Resource execution metadata unavailable" description={error} action={<Button size="small" onClick={() => setRetry((value) => value + 1)}>Retry</Button>} style={{ marginBottom: 12 }} />}
    <Table size="small" loading={loading} dataSource={runs} rowKey={(run, index) => `${resourceRunName(run)}-${index}`} pagination={false} scroll={{ x: 760 }} locale={{ emptyText: error ? 'Execution status could not be verified.' : 'No resource run metadata was recorded for this task.' }} columns={[
      { title: 'Resource', render: (_, run) => run.label || resourceRunName(run) },
      { title: 'Release / assembly', render: (_, run) => `${run.release || 'Not recorded'} / ${run.assembly || 'Not recorded'}` },
      { title: 'Run status', render: (_, run) => <Tag color={resourceRunCompleted(run) ? 'green' : ['FAILED', 'UNAVAILABLE', 'ERROR'].includes(run.status.toUpperCase()) ? 'red' : 'processing'}>{run.status.replace(/_/g, ' ')}</Tag> },
      { title: 'Annotation hits', render: (_, run) => { const count = run.retainedHitCount ?? run.hitCount ?? run.rawHitCount; return resourceRunCompleted(run) && count != null ? count.toLocaleString() : <Typography.Text type="secondary">Not assessed</Typography.Text>; } },
    ]} />
  </div>;
}
