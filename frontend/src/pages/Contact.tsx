import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Select, Typography } from 'antd';
import { CopyOutlined, ExportOutlined, MailOutlined, SendOutlined } from '@ant-design/icons';
import api from '../services/api';
import groupLogo from '../assets/human-population-omics-group.svg';
import shuhua from '../assets/contact/shuhua-xu.jpg';
import yan from '../assets/contact/yan-lu.jpg';
import wenjie from '../assets/contact/wenjie-peng.jpg';
import jia from '../assets/contact/jia-wen.jpg';
import baonan from '../assets/contact/baonan-wang.jpg';
import './Contact.css';

const EMAIL = 'overinterested.sysu@gmail.com';
const members = [
  { name: 'Prof. Shuhua Xu', photo: shuhua, roles: ['Supervision'] },
  { name: 'Prof. Yan Lu', photo: yan, roles: ['Supervision'] },
  { name: 'Wenjie Peng', photo: wenjie, roles: ['Conceptualization', 'Development'] },
  { name: 'Jia Wen', photo: jia, roles: ['Curation', 'Maintenance'] },
  { name: 'Baonan Wang', photo: baonan, roles: ['Deployment', 'Maintenance'] },
];
type Feedback = { type: string; subject: string; message: string; replyEmail?: string; taskId?: string; assembly?: string; resource?: string; recordId?: string };
type Settings = { enabled: boolean; retentionDays: number };

function submissionKey() {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export default function Contact() {
  const [form] = Form.useForm<Feedback>();
  const type = Form.useWatch('type', form);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [configFailed, setConfigFailed] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [receipt, setReceipt] = useState<{ id: string; hasEmail: boolean } | null>(null);
  const key = useRef<string | null>(null);
  const submitting = useRef(false);

  const loadConfig = () => {
    setConfigFailed(false);
    api.get<Settings>('/contact/config').then(({ data }) => setSettings(data)).catch(() => setConfigFailed(true));
  };
  useEffect(loadConfig, []);

  const submit = async (values: Feedback) => {
    if (!settings?.enabled || submitting.current) return;
    submitting.current = true;
    setSending(true);
    setError('');
    try {
      key.current ??= submissionKey();
      const payload = { ...values, submissionKey: key.current,
        taskId: values.type === 'problem' ? values.taskId : undefined,
        assembly: values.type === 'annotation' ? values.assembly : undefined,
        resource: values.type === 'annotation' ? values.resource : undefined,
        recordId: values.type === 'annotation' ? values.recordId : undefined };
      const { data } = await api.post<{ id: string }>('/contact/feedback', payload);
      setReceipt({ id: data.id, hasEmail: Boolean(values.replyEmail?.trim()) });
      form.resetFields();
      key.current = null;
    } catch (failure: unknown) {
      const problem = failure as { response?: { data?: { message?: string } }; requestId?: string };
      setError((problem.response?.data?.message || 'Your feedback could not be confirmed. Your message has been kept; retry or contact us by email.')
        + (problem.requestId ? ` Request ID: ${problem.requestId}` : ''));
    } finally {
      submitting.current = false;
      setSending(false);
    }
  };

  return <div className="svlink-contact">
    <h1 className="sdfa-eyebrow contact-title">CONTACT &amp; FEEDBACK</h1>
    <div className="contact-columns">
      <section className="contact-details" aria-labelledby="contact-details-title">
        <h2 id="contact-details-title">Get in touch</h2>
        <dl>
          <dt>Institution</dt><dd>Fudan University</dd>
          <dt>Research group</dt><dd>Human Population Omics Group</dd>
          <dt>Address</dt><dd><address>School of Life Sciences, Fudan University (Jiangwan Campus)<br />2005 Song Hu Road, Shanghai 200438, China</address></dd>
          <dt>Contact email</dt><dd className="contact-email"><a href={`mailto:${EMAIL}`}>{EMAIL}</a><Typography.Text copyable={{ text: EMAIL, icon: <CopyOutlined />, tooltips: ['Copy email', 'Copied'] }} /></dd>
          <dt>Group website</dt><dd className="contact-website"><img className="contact-group-logo" src={groupLogo} alt="" width="92" height="20" /><a href="https://pog.fudan.edu.cn/#/home" target="_blank" rel="noopener noreferrer">Human Population Omics Group <ExportOutlined /></a></dd>
        </dl>
      </section>
      <section className="contact-feedback" aria-labelledby="feedback-title">
        <h2 id="feedback-title">Feedback</h2>
        <p className="contact-muted">Questions, problems, and suggestions about SVLink are welcome.</p>
        {configFailed ? <Alert type="warning" showIcon message="Feedback service is unavailable" description={<span>Please <a href={`mailto:${EMAIL}`}>contact us by email</a> or <Button type="link" onClick={loadConfig}>retry</Button>.</span>} />
          : !settings ? <p role="status">Checking feedback availability…</p>
          : !settings.enabled ? <Alert type="info" showIcon message="Online feedback is disabled in this deployment" description={<span>Send your feedback to <a href={`mailto:${EMAIL}`}>{EMAIL}</a>. This installation does not forward feedback to another server.</span>} />
          : receipt ? <div role="status"><Alert type="success" showIcon message="Feedback received" description={<><p>Your feedback has been saved for the SVLink team. Keep this reference:</p><Typography.Text copyable>{receipt.id}</Typography.Text><p>{receipt.hasEmail ? 'The team can use your email to reply.' : 'No reply email was provided, so the team cannot reply directly.'}</p></>} /><Button onClick={() => setReceipt(null)} style={{ marginTop: 16 }}>Send another message</Button></div>
          : <Form form={form} layout="vertical" initialValues={{ type: 'problem' }} onFinish={submit} disabled={sending} requiredMark="optional" onValuesChange={() => { key.current = null; }}>
            <div className="contact-field-pair">
              <Form.Item name="type" label="Feedback type" rules={[{ required: true }]}><Select options={[{ value: 'problem', label: 'Report a problem' }, { value: 'annotation', label: 'Annotation or resource question' }, { value: 'suggestion', label: 'Feature suggestion' }, { value: 'other', label: 'Other' }]} /></Form.Item>
              <Form.Item name="replyEmail" label="Reply email" rules={[{ type: 'email', message: 'Enter a valid email address.' }]}><Input type="email" maxLength={254} autoComplete="email" /></Form.Item>
            </div>
            <Form.Item name="subject" label="Subject" rules={[{ required: true, whitespace: true, message: 'Enter a subject.' }]}><Input maxLength={120} /></Form.Item>
            {type === 'problem' && <Form.Item name="taskId" label="Task ID"><Input maxLength={64} /></Form.Item>}
            {type === 'annotation' && <><div className="contact-field-pair"><Form.Item name="assembly" label="Input assembly"><Select allowClear options={['GRCh37', 'GRCh38', 'T2T-CHM13v2.0', 'Other'].map(value => ({ value, label: value }))} /></Form.Item><Form.Item name="resource" label="Annotation resource"><Input maxLength={120} /></Form.Item></div><Form.Item name="recordId" label="Reference record ID"><Input maxLength={200} /></Form.Item></>}
            <Form.Item name="message" label="Message" rules={[{ required: true, whitespace: true, message: 'Enter your message.' }]}><Input.TextArea rows={5} maxLength={4000} showCount placeholder={type === 'problem' ? 'What did you do? What did you expect? What happened instead?' : undefined} /></Form.Item>
            <p className="contact-privacy">Please do not include patient identifiers, private variant files, or confidential result links.</p>
            <p className="contact-muted contact-retention">Submitted messages and optional contact details are stored on this deployment for up to {settings.retentionDays} days. Only the deployment administrators can access them.</p>
            {error && <Alert className="contact-submit-error" type="error" showIcon message={error} />}
            <Button type="primary" htmlType="submit" aria-label="Send feedback" icon={<SendOutlined aria-hidden />} loading={sending}>Send feedback</Button>
          </Form>}
        <p className="contact-direct-email"><MailOutlined /> You can also <a href={`mailto:${EMAIL}`}>email the SVLink team</a>.</p>
      </section>
    </div>
    <section className="contact-team" aria-labelledby="contact-team-title">
      <h2 id="contact-team-title">SVLink team</h2>
      <div className="contact-member-grid">{members.map(member => <article key={member.name} className="contact-member"><img src={member.photo} alt={member.name} width="240" height="300" loading="lazy" /><h3>{member.name}</h3><p>{member.roles.map(role => <span key={role}>{role}</span>)}</p></article>)}</div>
    </section>
  </div>;
}
