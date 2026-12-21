#!/usr/bin/env python3
"""Repair seven audited legacy ECCs into new directories; never overwrite sources."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from resource_inventory import atomic, hashes, now, read_json
from resource_guidance import fingerprint

HERE = Path(__file__).resolve().parent
CANDIDATES = [
    [
        "gnomad_sv",
        "ecc-rebuild/known_sv/gnomAD-SV_v4.1_GRCh38.ecc",
        2154486
    ],
    [
        "1000g_sv",
        "ecc-rebuild/known_sv/1000G_SV_freezeV3_GRCh38.ecc",
        173366
    ],
    [
        "dbvar_studies",
        "ecc-rebuild/known_sv/dbVar_nstd102_GRCh38.ecc",
        78880
    ],
    [
        "dbvar_studies",
        "ecc-rebuild/known_sv/dbVar_nstd186_GRCh38.ecc",
        92792
    ],
    [
        "hgsvc_sv",
        "ecc-rebuild/known_sv/HGSVC3_INSDEL_GRCh38.ecc",
        176231
    ],
    [
        "hgsvc_sv",
        "ecc-rebuild/known_sv/HGSVC3_INV_GRCh38.ecc",
        300
    ],
    [
        "screen_ccre",
        "ecc-rebuild/regulatory/ENCODE_cCRE_GRCh38.ecc",
        2348854
    ]
]


class AuditEvidenceMissing(ValueError):
    """A fresh coordinate audit is required before any ECC replacement."""


def accepted_audit(root, source):
    matched, same_path = [], []
    current = fingerprint(source)
    for path in (root / 'management/ecc-audits').glob('*/[0-9]*.json'):
        value = read_json(path)
        if value.get('path') and Path(value['path']).resolve() == source.resolve():
            same_path.append(value)
            if value.get('fingerprint') == current:
                matched.append(value)
    if not matched:
        detail = 'no report for this path'
        if same_path:
            prior = max(same_path, key=lambda a: a.get('checkedAt', '')).get('fingerprint', [])
            fields = ['device', 'inode', 'bytes', 'mtime_ns', 'ctime_ns']
            differences = {name: {'audit': prior[i] if i < len(prior) else None, 'current': current[i]}
                for i, name in enumerate(fields) if i >= len(prior) or prior[i] != current[i]}
            detail = 'fingerprint differences=' + json.dumps(differences)
        raise AuditEvidenceMissing('No audit for unchanged source: {}; {}'.format(source, detail))
    audit = max(matched, key=lambda a: a.get('checkedAt', ''))
    if (not audit.get('scanComplete') or audit.get('contigSort') != 'PASSED'
            or audit.get('positionSort') != 'PASSED'
            or audit.get('contigRankCheck') != 'PASSED'
            or audit.get('issues') != {'MISSING_RANGE_OPTION': 1}):
        raise ValueError('Not an options-only repair candidate: ' + str(source))
    return audit


def validated_sources(root, selected, args):
    pending = []
    for rid, relative, count in selected:
        try:
            accepted_audit(root, root / relative)
        except AuditEvidenceMissing as error:
            print('[AUDIT_REFRESH_REQUIRED] ' + str(error), flush=True)
            pending.append(rid)
    if pending:
        print('[REVALIDATING] Full coordinate scan on this node; old fingerprints are not reused.', flush=True)
        command = [sys.executable, str(HERE / 'audit_resource_ecc.py'), '--root', str(root),
            '--only', ','.join(sorted(set(pending))), '--java', args.java, '--javac', args.javac,
            '--heap', '512m', '--run']
        completed = subprocess.run(command)
        # Missing range options deliberately make these pre-repair audits fail.
        # Accept only their complete per-file results below, never the batch exit code.
        print('[REVALIDATION_FINISHED] batchExit={}; checking each source audit'.format(completed.returncode), flush=True)
    result = []
    for rid, relative, count in selected:
        audit = accepted_audit(root, root / relative)
        if audit.get('recordsRead') != count:
            raise ValueError('Source record count differs from repair plan: ' + relative)
        result.append((rid, root / relative, count, audit))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('/srv/svlink/resources'))
    p.add_argument('--run', action='store_true')
    p.add_argument('--only', help='Comma-separated resource IDs, omitted repairs all seven')
    p.add_argument('--java', default=os.environ.get('JAVA_BIN', shutil.which('java17') or 'java'))
    p.add_argument('--javac', default=os.environ.get('JAVAC_BIN', 'javac'))
    p.add_argument('--heap', default='2g')
    args = p.parse_args()
    root = args.root.resolve()
    only = set(args.only.split(',')) if args.only else None
    if only and not only.issubset({c[0] for c in CANDIDATES}):
        p.error('Unknown resource ID')
    selected = [c for c in CANDIDATES if only is None or c[0] in only]
    for rid, relative, count in selected:
        print('[PLAN] {} records={} {}'.format(rid, count, root / relative), flush=True)
    if not args.run:
        print('Plan only; use --run. Originals and catalog remain unchanged.')
        return
    jar = root / 'runtime/ecc-alpha-5.1.jar'
    if not jar.is_file(): p.error('Missing runtime/ecc-alpha-5.1.jar')
    # Validate every source before creating any replacement.
    sources = validated_sources(root, selected, args)
    run_id = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    batch = root / 'repairs' / ('range-options-' + run_id)
    classes = batch / 'classes'; classes.mkdir(parents=True)
    add_source = HERE / 'AddEccRangeOptions.java'
    if not add_source.exists(): add_source = HERE.parent / 'annotation/AddEccRangeOptions.java'
    subprocess.run([args.javac, '-cp', str(jar), '-d', str(classes), str(add_source), str(HERE / 'AuditResourceEcc.java')], check=True)
    cp = str(classes) + os.pathsep + str(jar)
    failed = False
    for rid, source, count, audit in sources:
        final = batch / source.stem
        stage = final.with_name(final.name + '.building'); stage.mkdir()
        output = stage / source.name
        before = fingerprint(source)
        def measured(kind, command, inputs, outputs, checksum=False):
            cmd = [sys.executable, str(HERE / 'record_operation.py'), '--record-dir', str(stage / 'operations'),
                   '--resource-id', rid, '--assembly', 'GRCh38', '--kind', kind, '--java', args.java,
                   '--heap', args.heap, '--script', str(Path(__file__).resolve())]
            for path in inputs: cmd += ['--input', str(path)]
            for path in outputs: cmd += ['--output', str(path)]
            if checksum: cmd += ['--hash']
            subprocess.run(cmd + ['--'] + command, check=True)
        try:
            measured('convert', [args.java, '-Xmx' + args.heap, '-cp', cp, 'AddEccRangeOptions',
                str(source), str(output), '8192'], [source], [output, Path(str(output) + '.ranges.tsv')], True)
            report = stage / 'audit.json'
            measured('verify', [args.java, '-Xmx512m', '-cp', cp, 'AuditResourceEcc', str(output), str(report)],
                [output], [report])
            value = read_json(report)
            if value.get('status') != 'PASSED' or value.get('recordsRead') != count or fingerprint(source) != before:
                raise ValueError('Repaired output count/audit/source fingerprint mismatch')
            manifest = dict(schema='sdfa-resource-build/v1', resourceId=rid, assembly='GRCh38',
                release='legacy-source-identity-unverified', generatedAt=now(),
                source=dict(path=str(source), hashes=hashes(source, {}, 'all')),
                sourceAudit=audit.get('reportPath'), repair='Range options only; all fields and metadata copied',
                sourceIdentityVerified=False, publicDeploymentEnabled=False,
                originalUntouched=True, historicalOperationPaths='Operations contain staging paths before directory publication',
                files={output.name:dict(bytes=output.stat().st_size, **{k:v for k,v in hashes(output, {}, 'all').items() if k in ('md5','sha256')})},
                stats=dict(records=count, validationStatus='full-order-count-options-and-boundary-seek-passed'))
            atomic(stage / 'manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
            stage.rename(final)
            print('[SUCCEEDED] ' + str(final / source.name), flush=True)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            failed = True
            atomic(stage / 'failure.json', json.dumps(dict(error=str(error), source=str(source), failedAt=now())))
            print('[FAILED] {} {}; preserved {}'.format(rid, error, stage), flush=True)
    subprocess.run([sys.executable, str(HERE / 'resource_inventory.py'), '--root', str(root),
        '--output', str(root / 'management/report')], check=True)
    print('[NEXT] Run audit_resource_ecc.sh --only gnomad_sv,1000g_sv,dbvar_studies,hgsvc_sv,screen_ccre --run')
    print('Legacy failures remain history; select repaired candidates explicitly only after source identity checks.')
    if failed: raise SystemExit(1)


if __name__ == '__main__': main()
