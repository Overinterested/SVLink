import { useEffect, useState } from 'react';
import { Alert, Collapse, Image, Input, Table, Typography } from 'antd';
import { Link, useLocation } from 'react-router-dom';
import { ArrowLeftOutlined, ArrowRightOutlined, SearchOutlined } from '@ant-design/icons';
import { DEFAULT_SVLINK_CONFIG, getSystemConfig, type SvlinkPublicConfig } from '../services/systemConfigService';
import LocalDeployment from './LocalDeployment';
import BenchmarkDownloads from '../components/BenchmarkDownloads';
import HelpResources from '../components/HelpResources';
import WilliamsBeurenExample from '../components/WilliamsBeurenExample';
import { formatLimitBytes, formatLimitCount, formatLimitLength } from '../utils/limitFormatting';
import './Help.css';

const { Title, Paragraph } = Typography;
const media = `${import.meta.env.BASE_URL}help/`;
const groups = [
  { title: 'About SVLink', topics: [['overview', 'Introduction'], ['architecture', 'Architecture'], ['resources', 'Resources & assemblies'], ['licenses', 'Licenses'], ['privacy', 'Data & access'], ['limits', 'Limits & retention']] },
  { title: 'Tutorial', topics: [['examples', 'Worked examples'], ['benchmarks', 'HG002 benchmarks'], ['start', 'Start an analysis'], ['input', 'Prepare input'], ['evidence', 'Read the evidence'], ['overlap', 'Understand overlap'], ['exports', 'Export results'], ['deployment', 'Local deployment'], ['troubleshooting', 'Troubleshooting'], ['glossary', 'Glossary']] },
];
const topics = groups.flatMap(group => group.topics);
const glossary = [
  ['SV', 'Structural variant. One input record may describe multiple genomic events.'],
  ['DEL / DUP / INV / INS / CNV', 'Deletion / duplication / inversion / insertion / copy-number variant.'],
  ['Assembly / contig', 'A reference genome version / a named sequence within it. Coordinates from different assemblies are not interchangeable.'],
  ['AF', 'Allele frequency reported by the source. Reference AF describes that source population, not your input SV. Zero differs from missing.'],
  ['FILTER / QUAL', 'Caller filter labels / quality value. PASS differs from an unassessed dot. Quality scores are not comparable across all callers.'],
  ['Reference record', 'An entry in a selected annotation resource. Several entries can match one input SV.'],
  ['Retained match', 'An association meeting the task’s matching rules; not a clinical classification.'],
  ['SVLink Format / SQLite', 'Compressed, indexed reference-resource storage / the task index used for queries and exports. Neither is needed to read a TSV.'],
  ['SHA-256', 'A file identity checksum; it does not establish biological accuracy.'],
];

export default function Help() {
  const [limits, setLimits] = useState<SvlinkPublicConfig>(DEFAULT_SVLINK_CONFIG);
  const [query, setQuery] = useState('');
  const { hash } = useLocation();
  const activeId = topics.some(([id]) => hash === `#help-${id}`) ? hash.slice(6) : 'overview';
  const activeIndex = topics.findIndex(([id]) => id === activeId);
  const activeGroup = groups.find(group => group.topics.some(([id]) => id === activeId))!;
  useEffect(() => { window.scrollTo(0, 0); }, [activeId]);
  useEffect(() => { void getSystemConfig().then(setLimits); }, []);
  const sections = [
    { id: 'overview', content: <>
      <Paragraph>SVLink brings structural variant annotation and visual inspection into one workflow. Compare your SV coordinates with reference SVs, genes, regulatory intervals and genomic context, then inspect the evidence behind each match.</Paragraph>
      <figure className="help-diagram"><Image src={`${media}svlink-graphical-abstract.png`} alt="SVLink workflow connecting versioned reference resources, indexed SV annotation, evidence browsing and export" style={{ aspectRatio: '2488 / 1234' }} loading="lazy" preview /><figcaption>Resource examples are illustrative and installation-dependent. Current web input is GRCh37/GRCh38; GWAS analysis is not available in this workflow.</figcaption></figure>
      <Title level={4}>From a match to its evidence</Title>
      <ul><li><b>Inspect individual reference records.</b> Open a real record ID to see source attributes and compare its interval with your SV in Genome locus, including overlap length.</li><li><b>Keep results at the right level.</b> Distinguish input SVs, reference records and annotation hits, with assembly, resource version and matching rules available for interpretation.</li><li><b>Export the evidence you need.</b> Select resource attributes as separate TSV.gz columns, or download every matched record for one SV and resource. Filtered HTML packages support portable review within export budgets.</li><li><b>Choose where analysis runs.</b> Use an installed website or run a private local instance with your own data and validated resource versions. Local installation keeps input and result files on your computer.</li></ul>
      <Title level={4}>Scope of the analysis</Title>
      <Paragraph>SVLink reports reference evidence. Coordinate overlap alone does not establish allele identity, functional damage or pathogenicity. Genotype, carrier, family, de novo and GWAS analyses are outside this annotation workflow.</Paragraph>
      <Paragraph>Start with the <Link to="#help-start">analysis tutorial</Link>, or follow <Link to="#help-deployment">local deployment</Link> to run the full website on your own workstation.</Paragraph>
    </> },
    { id: 'architecture', content: <>
      <Paragraph>The browser submits tasks and retrieves evidence through the web API. Annotation queries versioned reference resources, while task indexes and report files support browsing, visualization and export.</Paragraph>
      <figure className="help-diagram help-diagram-architecture"><Image src={`${media}svlink-architecture.png`} alt="SVLink server architecture linking the React interface, REST API, annotation and report preparation, and resource and result storage" style={{ aspectRatio: '1526 / 1314' }} loading="lazy" preview /><figcaption>Server architecture from task submission to indexed results and report files. Database and proxy choices depend on the installation.</figcaption></figure>
      <Paragraph>For workstation setup and local storage requirements, follow <Link to="#help-deployment">local deployment</Link>.</Paragraph>
    </> },
    { id: 'resources', content: <>
      <Paragraph>Web annotation accepts input declared as <b>GRCh37</b> or <b>GRCh38</b>. Resources must be installed and validated for that same assembly. Selecting an assembly does not lift coordinates between genomes.</Paragraph>
      <div className="help-table-wrap"><table><caption>Reference evidence by resource type</caption><thead><tr><th>Resource type</th><th>What it helps you inspect</th></tr></thead><tbody><tr><td>Known SVs</td><td>Reported reference variants and available population attributes. An overlap is not proof of the same allele.</td></tr><tr><td>Genes and transcripts</td><td>Gene context and transcript structure when a compatible locus index is installed.</td></tr><tr><td>Regulatory and genomic intervals</td><td>Overlapping regulatory elements, repeats, segmental duplications or other installed interval annotations.</td></tr><tr><td>Single-site associations</td><td>Published GWAS Catalog associations at reference positions matched by the SV’s intervals or breakpoints.</td></tr><tr><td>Conservation scores</td><td>Reference sequence conservation at each queried interval or breakpoint.</td></tr></tbody></table></div>
      <Paragraph>The Annotation page lists the resources available in this installation; names, versions and coverage may differ between installations. Check Resource execution in each completed task. A missing or failed resource is not negative biological evidence.</Paragraph>
      {activeId === 'resources' && <HelpResources />}
      <Title level={4}>Notes on data use</Title>
      <ul>
        <li>gnomAD releases its primary data under CC0 1.0. Some fields come from other sources and carry separate terms. <a href="https://raw.githubusercontent.com/broadinstitute/gnomad-browser/main/browser/about/policies/terms.md">gnomAD terms</a></li>
        <li>The curated GWAS Catalog associations in SVLink are available under the EMBL-EBI terms of use. <a href="https://www.ebi.ac.uk/gwas/docs/faq/">GWAS Catalog terms</a></li>
        <li>The gene evidence filter uses Open Targets Platform 26.09 (CC0 1.0). The platform lists terms for the contributing sources on its licence page. <a href="https://platform-docs.opentargets.org/licence">Open Targets licence</a></li>
      </ul>
      <Paragraph>For gene and transcript lookups, also select a gene model resource. Conservation scores cover only bases present in the source track.</Paragraph>
      <Paragraph>Local reference data use compressed, indexed resources in SVLink Format. Shared gene models and on-demand detail loading support repeated inspection without embedding every reference attribute in the initial page. Performance still depends on input size, selected resources and local hardware.</Paragraph>
    </> },
    { id: 'licenses', content: <>
      <Title level={4}>Website access</Title>
      <Paragraph>SVLink may be used free of charge for non-commercial research and education without registration. Third-party data and bundled tools remain subject to their own terms.</Paragraph>
      <Title level={4}>Source code, documentation and tools</Title>
      <Paragraph><a href="https://github.com/Overinterested/SVLink">SVLink source code and documentation</a> are licensed under <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>, except where a file states otherwise.</Paragraph>
      <Paragraph>The website uses <a href="https://github.com/facebook/react/blob/main/LICENSE">React</a> and <a href="https://github.com/ant-design/ant-design/blob/master/LICENSE">Ant Design</a> (MIT), <a href="https://github.com/spring-projects/spring-boot/blob/main/LICENSE.txt">Spring Boot</a> (Apache 2.0), <a href="https://docs.python.org/3/license.html">Python</a> (PSF license), and <a href="https://www.sqlite.org/copyright.html">SQLite</a> (public domain). License terms for the bundled SDFA 5.0 and reference-reader binaries are pending confirmation.</Paragraph>
      <Title level={4}>Annotation data</Title>
      <Paragraph>See <Link to="#help-resources">Resources &amp; assemblies</Link> for each resource’s version, data-use terms and permitted downloads.</Paragraph>
    </> },
    { id: 'benchmarks', content: <BenchmarkDownloads /> },
    { id: 'examples', content: <>
      <Paragraph>To reproduce the performance experiments, download the <Link to="#help-benchmarks">HG002 benchmark inputs</Link>.</Paragraph>
      <WilliamsBeurenExample />
      <Title level={4} style={{ marginTop: 24 }}>Population SV example</Title>
      <Paragraph><a href={`${import.meta.env.BASE_URL}examples/cn405-2000/index.html`}>Open the saved interactive report</a> for 2,000 GRCh38 SVs annotated against a snapshot of 19 resources.</Paragraph>
    </> },
    { id: 'start', content: <>
      <Paragraph>Inspect structural variant coordinates against installed reference resources, review individual matches and download evidence. An overlap does not establish allele identity, functional damage or pathogenicity.</Paragraph>
      <ol><li><a href={`${import.meta.env.BASE_URL}examples/cn405-2000/index.html`}>View the saved example results</a>: 2,000 SVs randomly sampled once from CN405 (GRCh38; no genotypes or sample columns), annotated against a fixed snapshot of 19 resources. The saved report is independent of ordinary task expiration. Some genes lack a transcript model in the saved report. Their annotation records remain available. To run the same input again with currently available resources, <Link to="/submit/annotate">open Annotation</Link> and choose <b>Run GRCh38 example</b>. <a href={`${media}annotation-example.vcf`} download>Download the same example VCF</a>. For your own analysis, upload one VCF or BED.</li>
        <li>For your own file, select the assembly used to create it and choose matching resources. Changing this selection does not convert coordinates. If you chose the built-in example, skip these settings and wait for its preset task.</li>
        <li>Adjust known-SV matching rules if needed and submit. Save the Task ID or bookmark the monitor. Queued means waiting for capacity; Running means processing.</li>
        <li>Open the completed results and check <b>Input Summary</b> before interpreting charts. Filtering can reduce the analysis count.</li>
        <li>Open <b>Variant explorer</b>, click a reference ID or <b>+N more</b>, then download the required evidence before expiry.</li></ol>
      <Paragraph>To return later, open <Link to="/results">Results</Link> and enter your Task ID. Completed with resource errors requires checking individual resource status; it does not mean every resource succeeded.</Paragraph>
    </> },
    { id: 'input', content: <>
      <Paragraph>Accepted web uploads: <code>.vcf</code>, <code>.vcf.gz</code>, <code>.vcf.bgz</code> and uncompressed <code>.bed</code>. Separate fields with tabs. VCF may contain samples, but FORMAT, sample columns and sample metadata are discarded without genotype interpretation. Carrier, family, de novo and GWAS analyses are not provided here.</Paragraph>
      <Paragraph>Select <b>GRCh37</b> or <b>GRCh38</b> to match your input. Only matching installed resources can be selected. No automatic liftover is performed. If resources are unavailable, ask the administrator to install and validate them; renaming a chromosome does not convert assemblies.</Paragraph>
      <div className="help-table-wrap"><table><caption>Coordinate conventions</caption><thead><tr><th>Format</th><th>Convention</th><th>Equivalent example</th></tr></thead><tbody><tr><td>VCF / normalized results</td><td>1-based, inclusive</td><td>POS=100, END=200</td></tr><tr><td>BED</td><td>0-based, end excluded</td><td>chr1 99 200</td></tr></tbody></table></div>
      <Paragraph>This interval contains 101 bases. BED without a supported explicit type mapping is UNKNOWN; a region alone does not identify a deletion. Use a single ALT per VCF record. Supported complex-event handling depends on the installed parser/caller profile; the validated shared-resource profile rejects BND/TRA and multi-ALT. Do not flatten complex events into arbitrary deletions.</Paragraph>
      <details><summary>One-record synthetic input examples</summary><pre>{'##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t10000\texample_del\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=10100'}</pre><p><a href={`${media}example.vcf`} download>Download VCF</a> · <a href={`${media}example.bed`} download>Download BED</a></p><p>These artificial coordinates can be used to exercise any selected assembly; they are not lifted versions of one biological variant. Each file contains one record. The BED represents the same numeric region but has no DEL type. Positive matches depend on installed resources.</p></details>
    </> },
    { id: 'limits', content: <>
      <Paragraph>Only the first <b>{formatLimitCount(limits.maxInputRecords)}</b> input records are considered. The web server excludes VCF records with positions it cannot annotate as intervals, such as a breakend at position 0. It then removes records longer than <b>{formatLimitLength(limits.maxSvLengthBp)}</b>, without replacement from later records. Review Input Summary for the final count and last included SV ID.</Paragraph>
      <dl className="help-limits"><div><dt>Upload size</dt><dd>Less than {formatLimitBytes(limits.maxUploadBytes, 'decimal')}</dd></div><div><dt>Decoded input budget</dt><dd>{formatLimitBytes(limits.maxDecompressedBytes)} uncompressed</dd></div><div><dt>Maximum page size</dt><dd>{formatLimitCount(limits.maxPageSize)} rows</dd></div><div><dt>Task retention</dt><dd>{limits.retentionDays} {limits.retentionDays === 1 ? 'day' : 'days'}</dd></div><div><dt>Prepared exports</dt><dd>{limits.exportRetentionHours} {limits.exportRetentionHours === 1 ? 'hour' : 'hours'}</dd></div><div><dt>TSV stream budget</dt><dd>{formatLimitCount(limits.streamExportMaxRows)} rows; {formatLimitBytes(limits.streamExportMaxUncompressedBytes)} uncompressed; {limits.streamExportTimeoutSec.toLocaleString('en-US')} seconds</dd></div></dl>
      <Paragraph type="secondary">Values use deployment settings when available, otherwise application defaults. Cleanup runs periodically, so removal can occur after scheduled expiry. Task cancellation, retention extension and deletion are not available through this interface.</Paragraph>
    </> },
    { id: 'evidence', content: <>
      <div className="help-table-wrap"><table><caption>Counts have different units</caption><thead><tr><th>Result</th><th>Meaning</th></tr></thead><tbody><tr><td>SVs</td><td>Analyzed input records after selection and filtering.</td></tr><tr><td>Annotation hits</td><td>Retained input-to-reference associations; one SV can contribute many hits.</td></tr><tr><td>Known SV records / Genes overlapped</td><td>Reference records / genes summarized across the task, not affected people or pathogenic SVs.</td></tr><tr><td>PASS records</td><td>Input FILTER is PASS. Missing or dot is unassessed, not PASS or failed.</td></tr></tbody></table></div>
      <Paragraph>For example, three input SVs may match five reference entries; two SVs may overlap the same gene. Click a reference ID to compare that one record with the input in <b>Genome locus</b>, and inspect its attributes, assembly and version. Details load on demand. Gene/transcript models require a locus index; an unavailable model does not imply no gene overlap.</Paragraph>
      <Paragraph><b>+N more</b> opens only that resource’s additional matches. Each ID opens its own detail. Scroll horizontally for wide tables. The window is paginated; its Export All covers all matches in that scope.</Paragraph>
      <Paragraph><b>No overlap</b> means no retained match under the task’s rules. <b>Not selected</b>, <b>Not assessed</b>, unavailable and failed must not be read as zero evidence. Annotated SVs only can leave the count unchanged if a broad resource such as cytoband covers every input.</Paragraph>
      <Paragraph>The explorer keeps one row per input SV. For records with multiple sub-events, matching uses each interval or breakpoint separately. Conservation scores describe covered reference bases. The conservation summary counts SVs and sub-events separately, so one covered breakpoint can contribute to an SV with partial evidence.</Paragraph>
      <Paragraph>Input AF, when present, comes from VCF INFO/AF; it is not estimated from discarded genotypes. A missing AF remains unavailable rather than zero.</Paragraph>
      <figure><Image src={`${media}reference-detail.png`} alt="Synthetic input compared with one reference interval and its source attributes" loading="lazy" /><figcaption>Local synthetic-input example. Resource availability and values vary by installation.</figcaption></figure>
    </> },
    { id: 'overlap', content: <>
      <Paragraph>For inclusive intervals: overlap = max(0, min(input end, reference end) − max(input start, reference start) + 1). Input fraction divides overlap by input length; reference fraction divides by reference length. Reciprocal overlap is the smaller of those fractions.</Paragraph>
      <pre>{'Input:      100–200  (101 bp)\nReference:  150–249  (100 bp)\nOverlap:     51 bp\nInput fraction: 51/101 ≈ 0.505\nReference fraction: 51/100 = 0.51\nReciprocal overlap: ≈ 0.505'}</pre>
      <Paragraph>Known-SV thresholds filter reference matches, not input rows. Interval lengths and fractions are not applicable to point-anchored associations such as insertions. Unavailable point metrics skip numeric overlap thresholds; a nonzero minimum does not automatically exclude these matches. Type matching remains separate. BND support depends on the installed parser.</Paragraph>
    </> },
    { id: 'exports', content: <>
      <Paragraph>Use <b>Gene evidence</b> to find SVs overlapping a protein-coding gene or a gene with Open Targets disease evidence. The filter uses a fixed snapshot of reviewed germline EVA and PanelApp Green evidence. The gene detail panel queries Open Targets live, so the evidence can differ from the snapshot. Interpret these associations at the gene level.</Paragraph>
      <ol><li>Apply filters in Variant explorer and wait for the matching count to update.</li><li>Click <b>Export … matching SVs</b>. Keep at least one SV column. Choose an Annotation resource and its Attributes. <b>All</b> adds that resource’s attributes; <b>Select all columns</b> selects all available columns; <b>Reset selection</b> clears them. Older results may offer sampled attribute suggestions rather than a complete list; rerun annotation for a complete field catalog.</li><li>Choose a separator, then <b>Download TSV.gz</b>. Decompress it to read the table. All pages matching current filters are included.</li></ol>
      <pre>{'SV ID\tgnomAD@ID\tgnomAD@AF\nexample_del\trecord_A,record_B\t0.1,0.3'}</pre>
      <Paragraph>One row represents one input SV. Reference values follow stable source order. Equal values from different records remain repeated; missing properties retain a <code>.</code> slot. Default separator: comma; custom separators accept up to eight characters. Embedded separator characters, backslashes and control characters are backslash-escaped. Handle escapes before splitting cells. A multi-allelic source value remains one reference value.</Paragraph>
      <Paragraph><b>Export All · TSV.gz</b> in a resource’s matched-record window writes one row per distinct source record for that SV/resource, with its available individual attributes. It has no partial-column selector. Both TSV.gz downloads stream directly; they do not create a prepared archive/checksum panel. Retry interrupted or over-budget streams and verify successful decompression before analysis.</Paragraph>
      <Paragraph><b>HTML / JSONL:</b> choose the format in the Variant explorer export controls and click Export … matching SVs; the heading’s Prepare HTML export action opens that workflow too. These formats are prepared asynchronously, with size and SHA-256 when ready. For HTML, extract the whole ZIP and open index.html, keeping adjacent assets together. A summary-only or budget-limited report is not a full interactive copy: request a smaller filtered HTML package. The online explorer remains available during task retention. Download task package is a separate archive, not the filtered HTML export.</Paragraph>
      <figure><Image src={`${media}export-columns.png`} alt="TSV.gz selector showing SV fields, resource attributes and the Download TSV.gz action" loading="lazy" /><figcaption>Column selection on a synthetic-input task. Prepared HTML uses a different workflow.</figcaption></figure>
    </> },
    { id: 'troubleshooting', content: <Collapse items={[
      {key:'queued',label:'My task is queued or failed',children:<p>Queued tasks wait for capacity; avoid repeated submissions. For a failed task, save its ID, stage, message and time for the administrator. If no records survive filtering, check lengths and the first-N rule. Do not share private input in public bug reports.</p>},
      {key:'assembly',label:'Resources are unavailable or no matches appear',children:<p>Confirm input assembly, contig names, selected resources and execution status. Check overlap/type rules. Ask the administrator to install resources for your assembly; changing an assembly label cannot fix mismatched coordinates.</p>},
      {key:'load',label:'A reference detail or result cannot load',children:<p>Use Retry where shown, then refresh. Keep the Task ID. Expired/deleted results cannot be restored by refreshing. Privately report the task, resource, record and browser message for persistent failures.</p>},
      {key:'download',label:'Download incomplete or HTML summary-only',children:<p>Retry a failed stream or reduce scope/columns if it exceeded a budget. For HTML, narrow filters and prepare again. Extract all assets; moving index.html alone breaks loading. Failed prepared exports need a new request after the underlying error is resolved.</p>},
    ]} />},
    { id: 'privacy', content: <><Alert type="info" showIcon message="Keep task links private" description="Anyone with a Task ID can view and download its results; no account is required." /><Paragraph>Removing genotypes does not anonymize coordinates. Upload only data you are authorized to share and save outputs before expiry. Resource licenses can restrict detail or portable exports even if annotation is available.</Paragraph></>},
    { id: 'deployment', content: <LocalDeployment /> },
    { id: 'glossary', content: <><Input prefix={<SearchOutlined />} aria-label="Search glossary" placeholder="Search terms" allowClear value={query} onChange={event=>setQuery(event.target.value)} /><Table size="small" pagination={false} rowKey="term" columns={[{title:'Term',dataIndex:'term',width:165},{title:'Meaning',dataIndex:'meaning'}]} dataSource={glossary.filter(row=>row.join(' ').toLowerCase().includes(query.toLowerCase())).map(([term,meaning])=>({term,meaning}))} /></>},
  ];
  const previous = topics[activeIndex - 1];
  const next = topics[activeIndex + 1];
  return <div className="sdfa-page svlink-help"><header className="help-heading"><div><div className="sdfa-eyebrow">HELP & TUTORIALS</div><Title level={2}>SVLink user guide</Title><Paragraph>From an SV file to traceable reference evidence.</Paragraph></div><Link to="/submit/annotate">Start annotation <ArrowRightOutlined /></Link></header>
    <div className="help-layout"><nav className="help-nav" aria-label="Help sections">{groups.map(group => <details key={group.title} open className="help-nav-group"><summary>{group.title}</summary><ul>{group.topics.map(([id, title]) => <li key={id}><Link to={`#help-${id}`} aria-current={activeId === id ? 'page' : undefined}>{title}</Link></li>)}</ul></details>)}</nav>
      <article className="help-content"><div className="help-breadcrumb">{activeGroup.title}<span aria-hidden="true">/</span>{topics[activeIndex][1]}</div><section id={`help-${activeId}`} key={activeId} aria-labelledby={`help-title-${activeId}`}><Title level={3} id={`help-title-${activeId}`}>{topics[activeIndex][1]}</Title>{sections.find(section => section.id === activeId)?.content}</section><nav className="help-pagination" aria-label="Previous and next topic"><div>{previous && <Link to={`#help-${previous[0]}`}><ArrowLeftOutlined /><span><small>Previous</small>{previous[1]}</span></Link>}</div><div>{next && <Link to={`#help-${next[0]}`}><span><small>Next</small>{next[1]}</span><ArrowRightOutlined /></Link>}</div></nav></article>
    </div></div>;
}
