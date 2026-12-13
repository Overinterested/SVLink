import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Card, Button, Space, Tag, Descriptions, Typography, Alert, Input, message } from 'antd';
import {
  DownloadOutlined,
  ReloadOutlined,
  CopyOutlined,
  BookOutlined,
  CheckCircleOutlined,
  SyncOutlined,
  ClockCircleOutlined,
  ExclamationCircleOutlined,
  SearchOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { taskService } from '../services/taskService';
import { Task } from '../types';
import ResourceRunsTable from '../components/ResultsViewer/ResourceRunsTable';
import InputSummary from '../components/ResultsViewer/InputSummary';
import { ENABLE_GWAS } from '../utils/features';

const { Title, Text, Paragraph } = Typography;

const statusMeta: Record<string, { color: string; icon: React.ReactNode; label: string }> = {
  QUEUED:    { color: '#1890ff', icon: <ClockCircleOutlined />, label: 'Queued' },
  RUNNING:   { color: '#fa8c16', icon: <SyncOutlined spin />, label: 'Running' },
  COMPLETED: { color: '#52c41a', icon: <CheckCircleOutlined />, label: 'Completed' },
  COMPLETED_WITH_ERRORS: { color: '#d48806', icon: <WarningOutlined />, label: 'Completed with resource errors' },
  FAILED:    { color: '#ff4d4f', icon: <ExclamationCircleOutlined />, label: 'Failed' },
  STORAGE_QUOTA_EXCEEDED: { color: '#ff4d4f', icon: <ExclamationCircleOutlined />, label: 'Storage quota exceeded' },
  EXPIRED: { color: '#8c8c8c', icon: <ExclamationCircleOutlined />, label: 'Expired' },
};

export default function TaskMonitor() {
  const navigate = useNavigate();
  const { taskId } = useParams<{ taskId: string }>();
  const [task, setTask] = useState<Task | null>(null);
  const [loading, setLoading] = useState(false);
  const [searchId, setSearchId] = useState(taskId || '');
  const [copied, setCopied] = useState(false);
  const [pollSeconds, setPollSeconds] = useState(15);
  const [queryError, setQueryError] = useState<string | null>(null);
  const taskRequest = useRef<AbortController | null>(null);
  const [refreshVersion, setRefreshVersion] = useState(0);

  const fetchTask = useCallback(async (id: string) => {
    if (!id) return;
    taskRequest.current?.abort();
    const controller = new AbortController();
    taskRequest.current = controller;
    setLoading(true);
    setQueryError(null);
    try {
      const result = await taskService.getTaskStatus(id, controller.signal);
      if (!controller.signal.aborted) {
        setTask(result);
        setRefreshVersion(value => value + 1);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setTask(null);
        setQueryError(error instanceof Error ? error.message : 'Failed to query task.');
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (taskId) {
      setSearchId(taskId);
      fetchTask(taskId);
    }
    return () => taskRequest.current?.abort();
  }, [taskId, fetchTask]);

  useEffect(() => {
    if (!task) return;
    if (task.status === 'COMPLETED' || task.status === 'COMPLETED_WITH_ERRORS' || task.status === 'FAILED' || task.status === 'STORAGE_QUOTA_EXCEEDED' || task.status === 'EXPIRED') return;
    const interval = setInterval(() => {
      if (!loading) fetchTask(task.id);
    }, pollSeconds * 1000);
    return () => clearInterval(interval);
  }, [task?.id, task?.status, fetchTask, pollSeconds, loading]);

  const handleDownload = async () => {
    if (!task) return;
    try {
      await taskService.downloadResult(task.id);
      message.success('Download started');
    } catch {
      message.error('Download failed');
    }
  };

  const handleCopyUrl = () => {
    navigator.clipboard.writeText(window.location.href);
    setCopied(true);
    message.success('URL copied to clipboard');
    setTimeout(() => setCopied(false), 2000);
  };
  const queryTask = () => { const id = (taskId || searchId).trim(); if (id) fetchTask(id); };

  const meta = task ? statusMeta[task.status] : null;
  const completed = task?.status === 'COMPLETED' || task?.status === 'COMPLETED_WITH_ERRORS';
  const terminal = completed || task?.status === 'FAILED' || task?.status === 'STORAGE_QUOTA_EXCEEDED' || task?.status === 'EXPIRED';

  return (
    <div className="sdfa-page">
      <div className="sdfa-breadcrumb-bar" style={{ marginLeft: -24, marginRight: -24 }}>
        <span style={{ color: '#8c8c8c' }}>Home</span>
        <span style={{ margin: '0 8px', color: '#d9d9d9' }}>/</span>
        <span style={{ fontWeight: 500 }}>Task Monitor</span>
      </div>

      <Title level={2} style={{ fontSize: 24, marginBottom: 4 }}>Task Monitor</Title>
      <Paragraph style={{ color: '#8c8c8c', marginBottom: 24 }}>
        Track the progress of your analysis task in real time.
        {task && (task.status === 'RUNNING' || task.status === 'QUEUED') &&
          ` This page refreshes automatically every ${pollSeconds} seconds.`}
      </Paragraph>

      {(!taskId || !task || queryError) && (
        <Card style={{ marginBottom: 24 }}>
          <Space wrap>
            <Input
              placeholder="Enter Task ID"
              value={searchId}
              disabled={!!taskId}
              onChange={(e) => setSearchId(e.target.value)}
              style={{ width: 300, maxWidth: '100%' }}
              prefix={<SearchOutlined />}
              onPressEnter={queryTask}
            />
            <Button type="primary" icon={<ReloadOutlined />} onClick={queryTask} loading={loading}>
              Query
            </Button>
          </Space>
        </Card>
      )}

      {queryError && <Alert type="error" showIcon message="Task could not be loaded" description="Check the Task ID. The task may have expired or been removed." style={{ marginBottom: 16 }} />}

      {task && (
        <>
          {!terminal && (
            <Alert
              type="warning"
              showIcon
              icon={<WarningOutlined />}
            message="Keep your Task ID or task link"
              description={
                <span>
                  <strong>Bookmark or copy this URL.</strong> Your Task ID is all you need to check progress and retrieve results on another device.
                  <br />
                  <Button
                    type="link"
                    size="small"
                    icon={<CopyOutlined />}
                    onClick={handleCopyUrl}
                    style={{ padding: 0, marginTop: 4 }}
                  >
                    {copied ? 'URL Copied!' : 'Copy this URL'}
                  </Button>
                </span>
              }
              style={{ marginBottom: 16 }}
            />
          )}

          <div className="sdfa-bookmark-banner">
            <span className="icon"><BookOutlined /></span>
            <div className="text">
              <strong>Bookmark this page</strong> to check your results later.
              The exact expiry is shown below when the task completes. Download your results before expiry.
            </div>
            <Button size="small" icon={<CopyOutlined />} onClick={handleCopyUrl}>
              {copied ? 'Copied!' : 'Copy URL'}
            </Button>
          </div>

          <Card style={{ marginBottom: 24 }}>
            <Descriptions bordered column={2} size="small">
              <Descriptions.Item label="Task ID">
                <Text code style={{ fontSize: 12 }}>{task.id}</Text>
              </Descriptions.Item>
              <Descriptions.Item label="Status">
                {meta && (
                  <Tag color={meta.color}>
                    {meta.icon} <span style={{ marginLeft: 4 }}>{meta.label}</span>
                  </Tag>
                )}
              </Descriptions.Item>
              <Descriptions.Item label="Submitted">
                {task.createdAt ? dayjs(task.createdAt).format('YYYY-MM-DD HH:mm:ss') : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="Completed">
                {task.completedAt ? dayjs(task.completedAt).format('YYYY-MM-DD HH:mm:ss') : '—'}
              </Descriptions.Item>
            </Descriptions>

            {task.errorMessage && (
              <Alert type="error" message="Task Error" description={task.errorMessage} showIcon style={{ marginTop: 16 }} />
            )}
            {task.warningMessage && <InputSummary warningMessage={task.warningMessage} style={{ marginTop: 16 }} />}
            {task.status === 'COMPLETED_WITH_ERRORS' && <Alert type="warning" showIcon message="Partial annotation results" description="One or more selected resources did not complete. Successful resource annotations, input SVs, and result downloads remain available. Failed resources have no assessable hit count." style={{ marginTop: 16 }} />}
            {task.taskType === 'ANNOTATE' && <div style={{ marginTop: 16 }}><Title level={5}>Resource execution</Title><ResourceRunsTable key={task.id} taskId={task.id} refreshKey={refreshVersion} /></div>}

            {!terminal && <div className="sdfa-monitor-progress"><div className="sdfa-monitor-progress-head"><Text strong>Processing timeline</Text><Space size={6}><Text type="secondary">Refresh every</Text><Button size="small" type={pollSeconds === 15 ? 'primary' : 'default'} onClick={() => setPollSeconds(15)}>15s</Button><Button size="small" type={pollSeconds === 30 ? 'primary' : 'default'} onClick={() => setPollSeconds(30)}>30s</Button></Space></div><div className="sdfa-phase-list"><span className={task.progressPercent >= 10 ? 'done' : 'active'}>1 · Upload and validate</span><span className={task.progressPercent >= 35 ? 'done' : task.progressPercent > 10 ? 'active' : ''}>2 · Standardize input</span><span className={task.progressPercent >= 65 ? 'done' : task.progressPercent > 35 ? 'active' : ''}>3 · Analyze and annotate</span><span className={task.progressPercent >= 95 ? 'done' : task.progressPercent > 65 ? 'active' : ''}>4 · Index and export</span></div></div>}

            <div style={{ marginTop: 20, display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
              {completed && (
                <Button type="primary" size="large" icon={<DownloadOutlined />} onClick={handleDownload}>
                  Download task package
                </Button>
              )}
              {completed && <Button onClick={() => navigate(`/results?taskId=${encodeURIComponent(task.id)}`)}>Results Download</Button>}
              <Button icon={<ReloadOutlined />} onClick={() => fetchTask(task.id)} loading={loading}>
                Refresh
              </Button>
              {completed && (
                <Button onClick={() => navigate(`/summary/${encodeURIComponent(task.id)}`)}>Open result workspace</Button>
              )}
              {ENABLE_GWAS && completed && task.taskType === 'GWAS' && (
                <Button onClick={() => navigate(`/gwas/${encodeURIComponent(task.id)}`)}>Open GWAS result</Button>
              )}
            </div>
          </Card>

          {completed && (
            <Alert
              type="info"
              showIcon
              message="Result retention"
              description={`Results expire ${task.expiresAt || task.retainedUntil ? `on ${dayjs(task.expiresAt || task.retainedUntil).format('YYYY-MM-DD HH:mm')}` : 'at the server-assigned expiry'}. Download the outputs before expiry. Server-side inputs, results and exports are deleted after expiry.`}
              style={{ marginTop: 16 }}
            />
          )}
        </>
      )}

      {!task && !loading && !taskId && (
        <Card style={{ textAlign: 'center', padding: 48, color: '#8c8c8c' }}>
          <SearchOutlined style={{ fontSize: 40, color: '#d9d9d9', marginBottom: 16 }} />
          <p>Enter a Task ID to monitor its progress, or submit a new task from the Analyze menu.</p>
        </Card>
      )}
    </div>
  );
}
