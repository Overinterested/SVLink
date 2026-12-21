#!/usr/bin/env python3
"""Offline integrity audit and build gate for the priority download batch."""
import argparse
import csv
import datetime
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import time
import urllib.request


HGSVC_MANIFEST = 'https://ftp.1000genomes.ebi.ac.uk/vol1/ftp/data_collections/HGSVC3/release/Variant_Calls/1.0/MANIFEST_Variant_Calls_1.0'


def digest(path, algorithm='sha256'):
    value = hashlib.new(algorithm)
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def expected_md5(path, filename):
    matches = set()
    if path.is_file():
        content = path.read_text().strip()
        if path.name == filename + '.md5' and re.fullmatch('[a-fA-F0-9]{32}', content):
            return content.lower()
        for line in content.splitlines():
            words = line.split()
            hashes = [x for x in words if re.fullmatch('[a-fA-F0-9]{32}', x)]
            names = [Path(x.lstrip('*')).name for x in words]
            if filename in names and len(hashes) == 1:
                matches.add(hashes[0].lower())
    if len(matches) > 1:
        raise ValueError('Conflicting official checksum entries')
    return next(iter(matches), None)


def validate_format(path):
    name = path.name
    if name.endswith(('.vcf.gz', '.gtf.gz')):
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            header = False
            for line in stream:
                if line.startswith('#CHROM\t'):
                    header = True
                if line.startswith('#') or not line.strip():
                    continue
                fields = line.rstrip('\n').split('\t')
                if name.endswith('.vcf.gz'):
                    if not header or len(fields) < 8 or int(fields[1]) < 1:
                        raise ValueError('Malformed VCF header/first record')
                elif len(fields) != 9 or int(fields[3]) < 1 or int(fields[4]) < int(fields[3]):
                    raise ValueError('Malformed GTF first record')
                return
        raise ValueError('No data records')
    if name.endswith(('.csi', '.tbi')):
        with gzip.open(path, 'rb') as stream:
            magic = stream.read(4)
        if magic not in (b'CSI\x01', b'TBI\x01'):
            raise ValueError('Invalid genomic index magic')
    elif name.endswith('.bw'):
        with path.open('rb') as stream:
            header = stream.read(64)
        if len(header) < 64:
            raise ValueError('Incomplete bigWig header')
        endian = '<' if header[:4] == struct.pack('<I', 0x888FFC26) else '>'
        if struct.unpack(endian + 'I', header[:4])[0] != 0x888FFC26:
            raise ValueError('Invalid bigWig magic')
        for offset in struct.unpack_from(endian + 'QQQ', header, 8):
            if not 64 <= offset < path.stat().st_size:
                raise ValueError('bigWig section offset outside file')
        subprocess.run([os.environ.get('BIGWIGINFO_BIN', 'bigWigInfo'), str(path)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        subprocess.run([os.environ.get('BIGWIGTOBEDGRAPH_BIN', 'bigWigToBedGraph'), str(path), os.devnull], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    elif name.endswith('.tsv'):
        text = path.read_text(encoding='utf-8')
        if 'ClinGen_' in name and 'Genomic Location' not in text:
            raise ValueError('Missing ClinGen Genomic Location header')
        if 'ClinGen_' in name and 'GRCh38' not in text:
            raise ValueError('ClinGen GRCh38 assembly declaration missing')
        if '<html' in text.lower():
            raise ValueError('Downloaded HTML instead of TSV')
    elif name == 'hg19_enhancer.txt':
        with path.open() as stream:
            reader = csv.DictReader(stream, delimiter='\t')
            if not {'chrom', 'start', 'end', 'eid', 'tissue'} <= set(reader.fieldnames or []):
                raise ValueError('Unexpected EnhancerDB header')
            row = next(reader, None)
            if row is None or int(row['end']) <= int(row['start']):
                raise ValueError('Invalid enhancer first record')
    elif name.endswith('.bed'):
        with path.open() as stream:
            first = next((line for line in stream if line.strip() and not line.startswith(('#', 'track', 'browser'))), None)
        if first is None or len(first.split('\t')) < 3:
            raise ValueError('Empty/malformed BED')
    elif name.endswith('.md5') or name == 'md5checksums.txt':
        if not re.search(r'\b[a-fA-F0-9]{32}\b', path.read_text()):
            raise ValueError('No checksum found in provider checksum document')


def audit(root, release, fetch=False, skip_resources=None, exclude_dbnsfp=False, plan_tsv=None):
    skip_resources = set(skip_resources or ())
    base = root / 'releases' / release
    metadata = base / 'metadata'
    metadata.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, RESOURCE_ROOT=str(root), RESOURCE_RELEASE=release)
    if plan_tsv is None:
        plan = subprocess.check_output(['bash', str(Path(__file__).with_name('download_priority_resources.sh')), '--plan'], env=env, universal_newlines=True)
    else:
        plan = Path(plan_tsv).read_text().replace('{root}', str(root)).replace('{release}', release)
    entries = [row.split('\t') for row in plan.splitlines() if row.strip()]
    if any(len(row)!=8 for row in entries):
        raise ValueError('Download inventory must contain eight tab-separated columns')
    # dbNSFP is audited if present, but it is not an automatic ECC input.
    dbnsfp = base / 'GRCh38/snv/dbnsfp/dbNSFP5.4a_grch38.gz'
    if dbnsfp.is_file() and not any(row[0] == 'dbnsfp_5.4a_grch38' for row in entries):
        entries.append(['dbnsfp_5.4a_grch38', 'GRCh38', 'snv', '5.4a', 'local-file', str(dbnsfp), 'LOCAL_PRESENT', 'not an ECC input'])
    for filename, assembly in [('dbNSFP5.4a_grch37.gz', 'GRCh37'), ('dbNSFP5.4_gene.gz', 'gene-level')]:
        path = dbnsfp.parent / filename
        if path.is_file():
            entries.append([filename[:-3], assembly, 'snv', '5.4', 'local-file', str(path), 'LOCAL_PRESENT', 'not an ECC input'])
    umap = base / 'GRCh38/raw/interval/umap/umap_grch38.bed.gz'
    if umap.is_file() and not any(Path(row[5]) == umap for row in entries):
        entries.append(['umap_local', 'GRCh38', 'interval', 'local-snapshot', 'local-file', str(umap),
                        'LOCAL_PRESENT', 'Original URL/track release require operator provenance review'])
    fetch_errors = []
    if fetch:
        downloads = [(HGSVC_MANIFEST, metadata / 'MANIFEST_Variant_Calls_1.0'),
                     ('https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz.md5', base / 'GRCh38/raw/clinical/clinvar/variant_summary.txt.gz.md5')]
        for url, path in downloads:
            if not path.is_file():
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with urllib.request.urlopen(url, timeout=60) as response:
                        data = response.read(2 * 1024 * 1024 + 1)
                    if len(data) > 2 * 1024 * 1024 or not re.search(rb'\b[a-fA-F0-9]{32}\b', data) or b'<html' in data.lower():
                        raise ValueError('Invalid provider checksum document')
                    temporary = Path(str(path) + '.tmp')
                    temporary.write_bytes(data)
                    temporary.replace(path)
                except Exception as error:
                    fetch_errors.append('{}: {}'.format(url, error))
                    print('[CHECKSUM_FETCH_FAILED] ' + fetch_errors[-1], flush=True)
    baseline_path = metadata / 'verified-inputs.json'
    baseline = json.loads(baseline_path.read_text()) if baseline_path.is_file() else {}
    results, accepted = [], dict(baseline)
    for resource_id, assembly, category, version, url, filename, _, notes in entries:
        if exclude_dbnsfp and (resource_id.lower().startswith('dbnsfp') or '/dbnsfp/' in filename.lower()):
            continue
        path = Path(filename)
        started = time.monotonic()
        print('[CHECKING] {} {}'.format(resource_id, path), flush=True)
        value = dict(resourceId=resource_id, assembly=assembly, sourceUrl=url, path=str(path), release=version, sha256=None, bytes=0)
        if resource_id in skip_resources:
            value.update(status='SKIPPED', error='excluded by --skip-resource')
            value['elapsedSeconds'] = round(time.monotonic() - started, 3)
            results.append(value)
            print('[SKIPPED] {} {}'.format(resource_id, path), flush=True)
            continue
        try:
            if not path.is_file() or not path.stat().st_size:
                raise ValueError('MISSING_OR_EMPTY' + ('; partial download exists' if Path(str(path) + '.part').exists() else ''))
            if Path(str(path) + '.part').exists():
                raise ValueError('PARTIAL_DOWNLOAD_EXISTS; inspect the unfinished download without deleting raw data')
            before = path.stat()
            value['bytes'] = before.st_size
            validate_format(path)
            checksum = expected_md5(Path(str(path) + '.md5'), path.name)
            if resource_id in ('chm13_refseq_gtf', 'chm13_assembly_report'):
                checksum = expected_md5(path.parent / 'md5checksums.txt', path.name)
            if resource_id.startswith('hgsvc3_chm13_'):
                checksum = expected_md5(metadata / 'MANIFEST_Variant_Calls_1.0', path.name)
            if resource_id in ('clinvar_20261004_vcf', 'clinvar_variant_summary', 'chm13_refseq_gtf', 'chm13_assembly_report', 'dbnsfp_5.4a_grch38') or resource_id.startswith('hgsvc3_chm13_'):
                if not checksum:
                    raise ValueError('OFFICIAL_MD5_MISSING; use --fetch-checksums or install the provider sidecar')
            md5, sha256 = hashlib.md5(), hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    md5.update(block)
                    sha256.update(block)
            if checksum and md5.hexdigest() != checksum:
                raise ValueError('OFFICIAL_MD5_MISMATCH')
            after = path.stat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                raise ValueError('INPUT_CHANGED_DURING_VERIFICATION; stop downloads/builds before auditing')
            value.update(sha256=sha256.hexdigest(), bytes=after.st_size, officialMd5=checksum,
                         status='CHECKSUM_VERIFIED' if checksum else 'FORMAT_VERIFIED_NO_OFFICIAL_CHECKSUM')
            old = baseline.get(str(path))
            if old and old['sha256'] != value['sha256']:
                value['previousSha256'] = old['sha256']
                value['errorKind'] = 'LOCAL_BASELINE_CHANGED'
                raise ValueError('LOCAL_BASELINE_CHANGED; use a new release directory')
            accepted[str(path)] = value
        except Exception as error:
            detail = str(error)
            if isinstance(error, subprocess.CalledProcessError) and error.stderr:
                detail += '; ' + error.stderr.decode('utf-8', errors='replace')[:2000].strip()
                value['errorKind'] = 'TOOL_EXECUTION_FAILED'
            if isinstance(error, FileNotFoundError):
                value['errorKind'] = 'TOOL_OR_FILE_MISSING'
            value.update(status='FAILED', error=detail)
        value['elapsedSeconds'] = round(time.monotonic() - started, 3)
        results.append(value)
        print('[{}] {} {}'.format(value['status'], resource_id, value.get('error', '')), flush=True)
    report = dict(generatedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(), files=results, checksumFetchErrors=fetch_errors,
                  notes=['FORMAT_VERIFIED is not proof of provider authenticity; gzip format headers are sampled, no gzip -t is performed.',
                         'dbNSFP requires indexing and license review separately.',
                         'Umap is not configured unless UMAP_URL was supplied; dbSNP is excluded.'])
    (metadata / 'verification.json').write_text(json.dumps(report, indent=2) + '\n')
    with (metadata / 'verification.tsv').open('w') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['resource_id', 'assembly', 'status', 'bytes', 'sha256', 'elapsed_seconds', 'error', 'path'])
        for row in results:
            writer.writerow([row.get(k, '') for k in ('resourceId', 'assembly', 'status', 'bytes', 'sha256', 'elapsedSeconds', 'error', 'path')])
    baseline_path.write_text(json.dumps(accepted, indent=2) + '\n')
    return 1 if any(row['status'] == 'FAILED' for row in results) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(os.environ.get('RESOURCE_ROOT', '/srv/svlink/resources')))
    parser.add_argument('--release', default=os.environ.get('RESOURCE_RELEASE', '2026-10-09'))
    parser.add_argument('--fetch-checksums', action='store_true', help='Download missing small official checksum documents only')
    parser.add_argument('--skip-resource', action='append', default=[],
                        help='Skip a planned resource ID; repeat for multiple IDs')
    parser.add_argument('--exclude-dbnsfp', action='store_true', help='Do not inspect or hash any dbNSFP file')
    parser.add_argument('--plan-tsv', type=Path, help='Use the packaged download inventory instead of a downloader shell')
    parser.add_argument('--check-input', type=Path, help='Check an input against a successful audit and current SHA-256 before building')
    args = parser.parse_args()
    if args.check_input:
        data = json.loads((args.root / 'releases' / args.release / 'metadata/verification.json').read_text())
        found = next((r for r in data['files'] if Path(r['path']).resolve() == args.check_input.resolve()), None)
        if not found or found['status'] not in ('CHECKSUM_VERIFIED', 'FORMAT_VERIFIED_NO_OFFICIAL_CHECKSUM') or digest(args.check_input) != found['sha256']:
            parser.error('Input is not verified or changed since verification: ' + str(args.check_input))
        return 0
    metadata = args.root / 'releases' / args.release / 'metadata'
    metadata.mkdir(parents=True, exist_ok=True)
    with (metadata / 'priority-audit.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('Another integrity audit is running')
        return audit(args.root, args.release, args.fetch_checksums, args.skip_resource, args.exclude_dbnsfp, args.plan_tsv)


if __name__ == '__main__':
    raise SystemExit(main())
