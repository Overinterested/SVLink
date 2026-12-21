#!/usr/bin/env python3
"""Download GRCh37 gaps on a reachable machine, then adopt verified transferred files."""
import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path

from collection_pipeline import entries, new_id, prefix_valid, resource_dir, resolved_source, save
from resource_inventory import hashes, now, read_json

HERE = Path(__file__).resolve().parent
KEYS = {'gnomad_sv@GRCh37@main', 'phastcons@GRCh37@main', 'phylop@GRCh37@main'}


def contained(root, relative):
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError('Transfer path outside incoming directory: ' + str(relative))
    return path


def describe(root, path):
    path = path.resolve()
    digest = hashes(path, {}, 'all')
    if digest.get('status') != 'COMPUTED':
        raise ValueError('Unstable or missing file: ' + str(path))
    return dict(file=str(path.relative_to(root.resolve())), bytes=path.stat().st_size,
                md5=digest['md5'], sha256=digest['sha256'])


def checked(root, item):
    path = contained(root, item['file'])
    digest = describe(root, path)
    if any(digest[k] != item[k] for k in ('bytes', 'md5', 'sha256')):
        raise ValueError('Transferred file checksum/size mismatch: ' + str(path))
    return path


def export_transfer(root, manifest):
    transfer = dict(schema='svlink-offline-assembly-download/v1', createdAt=now(),
                    downloadHost=socket.gethostname(), resources=[], notReady=[])
    for row in entries(manifest):
        if row['key'] not in KEYS:
            continue
        directory = resource_dir(root, row)
        if not (directory / 'latest-download.json').is_file():
            transfer['notReady'].append(row['key'])
            continue
        source, evidence = resolved_source(row, directory)
        metadata = Path(read_json(directory / 'latest-download.json')['manifest'])
        transfer['resources'].append(dict(key=row['key'], plan=row,
            source=describe(root, source), evidence=describe(root, metadata),
            dependencies={name: describe(root, Path(item['path']))
                          for name, item in evidence['dependencies'].items()}))
    save(root / 'transfer.json', transfer)
    return transfer


def adopt(root, incoming, run=False):
    transfer = read_json(incoming / 'transfer.json')
    if transfer.get('schema') != 'svlink-offline-assembly-download/v1':
        raise ValueError('Unsupported transfer manifest')
    known = {row['key']: row for row in entries(HERE / 'collection-manifest.json')}
    seen = set()
    for item in transfer['resources']:
        key = item['key']
        if key not in KEYS or key in seen:
            raise ValueError('Unexpected or duplicate resource: ' + key)
        seen.add(key)
        row = known[key]
        if any(item['plan'].get(k) != row.get(k) for k in
               ('id', 'assembly', 'release', 'url', 'coordinates', 'adapter', 'format')):
            raise ValueError('Transferred plan differs from installed plan: ' + key)
        print('[VERIFY_TRANSFER]', key, flush=True)
        source = checked(incoming, item['source'])
        evidence_path = checked(incoming, item['evidence'])
        evidence = read_json(evidence_path)
        if any(evidence.get(k) != row.get(v) for k, v in
               [('resourceId', 'id'), ('assembly', 'assembly'), ('release', 'release'),
                ('sourceUrl', 'url'), ('coordinateSystem', 'coordinates')]):
            raise ValueError('Download evidence identity mismatch: ' + key)
        if evidence['source']['sha256'] != item['source']['sha256']:
            raise ValueError('Download evidence source hash mismatch: ' + key)
        dependencies = {}
        for name, description in item['dependencies'].items():
            dependencies[name] = checked(incoming, description)
            if evidence['dependencies'][name]['sha256'] != description['sha256']:
                raise ValueError('Download dependency evidence mismatch: ' + name)
        with source.open('rb') as stream:
            prefix_valid(stream.read(4096), row['format'])
        if 'chrom.sizes' not in dependencies or 'assembly-report.txt' not in dependencies:
            raise ValueError('Missing assembly dictionary/report: ' + key)
        directory = resource_dir(root, row)
        if (directory / 'latest-download.json').exists():
            _, previous = resolved_source(row, directory)
            if previous['source']['sha256'] != item['source']['sha256']:
                raise ValueError('Existing source differs; review before replacing: ' + key)
            print('[SKIPPED_EXISTING]', key, flush=True)
            continue
        if not run:
            print('[READY_TO_ADOPT]', key, flush=True)
            continue
        operation = dict(schema='svlink-offline-import/v1', startedAt=now(), status='RUNNING',
                         key=key, incoming=str(incoming), downloadHost=transfer['downloadHost'],
                         downloadEvidence=str(evidence_path), source=item['source'])
        operation_path = root / 'management/offline-imports' / (new_id() + '.json')
        save(operation_path, operation)
        command = [sys.executable, str(HERE / 'collection_pipeline.py'), 'adopt',
                   '--root', str(root), '--only', key, '--assemblies', 'GRCh37', '--run',
                   '--existing', str(source), '--dictionary', str(dependencies['chrom.sizes']),
                   '--assembly-report', str(dependencies['assembly-report.txt'])]
        try:
            subprocess.run(command, check=True)
            metadata = Path(read_json(directory / 'latest-download.json')['manifest'])
            value = read_json(metadata)
            value['offlineDownloadEvidence'] = dict(path=str(evidence_path),
                sha256=item['evidence']['sha256'], downloadedAt=evidence.get('downloadedAt'),
                downloadHost=transfer['downloadHost'], importOperation=str(operation_path))
            save(metadata, value)
            operation.update(status='SUCCEEDED', adoptedManifest=str(metadata))
            print('[ADOPTED_VERIFIED]', key, flush=True)
        except Exception as error:
            operation.update(status='FAILED', error=str(error))
            raise
        finally:
            operation['finishedAt'] = now()
            save(operation_path, operation)
    for key in sorted(KEYS - seen):
        print('[NOT_TRANSFERRED]', key, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['download', 'adopt'])
    parser.add_argument('--directory', type=Path, required=True,
                        help='Stable local download root, or transferred incoming root')
    parser.add_argument('--root', type=Path, help='Server resource root, required for adopt')
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    directory = args.directory.resolve()
    if args.action == 'adopt':
        if not args.root:
            parser.error('adopt requires --root')
        adopt(args.root.resolve(), directory, args.run)
        return
    command = [sys.executable, str(HERE / 'collection_pipeline.py'), 'download',
               '--root', str(directory), '--only', ','.join(sorted(KEYS)),
               '--assemblies', 'GRCh37', '--resume-failed-downloads']
    if not args.run:
        subprocess.run(command, check=True)
        return
    directory.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('COLLECTION_DOWNLOAD_TIMEOUT_SECONDS', '180')
    os.environ.setdefault('COLLECTION_DOWNLOAD_ATTEMPTS', '10')
    code = subprocess.call(command + ['--run'])
    transfer = export_transfer(directory, HERE / 'collection-manifest.json')
    print('[TRANSFER_READY] {} resources; notReady={}; {}'.format(
        len(transfer['resources']), len(transfer['notReady']), directory / 'transfer.json'))
    raise SystemExit(code)


if __name__ == '__main__':
    main()
