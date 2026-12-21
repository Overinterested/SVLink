#!/usr/bin/env python3
"""Serial full coordinate audits, with immutable run evidence and portable inventory."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import uuid

from resource_inventory import scan, atomic, now, hashes
from resource_guidance import fingerprint, EXCLUSION_REASON

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(os.environ.get('RESOURCE_ROOT', '/srv/svlink/resources')))
    parser.add_argument('--output', type=Path, help='Inventory HTML output; defaults ROOT/management/report')
    parser.add_argument('--jar', type=Path)
    parser.add_argument('--java', default=os.environ.get('JAVA_BIN', shutil.which('java17') or 'java'))
    parser.add_argument('--javac', default=os.environ.get('JAVAC_BIN', 'javac'))
    parser.add_argument('--heap', default='512m')
    parser.add_argument('--only', help='Comma-separated exact resource IDs; omitted scans every published ECC including legacy/unassigned')
    parser.add_argument('--run', action='store_true', help='Actually scan every record; omitted only discovers files and updates inventory')
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_dir(): parser.error('Resource root must be an existing directory')
    output = args.output or root / 'management/report'
    audit_root = root / 'management/ecc-audits'
    audit_root.mkdir(parents=True, exist_ok=True)
    with (audit_root / '.lock').open('w') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: parser.error('Another ECC audit is running for this root')
        snapshot = scan([root], HERE / 'resource-plan.tsv', output)
        files = {}
        only = set(args.only.split(',')) if args.only else None
        for row in snapshot['resources']:
            if row['resourceId'] == 'dbnsfp': continue
            if only and row['resourceId'] not in only: continue
            for f in row['files']:
                if f['kind'] == 'ecc': files.setdefault(f['path'], (f, row['resourceId'], row['assembly']))
        if not only:
            for f in snapshot['unassigned']:
                if f['kind'] == 'ecc': files.setdefault(f['path'], (f, 'unassigned', 'Independent'))
        eligible = [(f, rid, build) for f, rid, build in files.values() if not f['partial'] and not f['empty']
            and not any(p.startswith('work.') or p == 'work' for p in Path(f['path']).parts)
            and not Path(f['path']).name.endswith(('.raw.ecc', '.unindexed.ecc'))]
        for f, rid, build in eligible: print('[PLAN] {} {} {}'.format(rid, build, f['path']), flush=True)
        print('[DEDICATED_AUDIT] dbNSFP: use reenable_dbnsfp.sh for grouped-v4 point ECC and context installation', flush=True)
        if not args.run:
            print('[PLAN_ONLY] {} files; use --run for full record scans. Report: {}'.format(len(eligible), output / 'index.html'))
            return
        jar = (args.jar or root / 'runtime/ecc-alpha-5.1.jar').resolve()
        if not jar.is_file(): parser.error('ECC jar missing; specify --jar')
        run_id = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
        run = audit_root / run_id
        classes = run / 'classes'; classes.mkdir(parents=True)
        subprocess.run([args.javac, '-cp', str(jar), '-d', str(classes), str(HERE / 'AuditResourceEcc.java')], check=True)
        classpath = str(classes) + os.pathsep + str(jar)
        summary = dict(schema='sdfa-ecc-audit-run/v1', runId=run_id, startedAt=now(), status='RUNNING',
            excludedResourceIds=['dbnsfp'], files=[], eccRuntime=hashes(jar, {}, 'all'),
            auditSourceSha256=hashlib.sha256((HERE / 'AuditResourceEcc.java').read_bytes()).hexdigest())
        def save():
            atomic(run / 'summary.json', json.dumps(summary, ensure_ascii=False, indent=2))
            atomic(audit_root / 'latest.json', json.dumps(dict(manifest=str(run / 'summary.json'))))
        save()
        try:
            for i, (f, rid, build) in enumerate(eligible):
                path = Path(f['path']); before = fingerprint(path)
                record = run / ('{:04d}.json'.format(i))
                partial = record.with_suffix('.json.partial')
                operations = run / ('{:04d}-operations'.format(i))
                print('[AUDITING] {} log-directory={}'.format(path, operations), flush=True)
                command = [sys.executable, str(HERE / 'record_operation.py'), '--record-dir', str(operations),
                    '--resource-id', rid, '--assembly', build, '--kind', 'verify', '--input', str(path),
                    '--output', str(partial), '--java', args.java, '--heap', args.heap,
                    '--script', str(HERE / 'AuditResourceEcc.java'), '--', args.java, '-Xmx' + args.heap,
                    '-cp', classpath, 'AuditResourceEcc', str(path), str(partial)]
                completed = subprocess.run(command)
                value = json.loads(partial.read_text()) if partial.is_file() else dict(schema='sdfa-ecc-stream-audit/v1', status='FAILED', scanComplete=False,
                    issues={'PROCESS_FAILED': 1}, examples=['Java process failed without a complete audit JSON'])
                value.update(path=str(path), fingerprint=before, resourceId=rid, assemblyBinding=build,
                    checkedAt=now(), host=socket.gethostname(), operations=str(operations), reportPath=str(record))
                operation_files = sorted(operations.glob('*.json'))
                if operation_files:
                    operation = json.loads(operation_files[-1].read_text())
                    value['operationPath'] = str(operation_files[-1])
                    value['runtimeMetrics'] = {k: operation.get(k) for k in
                        ('elapsedSeconds', 'peakRssBytes', 'cpuUserSeconds', 'cpuSystemSeconds', 'metricScope', 'javaVersion')}
                if fingerprint(path) != before:
                    value['status']='FAILED'; value.setdefault('issues', {})['FILE_CHANGED_DURING_AUDIT']=1
                if completed.returncode:
                    value['status']='FAILED'
                atomic(record, json.dumps(value, ensure_ascii=False, indent=2))
                if partial.exists(): partial.unlink()
                summary['files'].append(dict(path=str(path), report=str(record)))
                save()
                print('[{}] {} records={} range={}'.format(value['status'], path, value.get('recordsRead'), value.get('rangeCheck')), flush=True)
            summary['status'] = 'NO_ECC' if not eligible else 'FAILED' if any(json.loads(Path(v['report']).read_text())['status'] != 'PASSED' for v in summary['files']) else 'SUCCEEDED'
        except BaseException:
            summary['status']='INTERRUPTED'; raise
        finally:
            summary['finishedAt']=now(); save()
            scan([root], HERE / 'resource-plan.tsv', output)
        print('[REPORT] {}'.format(output / 'index.html'), flush=True)
        if summary['status'] != 'SUCCEEDED': raise SystemExit(1)


if __name__ == '__main__': main()
