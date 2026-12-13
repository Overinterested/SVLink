import { BrowserRouter, Navigate, Routes, Route } from 'react-router-dom';
import { lazy, Suspense } from 'react';
import { Alert, ConfigProvider, Spin, theme } from 'antd';
import AppLayout from './components/Layout/AppLayout';
import { ENABLE_GWAS } from './utils/features';
import { ROUTER_BASENAME } from './utils/constants';
import './App.css';

const Dashboard = lazy(() => import('./pages/Dashboard'));
const TaskSubmission = lazy(() => import('./pages/TaskSubmission'));
const TaskMonitor = lazy(() => import('./pages/TaskMonitor'));
const Results = lazy(() => import('./pages/Results'));
const SvSummaryPage = lazy(() => import('./pages/SvSummaryPage'));
const Help = lazy(() => import('./pages/Help'));
const Contact = lazy(() => import('./pages/Contact'));
const GwasResultPage = lazy(() => import('./pages/GwasResultPage'));

export default function App() {
  return (
    <ConfigProvider
      theme={{
        algorithm: theme.defaultAlgorithm,
        token: {
          colorPrimary: '#1890ff',
          borderRadius: 6,
          fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
        },
      }}
    >
      <BrowserRouter basename={ROUTER_BASENAME}>
        <Suspense fallback={<div className="sdfa-page" style={{ padding: 30 }}><Spin aria-label="Loading page" /></div>}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/submit/:type" element={<TaskSubmission />} />
            <Route path="/submit" element={<Navigate to="/submit/annotate" replace />} />
            <Route path="/monitor/:taskId" element={<TaskMonitor />} />
            <Route path="/monitor" element={<TaskMonitor />} />
            <Route path="/results" element={<Results />} />
            <Route path="/summary/:taskId" element={<SvSummaryPage />} />
            <Route path="/gwas/:taskId" element={ENABLE_GWAS ? <GwasResultPage /> : <div className="sdfa-page"><Alert type="info" showIcon message="GWAS is unavailable in this deployment" /></div>} />
            <Route path="/help" element={<Help />} />
            <Route path="/contact" element={<Contact />} />
          </Route>
        </Routes>
        </Suspense>
      </BrowserRouter>
    </ConfigProvider>
  );
}
