#!/usr/bin/env python3
"""Sequential, reversible ECC Options migration; dry-run unless --run is supplied."""
import argparse
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import time
import uuid

MAIN = 'edu.sysu.pmglab.sdfa.command.EccCoordinateIndex'


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def save(path, value):
    stage = path.with_name(path.name + '.partial')
    stage.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
    os.replace(str(stage), str(path))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    selection = p.add_mutually_exclusive_group(required=True)
    selection.add_argument('--files-json', type=Path, help='Explicit array of {id,path}; historical copies are not discovered implicitly')
    selection.add_argument('--catalog', type=Path)
    p.add_argument('--resource-root', type=Path)
    p.add_argument('--classpath', required=True)
    p.add_argument('--java', default='java')
    p.add_argument('--heap', default='2g')
    p.add_argument('--step-bp', type=int, default=1000000)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--run', action='store_true')
    a = p.parse_args()
    if a.step_bp < 1:
        p.error('--step-bp must be positive')
    if a.catalog and not a.resource_root:
        p.error('--catalog requires --resource-root')
    rows = json.loads((a.files_json or a.catalog).read_text())
    if not isinstance(rows, list):
        p.error('Selection must be a JSON array')
    if a.catalog:
        rows = [dict(id=r['id'], path=str(a.resource_root / r['path'])) for r in rows if r.get('available', True) and r.get('path')]
    rows = [r for r in rows if 'dbnsfp' not in (r['id'] + ' ' + r['path']).lower()]
    a.output.mkdir(parents=True, exist_ok=False)
    save(a.output / 'selection.json', rows)
    results = []
    seen = set()

    def command(arguments, log, measured=False):
        cmd = [a.java, '-Xmx' + a.heap, '-XX:ActiveProcessorCount=2', '-cp', a.classpath, MAIN, *map(str, arguments)]
        timer = ['/usr/bin/time', '-l' if platform.system() == 'Darwin' else '-v'] if measured else []
        started = time.monotonic()
        with log.open('w') as stdout, log.with_suffix('.time.log').open('w') as stderr:
            run = subprocess.run(timer + cmd, stdout=stdout, stderr=stderr)
        text = log.read_text()
        timing = log.with_suffix('.time.log').read_text()
        if run.returncode:
            raise RuntimeError('Command exit {}: {}; {}'.format(run.returncode, log, timing[-1000:]))
        report = json.loads(text.strip().splitlines()[-1])
        rss = re.search(r'(\d+)\s+maximum resident set size', timing) if platform.system() == 'Darwin' else re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)', timing)
        return dict(command=cmd, seconds=time.monotonic() - started, peakRssBytes=int(rss[1]) * (1 if platform.system() == 'Darwin' else 1024) if rss else None, result=report)

    def update():
        save(a.output / 'status.json', dict(schema='svlink-coordinate-migration/v1', host=platform.node(), generatedAt=datetime.now(timezone.utc).isoformat(), run=a.run, stepBp=a.step_bp, heap=a.heap, resources=results))
        with (a.output / 'status.tsv').open('w', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t')
            writer.writerow(['id', 'status', 'records', 'source', 'backup', 'error'])
            for r in results:
                writer.writerow([r['id'], r['status'], r.get('records'), r['source'], r.get('backup', ''), r.get('error', '')])

    for i, row in enumerate(rows):
        item = dict(id=row['id'], source=row['path'], status='CHECKING')
        results.append(item)
        try:
            source = Path(row['path']).resolve(strict=True)
            item['resolvedSource'] = str(source)
            item['selectedIsSymlink'] = Path(row['path']).is_symlink()
            item['originalHardlinkCount'] = source.stat().st_nlink
            physical = tuple(fingerprint(source)[:2])
            if physical in seen:
                item['status'] = 'SKIPPED_PHYSICAL_DUPLICATE'
                update()
                continue
            seen.add(physical)
            info = command(['inspect', source], a.output / ('{:04d}-inspect.log'.format(i)))['result']
            item['records'] = info['records']
            if info['status'] != 'INTERVAL':
                item['status'] = info['status']
            elif info['indexed']:
                item['existingIndexAudit'] = command(['audit', source], a.output / ('{:04d}-existing-audit.log'.format(i)), True)
                item['actualStepBp'] = item['existingIndexAudit']['result']['stepBp']
                item['status'] = 'ALREADY_INDEXED'
            elif not a.run:
                item['status'] = 'PLANNED'
                item['sourceBytes'] = source.stat().st_size
            else:
                backup = source.with_name(source.name + '.backup')
                item['backup'] = str(backup)
                lock = source.with_name(source.name + '.coordinate-index.lock')
                with lock.open('a') as handle:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if backup.exists() or backup.is_symlink():
                        raise RuntimeError('Backup exists; refusing to overwrite: ' + str(backup))
                    before = fingerprint(source)
                    item['sourceFingerprint'] = before
                    item['sourceBytes'] = source.stat().st_size
                    if shutil.disk_usage(str(source.parent)).free < item['sourceBytes'] + 256 * 1024 * 1024:
                        raise RuntimeError('Insufficient space for a validated new ECC')
                    item['originalSha256'] = sha256(source)
                    stage = source.with_name('.' + source.name + '.coordinate-' + uuid.uuid4().hex + '.building')
                    item['stage'] = str(stage)
                    item['status'] = 'BUILDING'
                    update()
                    print('[BUILDING] ' + str(source), flush=True)
                    item['build'] = command(['build', source, stage, a.step_bp], a.output / ('{:04d}-build.log'.format(i)), True)
                    item['verification'] = command(['verify', source, stage], a.output / ('{:04d}-verify.log'.format(i)), True)
                    item['indexedSha256'] = sha256(stage)
                    item['indexedBytes'] = stage.stat().st_size
                    if fingerprint(source) != before:
                        raise RuntimeError('Source changed during migration; original left in place')
                    shutil.copymode(str(source), str(stage))
                    # Back up the directory entry without mutating shared hard-linked data.
                    try:
                        os.link(str(source), str(backup))
                        item['backupMethod'] = 'hardlink-original-inode'
                    except OSError as error:
                        if backup.exists():
                            raise
                        if shutil.disk_usage(str(source.parent)).free < item['sourceBytes'] + 256 * 1024 * 1024:
                            raise RuntimeError('Insufficient space for fallback backup copy') from error
                        with source.open('rb') as src, backup.open('xb') as dst:
                            shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
                        if sha256(backup) != item['originalSha256']:
                            raise RuntimeError('Backup copy checksum mismatch') from error
                        item['backupMethod'] = 'verified-copy'
                    if fingerprint(source) != before:
                        raise RuntimeError('Source changed before publication; backup retained')
                    item['status'] = 'READY_TO_PUBLISH'
                    update()
                    os.replace(str(stage), str(source))
                    item['status'] = 'PUBLISHED'
                    item['publishedAt'] = datetime.now(timezone.utc).isoformat()
                    save(source.with_name(source.name + '.coordinate-index.json'), item)
                    item['status'] = 'SUCCEEDED'
        except Exception as error:
            item['status'] = 'PUBLISHED_METADATA_FAILED' if item['status'] == 'PUBLISHED' else 'FAILED'
            item['error'] = str(error)
        update()
        print('[{}] {} records={}'.format(item['status'], item['id'], item.get('records')), flush=True)
    if any(r['status'] in ('FAILED', 'PUBLISHED_METADATA_FAILED') for r in results):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
