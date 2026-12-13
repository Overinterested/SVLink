"""Audit local ECC inventory against one report's actual annotation output."""
import argparse
import collections
import datetime
import json
from pathlib import Path


def audit(root, report, locus_resources=()):
    manifest = json.loads((report / 'data/manifest.json').read_text(encoding='utf-8'))
    snapshots = {str(Path(r['path']).resolve()): r for r in manifest.get('resourceSnapshots', []) if r.get('path')}
    locus_paths = {str(Path(path).resolve()) for path in locus_resources}
    annotation = Path(manifest['sourceAnnotation'])
    counts = collections.Counter()
    columns = []
    with annotation.open(encoding='utf-8') as stream:
        for line in stream:
            if line.startswith('#FileIndex'):
                columns = line.rstrip('\n').split('\t')
            elif not line.startswith('#') and 'resource' in columns:
                fields = line.rstrip('\n').split('\t')
                index = columns.index('resource')
                if len(fields) > index:
                    counts[fields[index]] += 1
    entries = []
    for path in sorted(root.rglob('*.ecc')):
        snapshot = snapshots.get(str(path.resolve()))
        label = snapshot.get('name') if snapshot else None
        hits = counts.get(label, 0)
        ranges = Path(str(path) + '.ranges.tsv')
        indexed_records = None
        if ranges.is_file():
            with ranges.open() as stream:
                headers = next(stream, '').strip().split('\t')
                if 'record_end' in headers:
                    index = headers.index('record_end')
                    maximum = -1
                    for line in stream:
                        fields = line.strip().split('\t')
                        if len(fields) > index:
                            maximum = max(maximum, int(fields[index]))
                    indexed_records = maximum + 1
        entries.append({'path': str(path), 'relativePath': str(path.relative_to(root)), 'resource': label,
                        'size': path.stat().st_size, 'rangesAvailable': ranges.is_file(), 'indexedRecords': indexed_records,
                        'status': 'ANNOTATION_HITS_CONFIRMED' if hits else 'CONFIGURED_NO_HITS' if snapshot else 'LOCUS_ONLY' if str(path.resolve()) in locus_paths else 'NOT_SELECTED_FOR_THIS_PREVIEW',
                        'annotationHits': hits})
    return {'auditedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'taskId': manifest.get('taskId'),
            'inventoryRoot': str(root), 'annotationOutput': str(annotation), 'annotationHitCounts': dict(counts),
            'eccCount': len(entries), 'annotationEccCount': sum(e['status'] == 'ANNOTATION_HITS_CONFIRMED' for e in entries),
            'entries': entries,
            'notes': ['Locus feature extraction is separate from SV annotation.',
                      'NOT_SELECTED means not used by this preview; it is not a zero-overlap result.',
                      'Indexed record counts come from sidecar ranges, not a full ECC integrity check.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ecc-root', required=True, type=Path)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--locus-ecc', action='append', default=[])
    args = parser.parse_args()
    result = audit(args.ecc_root, args.report, args.locus_ecc)
    output = args.report / 'data/resource-audit.json'
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    manifest_path = args.report / 'data/manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['resourceAudit'] = result
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'eccCount': result['eccCount'], 'annotationEccCount': result['annotationEccCount'], 'hits': result['annotationHitCounts'], 'output': str(output)}, indent=2))
