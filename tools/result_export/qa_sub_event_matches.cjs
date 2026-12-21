const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {pathToFileURL} = require('node:url');

const output = fs.mkdtempSync(path.join(os.tmpdir(), 'svlink-offline-matches-'));
const put = (name, text) => {
  const file = path.join(output, name);
  fs.mkdirSync(path.dirname(file), {recursive: true});
  fs.writeFileSync(file, text);
};
const asset = (name, global, data) => put('assets/' + name, 'window.' + global + '=' + JSON.stringify(data));
const point = (chrom, start) => ({chrom, start, end: start});
const resources = [
  {id: 'gwas', name: 'GWAS', assembly: 'GRCh38', annotationKind: 'point'},
  {id: 'interval', name: 'Intervals', assembly: 'GRCh38', annotationKind: 'interval'},
];
const definitions = [
  ['point1', 'rs1', 'GWAS', 'gwas', point('1', 25), ['1', '2']],
  ['point2', 'rs1', 'GWAS', 'gwas', point('1', 25), ['1']],
  ['point3', 'rs2', 'GWAS', 'gwas', point('2', 150), ['3']],
  ['point4', 'rs3', 'GWAS', 'gwas', point('2', 150), [null]],
  ['far', 'far', 'Intervals', 'interval', {chrom: '2', start: 100, end: 200}, ['3']],
];
const annotations = definitions.flatMap(([detailKey, recordId, resource, resourceId, , events]) =>
  events.map(subEvent => ({detailKey, recordId, resource, resourceId, subEvent,
    detailAsset: 'assets/details.js', overlap: {bp: null, status: 'interval_metric_not_applicable'}})));
const details = Object.fromEntries(definitions.map(([key, recordId, resource, resourceId, referenceCoordinates]) =>
  [key, {recordId, resource, resourceId, referenceCoordinates,
    referenceType: resourceId === 'gwas' ? 'SNP' : 'DUP',
    parsedAttributes: {SNPS: recordId, 'DISEASE/TRAIT': key}}]));
const variant = {id: 'Breakends', variantKey: 'v1', ordinal: 1, ...point('1', 25), type: 'BND', length: 1,
  subEvents: [{subEvent: '1', ...point('1', 25), type: 'BND'},
    {subEvent: '2', ...point('1', 25), type: 'BND'},
    {subEvent: '3', ...point('2', 150), type: 'BND'}], annotations};
const embedded = {overview: {variantCount: 1, annotationResources: ['GWAS', 'Intervals'], svTypeCounts: {BND: 1}}, resources,
  manifest: {reportSchemaVersion: 2, offlineExplorerAvailable: true}};
put('index.html', fs.readFileSync(path.join(__dirname, 'report_template.html'), 'utf8').replace('__SVLINK_EMBEDDED_DATA__', JSON.stringify(embedded)));
for (const file of ['report.js', 'report.css', 'attribute-export.js', 'reference-locus.js', 'genome-locus.js']) {
  put('assets/' + file, fs.readFileSync(path.join(__dirname, file)));
}
asset('variant-index.js', '__SVLINK_VARIANT_INDEX__', [['v1', 1, 'Breakends', '1', 25, 25, 'BND', 1, null, null, ['GWAS', 'Intervals'], []]]);
asset('variants/000000.js', '__SVLINK_VARIANT_CHUNKS__', {0: {v1: variant}});
asset('entities-data.js', '__SVLINK_ENTITIES__', {genes: []});
asset('details.js', '__SVLINK_ANNOTATION_DETAILS__', details);

(async () => {
  let browser;
  try {
    browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE});
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(pathToFileURL(path.join(output, 'index.html')).href);
    await page.getByRole('button', {name: 'Variant explorer'}).click();
    await page.getByRole('button', {name: '+1 more', exact: true}).click();
    await page.locator('#pointTable tbody tr').nth(3).waitFor();
    assert.equal(await page.locator('#pointTable tbody tr').count(), 4);
    assert.equal(await page.locator('#pointTable').getByRole('button', {name: 'rs1', exact: true}).count(), 2);
    await page.locator('#pointTable').getByRole('button', {name: 'rs1', exact: true}).first().click();
    assert.deepEqual(await page.locator('[data-match-event]').allTextContents(), ['1 · 1:25–25', '2 · 1:25–25']);
    await page.locator('[data-match-event]').nth(1).click();
    await page.getByText('Original resource attributes', {exact: true}).waitFor();
    assert.match(await page.locator('#referenceSummary').innerText(), /Matched input event\s+2 · 1:25–25/);
    await page.getByRole('button', {name: 'Back to association table'}).click();
    await page.locator('#pointTable').getByRole('button', {name: 'rs1', exact: true}).nth(1).click();
    await page.getByText('point2', {exact: true}).waitFor();
    await page.getByRole('button', {name: 'Back to association table'}).click();
    await page.locator('#pointTable').getByRole('button', {name: 'rs3', exact: true}).click();
    await page.getByText('point4', {exact: true}).waitFor();
    assert.match(await page.locator('#referenceSummary').innerText(), /Matched input event\s+Coordinates unavailable/);
    await page.keyboard.press('Escape');
    await page.getByRole('button', {name: 'Genome locus for Breakends'}).click();
    await page.locator('[data-genome-record="far"] text').first().click();
    await page.getByText('Original resource attributes', {exact: true}).waitFor();
    assert.match(await page.locator('#referenceSummary').innerText(), /Matched input event\s+3 · 2:150–150/);
    assert.equal(await page.locator('#referenceOverlapBp').innerText(), '1 bp');
    assert.deepEqual(errors, []);
    console.log('Offline point identity, same-position sub-events, remote locus, and historical detail passed');
  } finally {
    await browser?.close();
    fs.rmSync(output, {recursive: true, force: true});
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
