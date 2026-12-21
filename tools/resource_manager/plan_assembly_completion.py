#!/usr/bin/env python3
"""Find missing GRCh37/38 resource components from a captured inventory."""
import argparse
import csv
import json
from pathlib import Path

from collection_pipeline import entries, save
from plan_active_resources import component
from resource_inventory import now

HERE = Path(__file__).resolve().parent
ASSEMBLIES = ('GRCh37', 'GRCh38')


def plan(snapshot, manifest):
    grouped = {}
    for resource in snapshot['resources']:
        rid, assembly = resource['resourceId'], resource['assembly']
        if rid.lower() == 'dbnsfp' or assembly not in ASSEMBLIES:
            continue
        for file in resource['files']:
            if file['kind'] != 'ecc' or file.get('partial') or not file.get('bytes'):
                continue
            part = component(rid, file['path'])
            key = (rid, part)
            group = grouped.setdefault(key, dict(category=resource['category'], files={}))
            group['files'].setdefault(assembly, []).append(file)
    rows = []
    for (rid, part), group in sorted(grouped.items()):
        for target in ASSEMBLIES:
            files = group['files'].get(target, [])
            source = ASSEMBLIES[1 - ASSEMBLIES.index(target)]
            options = [e for e in manifest if e['id'] == rid and e['assembly'] == target
                       and e.get('variant', 'main') == part]
            action, reason = 'PRESENT', 'Existing target files require normal scientific acceptance.'
            if files:
                if not any(f.get('streamAudit', {}).get('status') == 'PASSED' for f in files):
                    action, reason = 'AUDIT_EXISTING', 'No passed full-record audit in this snapshot; do not infer missing data.'
            elif options:
                action = 'OFFICIAL_DOWNLOAD'
                reason = 'Provider target-assembly file configured; repeated link checks and full conversion still required.'
                if any(e.get('blockedReason') or e['coordinates'].startswith('pending') for e in options):
                    action, reason = 'SOURCE_REVIEW_REQUIRED', 'Provider download/coordinate definition is not resolved.'
            elif group['category'] in ('gene_model', 'conservation'):
                action, reason = 'SPECIALIZED_MAPPING_REQUIRED', 'Gene models and conservation scores need their own scientific mapping policy.'
            else:
                action = 'LIFTOVER_CANDIDATE'
                reason = 'No verified counterpart in the configured source manifest. Strict interval projection only; not proof of global unavailability.'
            rows.append(dict(key=rid+'@'+target+'@'+part, resourceId=rid, component=part,
                targetAssembly=target, sourceAssembly=source, category=group['category'], action=action,
                targetFiles=files, sourceFiles=group['files'].get(source, []), officialSources=options,
                reason=reason, activationAllowed=False))
    return dict(schema='svlink-assembly-completion/v1', generatedAt=now(),
        sourceSnapshotAt=snapshot.get('generatedAt'), sourceHost=snapshot.get('host'),
        excluded=['dbnsfp', 'Independent', 'CHM13'], resources=rows,
        scope='Inventory evidence only. Different releases/callsets are not interchangeable. No catalog activation.')


def write_plan(value, output):
    output.mkdir(parents=True, exist_ok=False)
    save(output/'completion-plan.json', value)
    with (output/'completion-plan.tsv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['key', 'action', 'source_assembly', 'target_assembly', 'source_files', 'urls', 'reason'])
        for r in value['resources']:
            writer.writerow([r['key'], r['action'], r['sourceAssembly'], r['targetAssembly'],
                ';'.join(f['path'] for f in r['sourceFiles']), ';'.join(e['url'] for e in r['officialSources']), r['reason']])
    sources = {e['key']: e for r in value['resources'] if r['action'] == 'OFFICIAL_DOWNLOAD' for e in r['officialSources']}
    # The existing pipeline expects templates, not expanded rows.
    templates = []
    for e in sources.values():
        item = {k: v for k, v in e.items() if k not in ('assembly', 'key')}
        item['assemblies'] = [e['assembly']]
        templates.append(item)
    save(output/'native-targets.json', dict(schema='sdfa-collection-plan/v1', entries=templates))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--snapshot', type=Path, required=True)
    p.add_argument('--manifest', type=Path, default=HERE/'collection-manifest.json')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    snapshot = json.loads(args.snapshot.read_text(encoding='utf-8'))
    if snapshot.get('schema') != 'sdfa-resource-inventory/v1':
        p.error('Expected a resource inventory snapshot.json')
    result = plan(snapshot, entries(args.manifest))
    write_plan(result, args.output)
    counts = {}
    for r in result['resources']:
        counts[r['action']] = counts.get(r['action'], 0) + 1
    print(json.dumps(dict(output=str(args.output), counts=counts, sourceSnapshotAt=result['sourceSnapshotAt']), ensure_ascii=False))


if __name__ == '__main__':
    main()
