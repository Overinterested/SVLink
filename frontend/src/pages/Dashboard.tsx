import { ArrowRightOutlined, FileSearchOutlined, PlayCircleOutlined } from '@ant-design/icons';
import { Button, Typography } from 'antd';
import { useNavigate } from 'react-router-dom';

const svlinkHomeFigure = new URL('../assets/svlink-home-figure.png', import.meta.url).href;
const exampleReportUrl = `${import.meta.env.BASE_URL}examples/cn405-2000/index.html`;

const { Title, Paragraph } = Typography;

export default function Dashboard() {
  const navigate = useNavigate();
  return <div className="sdfa-home-v2">
    <section className="sdfa-intro-band">
      <div className="sdfa-intro-copy">
        <Title>SVLink</Title>
        <Paragraph className="sdfa-intro-description">SVLink provides structure-aware annotation, customizable filtering and interactive visualization for structural variants. Explore gene, transcript and regulatory context across multiple resources, with detailed annotations retrieved on demand. Lightweight indexed queries, tailored downloads, programmatic APIs and local deployment support efficient analysis and private-data workflows.</Paragraph>
      </div>
      <aside className="sdfa-concept-panel">
        <img className="sdfa-concept-diagram" src={svlinkHomeFigure} width={3048} height={1872} alt="Overview of the SVLink structural variant annotation and visualization workflow." />
        <div className="sdfa-concept-example"><Button type="primary" icon={<PlayCircleOutlined />} href={exampleReportUrl}>View example results</Button></div>
      </aside>
    </section>
    <section className="sdfa-service-band"><div><FileSearchOutlined /><strong>Need an existing result?</strong><span>Open a bookmarkable task URL and continue from the saved status.</span></div><Button onClick={() => navigate('/results')}>Open task monitor <ArrowRightOutlined /></Button></section>
  </div>;
}
