import { useEffect, useState } from 'react';
import { Alert, Button, Checkbox, Input, Modal, Select, Space, Spin, Tag, Typography } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { taskService } from '../../services/taskService';
import type { AnnotationExportColumn, AnnotationExportFields } from '../../types';

export default function AnnotationExportDialog({ taskId, open, count, pending, baseOptions, onCancel, onExport }: { taskId: string; open: boolean; count: number; pending: boolean; baseOptions: { key: string; label: string }[]; onCancel: () => void; onExport: (columns: AnnotationExportColumn[], separator: string, baseColumns: string[]) => Promise<void>; }) {
  const [resources, setResources] = useState<AnnotationExportFields[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [resourceId, setResourceId] = useState<string>();
  const [columns, setColumns] = useState<AnnotationExportColumn[]>([]);
  const [separator, setSeparator] = useState(',');
  const [baseColumns, setBaseColumns] = useState(baseOptions.map(c => c.key));
  const [initialized, setInitialized] = useState(false);
  useEffect(() => { setColumns([]); setResourceId(undefined); setSeparator(','); setInitialized(false); setBaseColumns(baseOptions.map(c => c.key)); }, [taskId]);
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true); setError('');
    taskService.getExportFields(taskId).then((items) => { if (!cancelled) {
      const available = items.filter(r => !/dbnsfp/i.test(r.resourceId)).map(r => ({ ...r, attributes: Array.from(new Set(['ID', ...r.attributes])) }));
      setResources(available);
      if (!initialized) { setColumns(available.flatMap(r => r.attributes.map(attribute => ({ resourceId: r.resourceId, attribute })))); setInitialized(true); }
    } })
      .catch(() => { if (!cancelled) setError('Annotation attributes could not be loaded. Close and reopen to retry.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [taskId, open]);
  const resource = resources.find((r) => r.resourceId === resourceId);
  const selectedAttributes = columns.filter((c) => c.resourceId === resourceId).map((c) => c.attribute);
  const allAttributesSelected = !!resource?.attributes.length && resource.attributes.every((attribute) => selectedAttributes.includes(attribute));
  const invalid = !separator || Array.from(separator).length > 8 || /[\x00-\x1f\x7f\\]/.test(separator);
  const invalidColumns = columns.length > 10000 || columns.some((c) => !c.attribute.trim() || c.attribute.length > 256 || /[\x00-\x1f\x7f]/.test(c.attribute));
  const changeAttributes = (values: string[]) => setColumns((previous) => [
    ...previous.filter((c) => c.resourceId !== resourceId || values.includes(c.attribute)),
    ...values.filter((attribute) => !previous.some((c) => c.resourceId === resourceId && c.attribute === attribute))
      .map((attribute) => ({ resourceId: resourceId!, attribute })),
  ]);
  return <Modal className="sdfa-export-modal" title="Export annotation attributes" open={open} onCancel={onCancel} width={720} styles={{body:{maxHeight:'var(--sdfa-export-body-height, 65vh)',overflowY:'auto'}}} footer={<div className="sdfa-export-footer">
    <Space wrap><Button disabled={loading || !!error} onClick={() => { setBaseColumns(baseOptions.map(c => c.key)); setColumns(resources.flatMap(r => r.attributes.map(attribute => ({ resourceId: r.resourceId, attribute })))); }}>Select all columns</Button>
      <Button disabled={loading} onClick={() => { setBaseColumns([]); setColumns([]); }}>Reset selection</Button></Space>
    <Space wrap>
    <Button onClick={onCancel}>Cancel</Button>
    <Button type="primary" icon={<DownloadOutlined />} disabled={loading || pending || !!error || invalid || invalidColumns || !baseColumns.length}
      onClick={() => onExport(columns, separator, baseColumns)}>Download TSV.gz</Button>
    </Space>
  </div>}>
    <Typography.Paragraph>{pending ? 'Updating matching SV count…' : `${count.toLocaleString()} matching SVs`}</Typography.Paragraph>
    {error && <Alert type="error" message={error} />}
    {columns.length > 10000 && <Alert type="error" message="Select at most 10,000 annotation attribute columns per download." />}
    <Spin spinning={loading}><Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div><Typography.Text>SV columns</Typography.Text><Checkbox.Group aria-label="Export SV columns" value={baseColumns} options={baseOptions.map(c => ({ label: c.label, value: c.key }))} onChange={setBaseColumns} /></div>
      {!baseColumns.length && <Typography.Text type="secondary">Select at least one SV column to identify each exported row.</Typography.Text>}
      <Typography.Text type="secondary">One row per matching SV. All columns are selected initially; remove columns for a smaller export. Matched records keep source order, repeated values and missing values (.).</Typography.Text>
      <label>Annotation resource<Select aria-label="Export annotation resource" showSearch optionFilterProp="label" style={{ width: '100%' }} value={resourceId}
        options={resources.map((r) => ({ value: r.resourceId, label: r.label }))} onChange={setResourceId} /></label>
      <div><label>Attributes<Select aria-label="Export annotation attributes" mode={resource?.complete ? 'multiple' : 'tags'} style={{ width: '100%' }} disabled={!resource}
        value={selectedAttributes} options={resource?.attributes.map((name) => ({ value: name, label: name }))}
        onChange={changeAttributes} /></label>
        {resource && <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 6 }}>
          <Checkbox aria-label="Select all attributes for current resource" disabled={loading || !!error || !resource.attributes.length}
            checked={allAttributesSelected} indeterminate={!allAttributesSelected && selectedAttributes.length > 0}
            title={resource.complete ? 'Select all attributes for this resource' : 'Select all suggested attributes for this older result'}
            onChange={(event) => changeAttributes(event.target.checked ? Array.from(new Set([...selectedAttributes, ...resource.attributes])) : [])}>All</Checkbox>
        </div>}
      </div>
      {resource && !resource.complete && <Typography.Text type="secondary">Attribute suggestions are sampled from this older result. Enter an exact source attribute name to add another.</Typography.Text>}
      <label>Between matched records<Input aria-label="Matched record separator" value={separator} maxLength={8} status={invalid ? 'error' : undefined}
        onChange={(event) => setSeparator(event.target.value)} style={{ width: 100, marginLeft: 12 }} /></label>
      <div aria-label="Selected export columns">{columns.map((c, i) => <Tag key={`${c.resourceId}@${c.attribute}`} closable
        style={{ marginBottom: 8, whiteSpace: 'normal', overflowWrap: 'anywhere' }}
        onClose={() => setColumns((previous) => previous.filter((_, n) => n !== i))}>{i + 1}. {resources.find((r) => r.resourceId === c.resourceId)?.label || c.resourceId}@{c.attribute}</Tag>)}</div>
    </Space></Spin>
  </Modal>;
}
