"""Refresh generated report presentation without reparsing task data."""
import argparse
import json
from pathlib import Path


def refresh(output):
    source = Path(__file__).parent
    names = {'overview': 'overview.json', 'resources': 'resources.json', 'manifest': 'manifest.json', 'figures': 'figures.json'}
    payload = {key: json.loads((output / 'data' / name).read_text(encoding='utf-8')) for key, name in names.items()}
    embedded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    html=(source / 'report_template.html').read_text(encoding='utf-8').replace('__SVLINK_EMBEDDED_DATA__', embedded)
    if payload['manifest'].get('savedExample'):
        html = html.replace('<h1>SVLink</h1>', '<h1>SVLink Example</h1>').replace('<title>SVLink · SV annotation report</title>', '<title>SVLink Example</title>')
        html = html.replace('<p>Structural variant annotation</p>',
                            '<p>2,000 example SVs · GRCh38</p>'
                            '<p><a href="annotation-example.vcf" download>Download example VCF</a></p>')
    if (output/'assets/loci-index.js').is_file():
        html=html.replace('<script src="assets/report.js"></script>','<script src="assets/loci-index.js"></script><script src="assets/report.js"></script>')
    if (output / 'assets/gene-evidence.js').is_file() and 'assets/gene-evidence.js' not in html:
        html = html.replace('<script src="assets/report.js"></script>',
                            '<script src="assets/gene-evidence.js"></script><script src="assets/report.js"></script>')
    if payload['manifest'].get('storageSchemaVersion') in (4,5) or payload['manifest'].get('textExportsAvailable') is False:
        html=html.replace(' · <a href="../text/annotation-hits.tsv.gz" download>Download annotation hits (TSV.gz)</a>','')
    (output / 'index.html').write_text(html, encoding='utf-8')
    for name in ('report.css', 'report.js', 'attribute-export.js', 'genome-locus.js', 'reference-locus.js'):
        (output / 'assets' / name).write_text((source / name).read_text(encoding='utf-8'), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    refresh(parser.parse_args().output)
