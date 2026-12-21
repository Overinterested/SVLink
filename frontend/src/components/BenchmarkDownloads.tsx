import { DownloadOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import inputs from './hg002.json';

const code = 'https://github.com/Overinterested/SVLink/tree/main/benchmarks/hg002';
// The standalone distribution does not bundle the research inputs.
const base = import.meta.env.VITE_SVLINK_HOSTED === 'true'
  ? import.meta.env.BASE_URL : 'https://pog.fudan.edu.cn/svlink/';
const data = base + 'downloads/hg002-v1/';

function FileTable({ samples }: { samples: boolean }) {
  return <div className="help-table-wrap"><table>
    <caption>{samples ? 'Nested subsets of the cuteSV 2.0.3 callset' : 'Original HG002 callsets by caller'}</caption>
    <thead><tr><th scope="col">{samples ? 'Input records' : 'Caller'}</th>
      {!samples && <th scope="col">Input records</th>}<th scope="col">Size</th><th scope="col">Download</th></tr></thead>
    <tbody>{inputs.filter(item => item.file.startsWith('samples/') === samples).map(item => {
      const count = item.records.toLocaleString('en-US');
      return <tr key={item.file}>
        <th scope="row">{samples ? count : item.caller}</th>
        {!samples && <td>{count}</td>}
        <td>{(item.bytes / 1048576).toFixed(2)} MiB</td>
        <td><a href={data + item.file} download aria-label={'Download ' + item.caller + ', ' + count + ' records'}><DownloadOutlined /> VCF.gz</a></td>
      </tr>;
    })}</tbody>
  </table></div>;
}

export default function BenchmarkDownloads() {
  return <>
    <p>These GRCh38 callsets for HG002 (NA24385) are labelled ONT/minimap2. See the <a href="https://doi.org/10.5281/zenodo.13293672">SDFA benchmark collection</a> (W. Peng, CC BY 4.0) and <a href={code.replace('/tree/', '/blob/') + '/sources.md'}>caller references and provenance</a>. These are caller outputs, not a truth set.</p>
    <h4>Try a small input</h4>
    <p>Download the 1,000-record file, open <Link to="/submit/annotate">Annotation</Link>, select <b>GRCh38</b> and upload the compressed VCF. Choose the resources for your analysis. The benchmark retained 999 records after excluding one invalid interval.</p>
    <FileTable samples />
    <p>Subsets were sampled without replacement from chromosomes 1–22, X and Y, stratified by chromosome and SV type (seed 20261207). The smaller files are subsets of the larger ones.</p>
    <p><a href={code}>Sampling code and instructions</a> · <a href={data + 'samples/sampling-counts.tsv'} download>Stratum counts</a> · <a href={data + 'samples/source-row-index.tsv'} download>Eligible row indices</a></p>
    <h4>Compare callers</h4>
    <p>Counts below include all input records. The benchmark considered at most the first 50,000 rows per file, then excluded invalid intervals and events longer than 1 Mb. The upload step discards sample columns and FORMAT fields.</p>
    <FileTable samples={false} />
    <p>Check downloaded files against the <a href={data + 'SHA256SUMS'} download>SHA-256 manifest</a>. The <a href={data + 'source/SHA256SUMS'} download>caller checksums</a> and <a href={data + 'samples/SHA256SUMS'} download>subset checksums</a> use filenames relative to each directory.</p>
    <h4>Benchmark settings</h4>
    <p>All ten callsets used Baseline-27. Each subset was tested once per panel. The 30-resource panel added GWAS Catalog, phyloP100way and phastCons100way. Compare the <a href={code.replace('/tree/', '/blob/') + '/panels.tsv'}>benchmark versions and panel membership</a> with the <Link to="#help-resources">installed resource versions and terms</Link>.</p>
    <p>The <a href={code.replace('/tree/', '/blob/') + '/runs.tsv'}>benchmark runs</a> used a limit of three resource workers per annotation job and a 20 GiB Java heap limit. This is not a limit on process RSS. Performance depends on the installation and workload.</p>
  </>;
}
