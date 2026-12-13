"""Save a complete interactive example independently of task/export retention."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys


def publish(report, vcf, output):
    if output.exists():
        raise ValueError('Example destination already exists: ' + str(output))
    manifest = json.loads((report / 'data/manifest.json').read_text())
    if not manifest.get('offlineExplorerAvailable'):
        raise ValueError('A complete interactive HTML export is required')
    expected = [line.split('\t')[2] for line in vcf.read_text().splitlines()
                if line and not line.startswith('#')]
    raw_index = (report / 'assets/variant-index.js').read_text()
    index = json.loads(raw_index.split('=', 1)[1].strip().rstrip(';'))
    if len(expected) != 2000 or [row[2] for row in index] != expected:
        raise ValueError('Saved report does not match the fixed 2,000-SV input')

    def public_metadata(value):
        if isinstance(value, dict):
            return {key: public_metadata(item) for key, item in value.items()}
        if isinstance(value, list):
            return [public_metadata(item) for item in value]
        if isinstance(value, str) and value.startswith(('/Users/', '/home/')):
            return Path(value).name
        return value

    stage = output.with_name(output.name + '.building')
    shutil.copytree(report, stage)
    for name in ('manifest.json', 'resources.json', 'overview.json', 'figures.json'):
        path = stage / 'data' / name
        data = public_metadata(json.loads(path.read_text()))
        if name == 'manifest.json':
            data.pop('taskId', None)
            if isinstance(data.get('resultWriter'), dict):
                data['resultWriter'].pop('taskId', None)
            data['analysisScope'] = {
                'status': 'fixed_example',
                'description': 'A saved example with a fixed resource snapshot.'}
            data['sourceVcf'] = 'annotation-example.vcf'
            data.pop('sourceAnnotation', None)
            data['textExportsAvailable'] = False
            data['savedExample'] = True
        elif name == 'overview.json':
            data.pop('taskId', None)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    shutil.copy2(vcf, stage / 'annotation-example.vcf')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'result_export'))
    from refresh_report_assets import refresh
    refresh(stage)
    summary = {
        'records': len(expected), 'assembly': 'GRCh38',
        'inputSha256': hashlib.sha256(vcf.read_bytes()).hexdigest(),
        'annotationHits': json.loads((stage / 'data/overview.json').read_text()).get('annotationHitCount'),
        'retention': 'static_example_independent_of_task_retention',
        'geneLocusLimitations': 'Ambiguous cross-resource gene aliases have no '
                                'portable locus model; annotation records remain available.'}
    (stage / 'example.json').write_text(json.dumps(summary, indent=2) + '\n')
    stage.rename(output)
    print(json.dumps(summary, indent=2))
    print('Saved example:', output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--vcf', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    publish(args.report, args.vcf, args.output)
