import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const help = readFileSync(new URL('../src/pages/Help.tsx', import.meta.url), 'utf8');
const css = readFileSync(new URL('../src/pages/Help.css', import.meta.url), 'utf8');
const deployment = readFileSync(new URL('../src/pages/LocalDeployment.tsx', import.meta.url), 'utf8');
const resources = readFileSync(new URL('../src/components/HelpResources.tsx', import.meta.url), 'utf8');

test('Help diagrams retain the supplied PNG dimensions and offer image previews', () => {
  for (const [filename, width, height] of [
    ['svevi-graphical-abstract.png', 2488, 1234],
    ['svevi-architecture.png', 1526, 1314],
  ] as const) {
    const png = readFileSync(new URL(`../public/help/${filename}`, import.meta.url));
    assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
    assert.equal(png.readUInt32BE(16), width);
    assert.equal(png.readUInt32BE(20), height);
    const image = help.split('<Image ').find(element => element.startsWith('src=') && element.split('/>')[0].includes(filename))?.split('/>')[0];
    assert.ok(image, `Help must render ${filename}`);
    assert.match(image, /alt="[^"]+"/);
    assert.match(image, /loading="lazy"/);
    assert.match(image, /\bpreview\b/);
    assert.ok(image.includes(`aspectRatio: '${width} / ${height}'`));
  }
  assert.match(css, /\.help-content \.help-diagram img\s*\{[^}]*width:\s*100%;[^}]*height:\s*auto;[^}]*max-height:\s*none;/);
  assert.match(css, /\.help-diagram-architecture\s*\{\s*max-width:\s*570px;/);
});

test('Help exposes the architecture topic and keeps the concise Task ID access rule', () => {
  assert.ok(help.includes("['architecture', 'Architecture']"));
  assert.ok(help.includes("{ id: 'architecture', content:"));
  assert.ok(help.includes('message="Keep task links private"'));
  assert.ok(help.includes('Anyone with a Task ID can view and download its results; no account is required.'));
  assert.ok(help.includes('Removing genotypes does not anonymize coordinates.'));
});

test('Help input instructions match the two supported web input assemblies', () => {
  for (const id of ['resources', 'input']) {
    const section = help.split(`{ id: '${id}', content:`)[1]?.split('</> },')[0];
    assert.ok(section, `Help must contain ${id}`);
    assert.ok(section.includes('<b>GRCh37</b>'));
    assert.ok(section.includes('<b>GRCh38</b>'));
    assert.ok(!section.includes('T2T-CHM13'), `${id} must not offer unsupported web input`);
  }
});

test('Help qualifies illustrated capabilities and distinguishes CLI from local web input', () => {
  const workflowCaption = help.split('svevi-graphical-abstract.png')[1]?.split('</figcaption>')[0];
  assert.ok(workflowCaption?.includes('Current web input is GRCh37/GRCh38'));
  assert.ok(workflowCaption?.includes('GWAS analysis is not available in this workflow'));
  assert.ok(deployment.includes('The local CLI also supports T2T-CHM13v2.0 with matching validated resources'));
  assert.ok(deployment.includes('the current web interface, including local websites, accepts only GRCh37/GRCh38'));
  assert.ok(deployment.includes('本地 CLI 也支持 T2T-CHM13v2.0'));
  assert.ok(deployment.includes('当前网页界面（包括本地网站）仅接受 GRCh37/GRCh38'));
});

test('resource help separates provider sources and SVEvi downloads without a redundant status column', () => {
  assert.ok(resources.includes("title: 'Source'"));
  assert.ok(resources.includes("title: 'SVEvi Downloads'"));
  assert.ok(!resources.includes("title: 'Status'"));
  assert.ok(resources.includes('resourceVersionLabel(item)'));
  for (const source of [help, deployment, resources]) {
    assert.ok(!/\bECC\b/.test(source), 'public Help terminology must be SVEvi Format');
  }
  assert.ok(resources.includes('redistribution'));
  assert.ok(resources.includes('resourceDistribution(item)'));
});

test('website footer links its own licence without relicensing third-party data', () => {
  const layout = readFileSync(new URL('../src/components/Layout/AppLayout.tsx', import.meta.url), 'utf8');
  assert.ok(layout.includes('https://creativecommons.org/licenses/by-sa/4.0/'));
  assert.ok(layout.includes('Third-party resources retain their original terms.'));
});

test('download checksums identify the downloaded archive, never the underlying reference file', () => {
  assert.ok(resources.includes("test(item.downloadSha256 ?? '')"));
  assert.ok(resources.includes('<summary>Archive SHA-256</summary>'));
  assert.ok(!resources.includes('item.sha256'));
});

test('local deployment guides consistently target the matching 1.0.4 bundle', () => {
  for (const method of ['', '.docker']) for (const language of ['en', 'zh-CN']) {
    const guide = readFileSync(new URL(`../../env/local_site${method}.${language}.md`, import.meta.url), 'utf8');
    assert.ok(guide.includes('svevi-local-site-1.0.4.tar.gz'));
    assert.ok(guide.includes('/svevi-local-site/1.0.4/download'));
    assert.ok(!guide.includes('svevi-local-site-1.0.1'));
    assert.ok(!guide.includes('svevi-local-site-1.0.2'));
    assert.ok(guide.includes('backend/libs/ecc-alpha-5.1.jar'), 'literal dependency names remain valid');
  }
  assert.ok(deployment.includes('Install svevi-local=1.0.4 from Anaconda.org for the CLI and resource manager'));
});
