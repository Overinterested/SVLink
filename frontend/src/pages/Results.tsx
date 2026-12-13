import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, Input, Space, Tag, Typography, message } from 'antd';
import { ArrowRightOutlined, ClockCircleOutlined, DownloadOutlined, SearchOutlined } from '@ant-design/icons';
import { taskService } from '../services/taskService';
import type { Task } from '../types';

const { Title, Paragraph, Text } = Typography;

export default function Results() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const initialId = params.get('taskId') || '';
  const [taskId, setTaskId] = useState(initialId);
  const [task, setTask] = useState<Task | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const request = useRef(0);

  const retrieve = useCallback(async (id: string) => {
    const normalized = id.trim();
    if (!normalized) { message.warning('Enter the Task ID from your submission.'); return; }
    const current = ++request.current;
    setTask(null); setError(''); setLoading(true);
    try {
      const next = await taskService.getTaskStatus(normalized);
      if (current !== request.current) return;
      setTask(next);
    } catch { if (current === request.current) setError('Task could not be loaded. Check the Task ID; it may have expired or been removed.'); }
    finally { if (current === request.current) setLoading(false); }
  }, []);
  useEffect(() => { if (initialId) { setTaskId(initialId); void retrieve(initialId); } return () => { request.current++; }; }, [initialId, retrieve]);

  const monitor = () => {
    const id = taskId.trim();
    if (!id) { message.warning('Enter the Task ID from your submission.'); return; }
    navigate(`/monitor/${encodeURIComponent(id)}`);
  };
  const completed = task?.status === 'COMPLETED' || task?.status === 'COMPLETED_WITH_ERRORS';
  const download = async (kind: 'tsv' | 'html') => {
    if (!task || !completed) return;
    try { await (kind === 'tsv' ? taskService.downloadAssociationTsv(task.id) : taskService.downloadHtmlReport(task.id)); }
    catch (e) { message.error(e instanceof Error ? e.message : 'Download could not be started.'); }
  };

  return <div className="sdfa-page sdfa-results-page">
    <div className="sdfa-eyebrow">RESULT ACCESS</div><Title level={2}>Retrieve your results</Title>
    <Paragraph type="secondary">Enter your Task ID to monitor an analysis, view results or download files.</Paragraph>
    <Card className="sdfa-results-search-card">
      <Space.Compact style={{ width: '100%', maxWidth: 700 }}>
        <Input value={taskId} onChange={(event) => { request.current++; setTaskId(event.target.value); setTask(null); setLoading(false); setError(''); }} onPressEnter={() => void retrieve(taskId)} placeholder="Task ID" aria-label="Task ID" />
        <Button type="primary" icon={<SearchOutlined />} loading={loading} onClick={() => void retrieve(taskId)}>Retrieve</Button>
      </Space.Compact>
      <div className="sdfa-results-tip"><ClockCircleOutlined /> Keep your Task ID private. Anyone with it can view and download the results until expiry.</div>
    </Card>
    {error && <Alert type="error" showIcon message={error} style={{ marginTop: 16 }} />}
    <div className="sdfa-results-actions-grid">
      <Card title="Task Monitor"><Paragraph>Check task status and processing progress.</Paragraph><Button icon={<ArrowRightOutlined />} onClick={monitor}>Open Task Monitor</Button>{completed && <Button style={{ marginLeft: 8 }} onClick={() => navigate(`/summary/${encodeURIComponent(task!.id)}`)}>View results</Button>}</Card>
      <Card title="Results Download">
        {task ? <Paragraph><Text code>{task.id}</Text> <Tag color={completed ? 'green' : 'default'}>{task.status.replace(/_/g, ' ')}</Tag></Paragraph> : <Paragraph type="secondary">Enter your Task ID and click Retrieve to check available downloads.</Paragraph>}
        {task?.errorMessage && <Alert type="error" showIcon message={task.errorMessage} style={{ marginBottom: 12 }} />}
        <Paragraph type="secondary">Downloads unlock when the retrieved task is COMPLETED or COMPLETED WITH ERRORS. TSV downloads are available for annotation tasks only.</Paragraph>
        <Space wrap><Button icon={<DownloadOutlined />} disabled={!completed || task?.taskType !== 'ANNOTATE'} onClick={() => void download('tsv')}>Annotation matches (TSV.gz)</Button><Button icon={<DownloadOutlined />} disabled={!completed} onClick={() => void download('html')}>HTML report (ZIP)</Button></Space>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>TSV: one row per annotation match, including record identifiers and overlap metrics. Choose additional annotation attributes in the result workspace.</Paragraph>
        <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0 }}>HTML: the existing offline report and its assets; summary reports contain a summary only.</Paragraph>
        {task && !completed && <Paragraph style={{ marginTop: 12, marginBottom: 0 }}>Check Task Monitor for progress or error details, then click Retrieve again to refresh download availability.</Paragraph>}
        {completed && task?.expiresAt && <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>Download before {new Date(task.expiresAt).toLocaleString()}.</Paragraph>}
      </Card>
    </div>
  </div>;
}
