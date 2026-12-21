// Run with NODE_PATH pointing to an installation of Playwright.
const assert = require('node:assert/strict');
const { chromium, expect } = require('playwright/test');
const { pathToFileURL } = require('node:url');
const path = require('node:path');

(async () => {
  const root = path.resolve(__dirname, '../../frontend');
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const entry = '/summary-qa-entry.js';
  const server = await createServer({ root, optimizeDeps: { entries: [] }, server: { host: '127.0.0.1', port: 0, open: false }, plugins: [{
    name: 'summary-qa-entry',
    transformIndexHtml: html => html.replace('/src/main.tsx', entry),
    resolveId: id => id === entry ? '\0summary-qa-entry.js' : undefined,
    load: id => id === '\0summary-qa-entry.js' ? `
      import React from 'react';
      import { createRoot } from 'react-dom/client';
      import { BrowserRouter, Routes, Route } from 'react-router-dom';
      import Summary from '/src/pages/SvSummaryPage.tsx';
      import '/src/index.css';
      import '/src/App.css';
      createRoot(document.getElementById('root')).render(React.createElement(BrowserRouter, { basename: '/svlink' },
        React.createElement(Routes, null, React.createElement(Route, { path: '/summary/:taskId', element: React.createElement(Summary) }))));
    ` : undefined,
  }] });
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
    for (const outcome of ['unknown', 'not-selected', 'stale-success', 'stale-error'].filter(name => !process.env.SUMMARY_QA_CASE || name === process.env.SUMMARY_QA_CASE)) {
      const page = await browser.newPage();
      page.setDefaultTimeout(8000);
      const releases = new Map();
      const requests = [];
      await page.route('**/svlink/api/v1/**', async route => {
        const url = new URL(route.request().url());
        requests.push(url.pathname);
        let body = {};
        if (url.pathname.endsWith('/dbnsfp/summary')) {
          if (outcome === 'unknown') return route.fulfill({ status: 500, json: { message: 'Background unavailable' } });
          body = { status: 'NOT_SELECTED', items: [] };
        } else if (url.pathname.endsWith('/overview')) {
          body = { variantCount: 1, annotationHitCount: 0, geneCount: 0, knownSvCount: 0, genomeBuild: 'GRCh38', svTypeCounts: { DEL: 1 }, chromosomeCounts: { chr1: 1 } };
        } else if (url.pathname.endsWith('/variants')) {
          body = { items: [], total: 1, page: 1, pageSize: 25 };
        } else if (/\/(resources|resource-runs)$/.test(url.pathname)) body = [];
        else if (url.pathname.endsWith('/exports') && route.request().method() === 'POST') {
          const task = url.pathname.split('/')[5];
          return new Promise(resolve => releases.set(task, async () => {
            if (task === 'task-a' && outcome === 'stale-error') await route.fulfill({ status: 500, json: { message: 'Old task export failed' } });
            else await route.fulfill({ json: { exportId: `${task}-export`, format: 'html', status: 'COMPLETED', message: `${task} export ready` } });
            resolve();
          }));
        } else if (/\/tasks\/[^/]+$/.test(url.pathname)) body = { taskId: url.pathname.split('/').at(-1), status: 'COMPLETED' };
        await route.fulfill({ json: body });
      });
      await page.goto(`${origin}/svlink/summary/task-a`);
      await expect(page.getByRole('heading', { name: 'Structural variant evidence' })).toBeVisible();
      if (outcome === 'unknown') {
        await expect(page.getByText('Reference background status could not be read. Refresh the summary to retry.')).toBeVisible();
      } else if (outcome === 'not-selected') {
        await expect(page.getByText('dbNSFP reference background:', { exact: false })).toHaveCount(0);
      } else {
        const beginExport = async task => {
          await page.getByRole('button', { name: 'Prepare HTML export', exact: true }).click();
          await page.getByRole('button', { name: /Export 1 matching SVs$/ }).click();
          await expect.poll(() => releases.has(task)).toBe(true);
        };
        await beginExport('task-a');
        await page.evaluate(() => {
          history.pushState({}, '', '/svlink/summary/task-b');
          window.dispatchEvent(new PopStateEvent('popstate'));
        });
        await expect.poll(() => requests.includes('/svlink/api/v1/tasks/task-b/overview')).toBe(true);
        await expect(page.getByRole('heading', { name: 'Structural variant evidence' })).toBeVisible();
        await beginExport('task-b');
        await releases.get('task-a')();
        await expect(page.getByRole('button', { name: /Export 1 matching SVs$/ })).toHaveClass(/ant-btn-loading/);
        await expect(page.getByText('task-a export ready', { exact: false })).toHaveCount(0);
        await expect(page.getByText('Old task export failed', { exact: false })).toHaveCount(0);
        await releases.get('task-b')();
        await expect(page.getByText('task-b export ready', { exact: false })).toBeVisible();
        assert.ok(!requests.some(url => url.includes('/tasks/task-b/exports/task-a-export')));
      }
      console.log(`PASS summary lifecycle: ${outcome}`);
      await page.close();
    }
  } finally {
    await browser?.close();
    await server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
