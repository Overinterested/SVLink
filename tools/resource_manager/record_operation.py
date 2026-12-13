#!/usr/bin/env python3
"""Run an operator-selected command and retain bounded, explicit provenance."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import platform
import resource
import socket
import subprocess
import sys
import time
import uuid

from resource_inventory import atomic, hashes, now, safe_source_url


def file_info(paths, checksum):
    rows = []
    for path in paths:
        path = Path(path).resolve()
        if not path.is_file():
            rows.append(dict(path=str(path), status='MISSING'))
            continue
        stat = path.stat()
        item = dict(path=str(path), bytes=stat.st_size, mtimeNs=stat.st_mtime_ns)
        if checksum:
            item['hashes'] = hashes(path, {}, 'all')
        rows.append(item)
    return rows


def run(args):
    command = args.command[1:] if args.command and args.command[0] == '--' else args.command
    if not command:
        raise ValueError('A command after -- is required')
    root = args.record_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    run_id = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    target = root / (run_id + '.json')
    log = root / (run_id + '.log')
    script = None
    if args.script:
        script = file_info([args.script], True)[0]
    java_version = None
    if args.java:
        try:
            value = subprocess.run([args.java, '-version'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            java_version = value.stdout.decode('utf-8', 'replace')[:4000]
        except (OSError, subprocess.TimeoutExpired) as e:
            java_version = str(e)
    entry = dict(schema='sdfa-resource-operation/v1', runId=run_id, resourceId=args.resource_id,
        assembly=args.assembly, kind=args.kind, status='RUNNING', startedAt=now(), host=socket.gethostname(),
        os=platform.platform(), cwd=str(Path.cwd()), sourceUrl=safe_source_url(args.source_url or ''),
        release=args.release, sourcePublishedAt=args.published_at, licenseStatus=args.license_status,
        coordinateSystem=args.coordinates, javaVersion=java_version, javaHeap=args.heap,
        threads=args.threads, sortMemory=args.sort_memory, script=script, logPath=str(log),
        inputs=file_info(args.input, args.hash), outputs=[],
        metricScope='Child process CPU and maximum child RSS; RSS is not simultaneous pipeline total, not whole-host RAM. No inferred historical metrics.',
        commandRecorded=False)
    atomic(target, json.dumps(entry, ensure_ascii=False, indent=2))
    started = time.monotonic()
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    measured = sys.platform.startswith('linux') and Path('/usr/bin/time').is_file()
    usage_path = root / (run_id + '.usage.txt')
    launched = ['/usr/bin/time', '-v', '-o', str(usage_path), '--'] + command if measured else command
    try:
        with log.open('wb') as stream:
            environment = dict(os.environ, LC_ALL='C') if measured else None
            process = subprocess.Popen(launched, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True, env=environment)
            entry['pid'] = process.pid
            if Path('/proc/sys/kernel/random/boot_id').is_file():
                entry['bootId'] = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            atomic(target, json.dumps(entry, ensure_ascii=False, indent=2))
            try:
                code = process.wait()
            except KeyboardInterrupt:
                import signal
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL); process.wait()
                code = 130
    except OSError as e:
        code = 127
        entry['error'] = str(e)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    entry.update(status='SUCCEEDED' if code == 0 else 'FAILED', exitCode=code,
        finishedAt=now(), elapsedSeconds=round(time.monotonic() - started, 3),
        cpuUserSeconds=round(after.ru_utime-before.ru_utime, 3), cpuSystemSeconds=round(after.ru_stime-before.ru_stime, 3),
        peakRssBytes=int(after.ru_maxrss * (1 if sys.platform == 'darwin' else 1024)))
    if measured and usage_path.is_file():
        import re
        text = usage_path.read_text(errors='replace')
        match = re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)', text)
        entry['peakRssBytes'] = int(match.group(1)) * 1024 if match else None
        entry['usagePath'] = str(usage_path)
        entry['metricScope'] = 'GNU time -v around selected command; child maximum RSS, not simultaneous sum of pipeline processes, not whole-host RAM.'
    try:
        entry['outputs'] = file_info(args.output, args.hash)
        if args.metrics and args.metrics.exists():
            metrics = json.loads(args.metrics.read_text())
            for key in ('records', 'fieldCount', 'groupCount', 'maxAttributesPerRecord', 'inputRecords', 'droppedRecords', 'validationStatus'):
                if key in metrics:
                    entry[key] = metrics[key]
            entry['metricsSource'] = str(args.metrics.resolve())
    except (OSError, ValueError) as e:
        entry['recordingError'] = str(e)
        entry['status'] = 'METADATA_FAILED'
    if code == 0 and any(f.get('status') == 'MISSING' for f in entry['outputs']):
        entry['status'] = 'OUTPUT_MISSING'
    atomic(target, json.dumps(entry, ensure_ascii=False, indent=2))
    print('[OPERATION] {} status={} elapsed={}s'.format(target, entry['status'], entry['elapsedSeconds']))
    return code if entry['status'] not in ('OUTPUT_MISSING', 'METADATA_FAILED') else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-dir', required=True, type=Path)
    parser.add_argument('--resource-id', required=True)
    parser.add_argument('--assembly', required=True, choices=('GRCh38', 'GRCh37', 'CHM13', 'T2T-CHM13v2.0', 'Independent'))
    parser.add_argument('--kind', choices=('download', 'convert', 'verify', 'publish'), default='convert')
    parser.add_argument('--input', action='append', type=Path, default=[])
    parser.add_argument('--output', action='append', type=Path, default=[])
    parser.add_argument('--hash', action='store_true', help='Compute both MD5 and SHA256 before/after; may be expensive')
    parser.add_argument('--script', type=Path)
    parser.add_argument('--metrics', type=Path)
    parser.add_argument('--source-url'); parser.add_argument('--release'); parser.add_argument('--published-at')
    parser.add_argument('--license-status'); parser.add_argument('--coordinates')
    parser.add_argument('--java'); parser.add_argument('--heap'); parser.add_argument('--threads', type=int); parser.add_argument('--sort-memory')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    raise SystemExit(run(args))


if __name__ == '__main__':
    main()
