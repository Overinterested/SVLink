#!/usr/bin/env python3
"""Verify published ECC/backup hashes and summarize completed coordinate migrations."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def summarize(status_path, output):
    status_digest = sha256(status_path)
    status = json.loads(status_path.read_text())
    rows = status['resources']
    selection_path = status_path.parent / 'selection.json'
    selection = json.loads(selection_path.read_text())
    if not status.get('run'):
        raise ValueError('A dry-run plan cannot be accepted as a completed migration')
    if [(r['id'], r['source']) for r in rows] != [(r['id'], r['path']) for r in selection]:
        raise ValueError('Status does not cover the complete selection in order')
    summary = dict(status='PASSED', host=status['host'], migration=str(status_path),
                   checkedAt=datetime.now(timezone.utc).isoformat(), statusSha256=status_digest,
                   selectionSha256=sha256(selection_path),
                   migrated=0, skipped=0, originalBytes=0, indexedBytes=0, resources=[])
    for row in rows:
        entry = dict(id=row['id'], source=row['source'], migrationStatus=row['status'])
        summary['resources'].append(entry)
        if row['status'].startswith('NOT_APPLICABLE_'):
            summary['skipped'] += 1
            entry['status'] = 'NOT_APPLICABLE'
            continue
        if row['status'] != 'SUCCEEDED':
            raise ValueError('Migration is not complete: {} {}'.format(row['id'], row['status']))
        verification = row['verification']['result']
        if not (verification['status'] == 'PASSED' and verification['coordinateIndexExact']
                and verification['compressedPayloadIdentical']
                and verification['records'] == row['records']):
            raise ValueError('Incomplete verification: ' + row['id'])
        entry.update(records=row['records'], backup=row['backup'], originalBytes=row['sourceBytes'],
                     indexedBytes=row['indexedBytes'], originalSha256=row['originalSha256'],
                     indexedSha256=row['indexedSha256'],
                     buildSeconds=row['build']['seconds'], verifySeconds=row['verification']['seconds'],
                     peakRssBytes=max(row['build']['peakRssBytes'], row['verification']['peakRssBytes']))
        if Path(row['resolvedSource']).stat().st_size != row['indexedBytes']:
            raise ValueError('Published size changed: ' + row['id'])
        if Path(row['backup']).stat().st_size != row['sourceBytes']:
            raise ValueError('Backup size changed: ' + row['id'])
        if sha256(row['resolvedSource']) != row['indexedSha256']:
            raise ValueError('Published SHA-256 changed: ' + row['id'])
        if sha256(row['backup']) != row['originalSha256']:
            raise ValueError('Backup SHA-256 changed: ' + row['id'])
        entry['status'] = 'PASSED'
        summary['migrated'] += 1
        summary['originalBytes'] += row['sourceBytes']
        summary['indexedBytes'] += row['indexedBytes']
        print('[VERIFIED] ' + row['id'], flush=True)
    summary['addedBytes'] = summary['indexedBytes'] - summary['originalBytes']
    if sha256(status_path) != status_digest:
        raise ValueError('Migration status changed during publication verification')
    output.mkdir(parents=True, exist_ok=False)
    (output / 'verification.json').write_text(json.dumps(summary, indent=2) + '\n')
    fields = ['id', 'status', 'migrationStatus', 'records', 'originalBytes', 'indexedBytes',
              'buildSeconds', 'verifySeconds', 'peakRssBytes', 'originalSha256', 'indexedSha256', 'source', 'backup']
    with (output / 'verification.tsv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter='\t', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(summary['resources'])
    print('[PASSED] migrated={} skipped={} addedBytes={}'.format(
        summary['migrated'], summary['skipped'], summary['addedBytes']), flush=True)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--status', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    summarize(args.status, args.output)
