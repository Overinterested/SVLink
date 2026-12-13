import { useState } from 'react';
import { Alert, Button, Space, Typography } from 'antd';
import { Link, useNavigate } from 'react-router-dom';
import { taskService } from '../services/taskService';

const { Paragraph, Title } = Typography;
const referenceStart = 73_330_452;
const referenceEnd = 74_728_173;
const inputStart = 74_000_000;
const inputEnd = 74_400_000;
const overlap = Math.min(inputEnd, referenceEnd) - Math.max(inputStart, referenceStart);
const referenceLength = referenceEnd - referenceStart;
const format = (value: number) => value.toLocaleString('en-US');
const bedUrl = `${import.meta.env.BASE_URL}help/wbs-example.bed`;

export default function WilliamsBeurenExample() {
  const navigate = useNavigate();
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  async function runExample() {
    setRunning(true);
    setError('');
    try {
      const catalog = await taskService.getAnnotationResources();
      const resources = ['clingen_cnv', 'gene'].map(id =>
        catalog.find(item => item.id === id && item.assembly === 'GRCh38' && item.available));
      if (resources.some(item => !item)) {
        throw new Error('Running this example requires GRCh38 ClinGen recurrent CNV and GENCODE.');
      }
      const response = await fetch(bedUrl);
      if (!response.ok) throw new Error('The example BED could not be loaded.');
      const upload = await taskService.uploadFile(new File([await response.blob()], 'wbs-example.bed'));
      const task = await taskService.submitAnnotateTask({
        inputFileIds: [upload.fileId],
        parameters: { assembly: 'GRCh38', annotation_resources: resources.map(item => item!.id) },
      });
      navigate(`/monitor/${task.taskId}`);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The example could not be submitted.');
    } finally {
      setRunning(false);
    }
  }

  return <section aria-labelledby="wbs-example-title">
    <Title level={4} id="wbs-example-title">Williams–Beuren syndrome region</Title>
    <Paragraph>A synthetic GRCh38 BED interval overlaps the ClinGen 7q11.23 recurrent CNV region and the GENCODE gene <a href="https://www.ensembl.org/Homo_sapiens/Gene/Summary?g=ENSG00000049540">ELN</a>.</Paragraph>
    <div className="help-table-wrap">
      <table>
        <caption>Matched intervals (BED coordinates, zero-based and end-exclusive)</caption>
        <thead><tr><th scope="col">Record</th><th scope="col">Contig</th><th scope="col">Start</th><th scope="col">End</th></tr></thead>
        <tbody>
          <tr><th scope="row">Input interval</th><td>chr7</td><td>{format(inputStart)}</td><td>{format(inputEnd)}</td></tr>
          <tr><th scope="row"><a href="https://search.clinicalgenome.org/kb/gene-dosage/region/ISCA-37392">ClinGen ISCA-37392</a></th><td>chr7</td><td>{format(referenceStart)}</td><td>{format(referenceEnd)}</td></tr>
        </tbody>
      </table>
    </div>
    <figure className="help-example-track">
      <figcaption>Intervals drawn to scale across the ClinGen region</figcaption>
      <div><span>Input interval</span><div aria-hidden="true"><i style={{ marginLeft: `${100 * (inputStart - referenceStart) / referenceLength}%`, width: `${100 * overlap / referenceLength}%` }} /></div></div>
      <div><span>ClinGen region</span><div aria-hidden="true"><i /></div></div>
    </figure>
    <Paragraph><strong>{format(overlap)} bp overlap</strong> ({(100 * overlap / (inputEnd - inputStart)).toFixed(0)}% of the input interval and {(100 * overlap / referenceLength).toFixed(2)}% of the ClinGen region). The input has no assigned SV type. Clinical interpretation requires the actual SV type, full interval and supporting evidence.</Paragraph>
    <Paragraph>The saved values use ClinGen recurrent CNV v2.1 and GENCODE v50. Run the BED with installed GRCh38 releases, then open the ClinGen match in Variant explorer. You can also upload the BED from <Link to="/submit/annotate">Annotation</Link>.</Paragraph>
    {error && <Alert type="error" showIcon message={error} />}
    <Space wrap>
      <Button type="primary" loading={running} onClick={() => void runExample()}>Run WBS example</Button>
      <Button href={bedUrl} download>Download example BED</Button>
    </Space>
  </section>;
}
