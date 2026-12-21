import { useEffect, useState } from 'react';
import { Alert, Button, Checkbox, Select, Space, Table, Tag } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { taskService } from '../services/taskService';
import type { AnnotationResource } from '../types';
import { resourceDistribution, resourceMatchesAssembly, resourceNotice, resourceVersionLabel } from '../utils/annotationResources';
import ResourceLicense, { publicUrl } from './ResourceLicense';

function downloadUrl(item: AnnotationResource) {
  return resourceDistribution(item) && /^[a-f0-9]{64}$/i.test(item.downloadSha256 ?? '') ? publicUrl(item.downloadUrl) : undefined;
}

export default function HelpResources() {
  const [resources, setResources] = useState<AnnotationResource[]>([]);
  const [assembly, setAssembly] = useState('All');
  const [downloadsOnly, setDownloadsOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setFailed(false);
    taskService.getAnnotationResources(controller.signal).then(items => {
      if (!Array.isArray(items) || items.some(item => !item || typeof item.id !== 'string' || typeof item.assembly !== 'string')) throw new Error('Invalid resource catalog');
      if (!controller.signal.aborted) setResources(items);
    }).catch(() => {
      if (!controller.signal.aborted) { setResources([]); setFailed(true); }
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [attempt]);
  const visible = resources.filter(item => assembly === 'All' || resourceMatchesAssembly(item, assembly));
  const downloadable = visible.filter(item => downloadUrl(item));
  return <div aria-label="Installed reference resources">
    <p>The data-use column links to provider terms or, where no licence is stated, the source. It does not indicate whether an SVLink archive is available. LiftOver entries use projected coordinates; identifier-based resources are shared across assemblies.</p>
    <p>See the provider terms for third-party data included in resources such as gnomAD. GWAS Catalog entries are curated associations.</p>
    {failed && <Alert type="error" showIcon message="Resource catalog could not be loaded" action={<Button onClick={() => setAttempt(value => value + 1)}>Retry</Button>} />}
    <Space wrap style={{ marginBottom: 12 }}><label htmlFor="help-resource-assembly">Assembly</label><Select id="help-resource-assembly" aria-label="Resource assembly" value={assembly} onChange={setAssembly} options={['All', ...new Set(resources.map(item => item.assembly))].map(value => ({ value, label: value }))} style={{ minWidth: 150 }} /><Checkbox checked={downloadsOnly} disabled={loading || failed} onChange={event => setDownloadsOnly(event.target.checked)}>Downloads only ({downloadable.length})</Checkbox>{!loading && !failed && <span>{downloadsOnly ? downloadable.length : visible.length} catalog entries</span>}</Space>
    <Table<AnnotationResource> key={`${assembly}:${downloadsOnly}`} size="small" loading={loading} rowKey={item => `${item.assembly}:${item.id}`} scroll={{ x: 860 }} pagination={{ pageSize: 10, showSizeChanger: false }} dataSource={downloadsOnly ? downloadable : visible} locale={{ emptyText: downloadsOnly ? 'No SVLink downloads for this assembly' : 'No resources listed' }} columns={[
      { title: 'Resource', render: (_, item) => <>{item.label}{item.sourceIdentityVerified === false && <div><Tag color="orange">Source identity unverified</Tag>{item.provenance && <div>{resourceNotice(item.provenance)}</div>}</div>}</> },
      { title: 'Assembly', dataIndex: 'assembly', width: 100 },
      { title: 'Version', render: (_, item) => resourceVersionLabel(item) },
      { title: 'Source', width: 108, render: (_, item) => {
        const source = publicUrl(item.sourceUrl);
        return source ? <a href={source} target="_blank" rel="noopener noreferrer">Official source</a> : <span>Provider link unavailable</span>;
      } },
      { title: 'Data use', width: 160, render: (_, item) => <ResourceLicense resource={item} /> },
      { title: 'SVLink Downloads', width: 220, render: (_, item) => {
        const license = item.license;
        const policy = typeof license === 'object' && license ? license.redistribution : undefined;
        const download = downloadUrl(item);
        if (policy === 'restricted') return <span>Available from the provider under its terms</span>;
        const reason = item.sourceIdentityVerified === false ? 'Source verification pending'
          : policy === 'allowed' ? 'Archive pending'
          : policy === 'prohibited' ? 'Official source only'
          : policy === 'local-only' ? 'Local use only' : 'Official source only';
        return download ? <Space direction="vertical" size={4} style={{ maxWidth: '100%' }}>
          <Button size="small" icon={<DownloadOutlined aria-hidden="true" />} href={download} download>Download SVLink Format</Button>
          <details className="help-archive-checksum"><summary>Archive SHA-256</summary><code>{item.downloadSha256}</code></details>
        </Space> : <div><span>{reason}</span>{policy === 'unknown' && typeof license === 'object' && license?.notice && <details className="help-archive-checksum"><summary>Archive terms</summary><p>{license.notice}</p></details>}</div>;
      } },
    ]} />
  </div>;
}
