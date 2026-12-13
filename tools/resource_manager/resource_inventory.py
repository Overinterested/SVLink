#!/usr/bin/env python3
"""Private resource inventory: read-only filesystem evidence, portable HTML snapshots."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from resource_guidance import EXCLUDED_IDS, EXCLUSION_REASON, enrich, write_report, fingerprint

HERE = Path(__file__).resolve().parent
ALIASES = {
    'gene': 'gencode', 'ucsc_segdup': 'segdup', 'ucsc_rmsk': 'repeatmasker',
    'cytoband': 'cytoband', 'encode': 'screen_ccre', 'clinvar': 'clinvar_sv',
    'clingen_gene': 'clingen_dosage_gene', 'clingen_region': 'clingen_dosage_region',
    'clingen_cnv': 'clingen_dosage_region', 'clingen_recurrent_cnv': 'clingen_dosage_region',
    'hgsvc3_insdel': 'hgsvc_sv', 'hgsvc3_inv': 'hgsvc_sv', 'hgsvc3_chm13_insdel': 'hgsvc_sv',
    'hgsvc3_chm13_inv': 'hgsvc_sv', 'refseq_chm13': 'refseq', 'refseq_chm13_gtf': 'refseq',
    'chm13_refseq_gtf': 'refseq', 'phylop100way': 'phylop', 'phastcons100way': 'phastcons',
    'enhancerdb2_hg19': 'enhancerdb2', 'ucsc_gap': 'gap',
}
PATTERNS = [
    ('dbnsfp', r'dbnsfp'), ('phastcons', r'phastcons'), ('phylop', r'phylop'),
    ('gnomad_constraint', r'gnomad.*constraint'), ('gnomad_sv', r'gnomad.*(?:sv|structural)'),
    ('clingen_dosage_gene', r'clingen.*gene'), ('clingen_dosage_region', r'clingen.*(?:region|recurrent|cnv)'),
    ('clinvar_sv', r'clinvar'), ('refseq', r'refseq|GCF_009914755.*genomic\.gtf|GCF_000001405.*genomic\.gtf'),
    ('gencode', r'gencode'), ('hgsvc_sv', r'hgsvc'), ('enhancerdb2', r'enhancerdb2|hg19_enhancer'),
    ('segdup', r'genomicsuperdups|segdup|sedef'), ('repeatmasker', r'repeatmasker|(?:^|[/_.])rmsk'),
    ('cytoband', r'cytoband'), ('screen_ccre', r'ccre'), ('1000g_sv', r'1000g.*sv'),
    ('dgv', r'(?:^|[/_.])dgv|hg38_variants_2025|hg19_variants_2025'), ('colors_sv', r'colorsdb'),
    ('svafotate_core', r'svafotate'), ('pgg_sv', r'pgg[._-]?sv'), ('hgnc', r'hgnc_complete'),
    ('gencc', r'gencc'), ('mane', r'mane\.'), ('umap', r'umap'), ('encode_blacklist', r'blacklist'),
    ('dbvar_studies', r'dbvar|nstd\d+'), ('gap', r'(?:^|/)gap\.'),
]
DATA_ENDINGS = ('.ecc', '.vcf', '.vcf.gz', '.bed', '.bed.gz', '.bedpe.gz', '.bw', '.bigwig',
                '.bb', '.bigbed', '.gtf', '.gtf.gz', '.gff.gz', '.gff3.gz', '.tsv', '.tsv.gz',
                '.txt', '.txt.gz', '.tar.gz', '.zip', '.bgz', '.fna.gz', '.fa.gz', '.gz', '.sizes')


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def atomic(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.partial')
    temporary.write_text(content, encoding='utf-8')
    os.replace(str(temporary), str(path))


def read_json(path):
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Metadata exceeds 8 MiB')
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


def assembly(value):
    text = str(value)
    if re.search(r'chm13|T2T|(?:^|[/_.-])hs1(?:[/_.-]|$)', text, re.I):
        return 'CHM13'
    if re.search(r'grch37|hg19|grch_37', text, re.I):
        return 'GRCh37'
    if re.search(r'grch38|hg38|grch_38', text, re.I):
        return 'GRCh38'
    return None


def identify(value):
    text = str(value).lower()
    if text in ALIASES:
        return ALIASES[text]
    for rid, pattern in PATTERNS:
        if re.search(pattern, text, re.I):
            return rid
    return None


def catalog_rows(path):
    with Path(path).open(encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    if not rows or 'resource_id' not in rows[0]:
        raise ValueError('Expected the resource research inventory TSV')
    result = []
    for source in rows:
        if source['resource_id'] in EXCLUDED_IDS:
            continue
        text = source['assembly']
        independent = 'KEYED' in text or text == 'GENE_KEYED' or source['resource_id'] == 'mane'
        desired = ['Independent'] if independent else ['GRCh38', 'GRCh37']
        if 'CHM13' in text:
            desired.append('CHM13')
        for build in desired:
            result.append(dict(key=source['resource_id'] + '@' + build, resourceId=source['resource_id'],
                name=source['name'], assembly=build, category=source['category'], priority=source['priority'],
                sourceUrl=source['download_url'], licenseStatus=source['license_status'],
                assemblyAvailability=source['assembly'], downloadKind=source['download_kind'],
                notes=source['notes'], evidence=source['evidence'], toolEvidence=source['tool_evidence'],
                catalogClaim=source['project_status'], files=[], builds=[]))
    return result


def safe_source_url(value):
    # Source URLs may be signed: never export credentials/tokens from query strings.
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    try:
        url = urlsplit(str(value))
        if url.scheme not in ('http', 'https'):
            return ''
        query = [(k, v) for k, v in parse_qsl(url.query) if k.lower() in ('download', 'format')]
        return urlunsplit((url.scheme, url.hostname or '', url.path, urlencode(query), ''))
    except ValueError:
        return ''


def hashes(path, cache, mode):
    stat = path.stat()
    fingerprint = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
    prior = cache.get(str(path), {})
    if mode != 'all' and prior.get('fingerprint') == fingerprint:
        return prior
    if mode == 'none':
        return {'status': 'NOT_COMPUTED', 'fingerprint': fingerprint}
    md5, sha = hashlib.md5(), hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            md5.update(chunk); sha.update(chunk)
    end = path.stat()
    if fingerprint != [end.st_dev, end.st_ino, end.st_size, end.st_mtime_ns, end.st_ctime_ns]:
        return {'status': 'CHANGED_DURING_HASH', 'fingerprint': fingerprint}
    value = dict(status='COMPUTED', fingerprint=fingerprint, md5=md5.hexdigest(), sha256=sha.hexdigest(), checkedAt=now())
    cache[str(path)] = value
    return value


def inspect_file(path, cache, mode):
    stat = path.stat()
    partial = any(x.endswith(('.building', '.part', '.partial')) for x in path.parts)
    kind = 'ecc' if path.name.lower().endswith('.ecc') else 'index' if path.name.endswith(('.csi', '.tbi', '.ranges.tsv')) else 'auxiliary' if 'unmapped' in path.name.lower() or path.name == 'contigs.txt' else 'raw'
    if path.name in ('chrom.sizes','assembly-report.txt','official-checksum.txt'):
        kind='auxiliary'
    if path.name in ('normalized.tsv','sorted.tsv','source.bedGraph'):
        kind='intermediate'
    digest = hashes(path, cache, mode) if not partial else {'status': 'PARTIAL_NOT_HASHED'}
    return dict(path=str(path), name=path.name, kind=kind, bytes=stat.st_size,
                modifiedAt=dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc).isoformat(),
                partial=partial, empty=stat.st_size == 0, hashes=digest,
                completion='PARTIAL' if partial else 'EMPTY' if stat.st_size == 0 else 'PRESENT_UNVERIFIED', evidence=[])


def scan(roots, catalog, output, mode='none', bindings=None, label=None, ecc_classpath=None, java='java'):
    import fcntl
    Path(output).mkdir(parents=True, exist_ok=True)
    with (Path(output) / '.scan.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another scan is writing this report directory; wait or choose a different output')
        return _scan(roots, catalog, output, mode, bindings, label, ecc_classpath, java)


def _scan(roots, catalog, output, mode='none', bindings=None, label=None, ecc_classpath=None, java='java'):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    cache_path = output / 'hash-cache.json'
    cache = read_json(cache_path) if cache_path.exists() else {}
    header_cache_path = output / 'ecc-header-cache.json'
    header_cache = read_json(header_cache_path) if header_cache_path.exists() else {}
    rows = catalog_rows(catalog)
    by_key = {r['key']: r for r in rows}
    known_ids = {r['resourceId'] for r in rows}
    files, metadata, tables, errors, checksum_files, catalogs = {}, [], [], [], [], []
    excluded = {'sort-work', 'classes', '.git', '__pycache__', 'node_modules', 'runtime', 'tools', 'script', 'ecc-audits'}
    for root in roots:
        root = Path(root).resolve()
        if not root.is_dir():
            errors.append({'path': str(root), 'error': 'Root does not exist or is not a directory'})
            continue
        for directory, dirs, names in os.walk(str(root), followlinks=False, onerror=lambda e: errors.append({'path': e.filename, 'error': str(e)})):
            parent = Path(directory)
            dirs[:] = [n for n in dirs if n not in excluded and not (parent / n).is_symlink() and (parent / n).resolve() != output]
            for name in names:
                path = parent / name
                if path.is_symlink():
                    continue
                try:
                    lower = name.lower()
                    if lower.endswith(('.log', '.jar', '.class')):
                        continue
                    if lower.endswith('.json') and not any(p in path.parts for p in ('objects', 'assets', 'loci')):
                        value = read_json(path)
                        if isinstance(value, dict):
                            metadata.append((path, value))
                        elif isinstance(value, list) and name.startswith('resources'):
                            catalogs.append((path, value))
                    if name.endswith('build-status.tsv') or name == 'verification.tsv':
                        with path.open(encoding='utf-8') as stream:
                            tables.append((path, list(csv.DictReader(stream, delimiter='\t'))))
                    if lower.endswith(('.md5', '.sha256')) and path.stat().st_size < 4 * 1024 * 1024:
                        checksum_files.append(path)
                    is_data = lower.endswith(DATA_ENDINGS + ('.csi', '.tbi', '.ranges.tsv')) or lower.endswith(('.part', '.partial'))
                    if is_data and name not in ('README.txt', 'verification.tsv', 'checksums.sha256') and not name.endswith(('build-status.tsv', '.log', '.md5', '.usage.txt')):
                        files[str(path)] = inspect_file(path, cache, mode)
                except (OSError, ValueError, csv.Error) as e:
                    errors.append({'path': str(path), 'error': str(e)})

    def attach(file, rid, build, method):
        if rid in EXCLUDED_IDS:
            return
        if rid and rid + '@Independent' in by_key:
            build = 'Independent'
        if not rid or not build:
            return
        key = rid + '@' + build
        if key not in by_key:
            by_key[key] = dict(key=key, resourceId=rid, name=rid, assembly=build, category='discovered', priority='UNPLANNED',
                sourceUrl='', licenseStatus='UNKNOWN', notes='Discovered on disk', files=[], builds=[])
            rows.append(by_key[key])
        row = by_key[key]
        if file['path'] not in [f['path'] for f in row['files']]:
            row['files'].append(file)
        file.setdefault('bindings', []).append({'key': key, 'method': method})

    def resource_assembly(rid, build):
        return 'Independent' if rid and rid + '@Independent' in by_key else build

    # Paths are hints only, never proof of completeness or assembly correctness.
    for path, file in files.items():
        attach(file, identify(path), assembly(path), 'PATH_HINT')
    for path, entries in catalogs:
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            rid = identify(entry.get('id') or entry.get('label')) or entry.get('id')
            if rid in EXCLUDED_IDS:
                continue
            build = resource_assembly(rid, assembly(entry.get('assembly')))
            relative = entry.get('path')
            if not isinstance(relative, str):
                continue
            for candidate in (path.parent / relative, path.parent / 'ecc' / relative):
                candidate = str(candidate.resolve())
                if candidate in files:
                    file = files[candidate]
                    attach(file, rid, build, 'INSTALLED_CATALOG')
                    if rid and build:
                        file.setdefault('metadata', {})['release'] = entry.get('release')
                        by_key[rid + '@' + build]['observedRelease'] = entry.get('release')
                    file['evidence'].append(str(path))
    for path, meta in metadata:
        identity = meta.get('resourceId') or meta.get('resource') or meta.get('id') or path.parent.name
        rid = identity if isinstance(identity, str) and identity in known_ids else identify(identity)
        if rid in EXCLUDED_IDS:
            continue
        build = resource_assembly(rid, assembly(meta.get('assembly')) or assembly(path))
        if rid and build and rid+'@'+build in by_key:
            row=by_key[rid+'@'+build]
            if meta.get('release'):row['observedRelease']=meta['release']
            if meta.get('sourceUrl'):row['observedSourceUrl']=safe_source_url(meta['sourceUrl'])
            for key in ('releaseDate','sourcePublishedAt','downloadedAt','license','licenseStatus','releaseEvidence','publicationEvidence'):
                if meta.get(key) is not None:row.setdefault('sourceMetadata',{})[key]=meta[key]
            row.setdefault('metadataEvidence',[]).append(str(path))
        associated = []
        declared = meta.get('files', {})
        if isinstance(declared, dict):
            for name, info in declared.items():
                candidate = str((path.parent / name).resolve())
                if candidate in files:
                    file = files[candidate]; associated.append(file)
                    if isinstance(info, dict):
                        file['declaredHashes'] = {k: info[k] for k in ('md5', 'sha256') if k in info}
                        file['declaredBytes'] = info.get('bytes')
                        recorded=info.get('hashes',{})
                        if recorded.get('status')=='COMPUTED' and recorded.get('fingerprint')==file['hashes'].get('fingerprint') and file['hashes'].get('status')!='COMPUTED':
                            file['hashes']={**recorded,'status':'RECORDED_UNCHANGED','evidencePath':str(path)}
                        if file.get('hashes', {}).get('status') == 'COMPUTED':
                            comparisons = [file['hashes'].get(k) == v for k, v in file['declaredHashes'].items()]
                            if comparisons:
                                file['completion'] = 'CHECKSUM_MATCH' if all(comparisons) else 'CHECKSUM_MISMATCH'
                    file['evidence'].append(str(path))
                    attach(file, rid, build, 'MANIFEST')
        if not associated:
            associated = [f for p, f in files.items() if Path(p).parent == path.parent and f['kind'] == 'ecc']
        stats = meta.get('eccStats') or meta.get('stats') or meta
        for file in associated:
            if file['kind'] != 'ecc':
                continue
            file.setdefault('metadata', {}).update({k: stats[k] for k in ('records', 'coveredBases', 'groups', 'fields', 'fieldCount', 'groupCount', 'maxAttributesPerRecord', 'inputRecords', 'droppedRecords', 'validationStatus', 'float16UnderflowCandidates', 'minimum', 'maximum', 'contigs') if k in stats})
            for k in ('release', 'schema', 'coordinateSystem', 'recordIndexConvention', 'scoreType', 'precision', 'generatedAt', 'sourcePublishedAt','releaseDate','releaseEvidence','publicationEvidence'):
                if k in meta and (k != 'schema' or rid):
                    file.setdefault('metadata', {})[k] = meta[k]
            if rid and build:
                attach(file, rid, build, 'METADATA')
                row = by_key[rid + '@' + build]
                if meta.get('sourceUrl'):
                    row['observedSourceUrl'] = safe_source_url(meta['sourceUrl'])
                if meta.get('release'):
                    row['observedRelease'] = meta['release']
                row.setdefault('metadataEvidence', []).append(str(path))
                for name in ('releaseDate', 'sourcePublishedAt', 'downloadedAt', 'license', 'licenseStatus'):
                    if name in meta:
                        row.setdefault('sourceMetadata', {})[name] = meta[name]
        source = meta.get('source') or meta.get('input')
        if isinstance(source, str):
            source = dict(path=source, sha256=meta.get('inputSha256'))
        if isinstance(source, dict) and str(source.get('path')) in files:
            file = files[str(source['path'])]
            if isinstance(source.get('http'), dict):
                file['httpMetadata'] = {k: source['http'].get(k) for k in ('lastModified', 'etag', 'startedAt', 'finishedAt', 'url')}
            file['evidence'].append(str(path)); attach(file, rid, assembly(file['path']) or build, 'SOURCE_MANIFEST')
            if source.get('sha256'):
                file.setdefault('declaredHashes', {})['sha256'] = source['sha256']
            if meta.get('verificationStatus'):
                file['auditReportedStatus'] = meta['verificationStatus']
        if meta.get('schema') == 'sdfa-resource-operation/v1':
            rid = meta.get('resourceId'); build = resource_assembly(rid, meta.get('assembly'))
            if rid and build:
                # Operation resource identity must be explicit, not inferred from a command string.
                key = rid + '@' + build
                if key in by_key:
                    operation = {k: v for k, v in meta.items() if k not in ('environment',)}
                    operation['evidencePath'] = str(path)
                    if operation.get('status') == 'RUNNING' and operation.get('host') == socket.gethostname():
                        boot = Path('/proc/sys/kernel/random/boot_id')
                        if boot.exists() and operation.get('bootId') and boot.read_text().strip() != operation['bootId']:
                            operation['processObservation'] = 'HOST_REBOOTED'
                        else:
                            try:
                                os.kill(operation['pid'], 0)
                                operation['processObservation'] = 'PID_EXISTS_NOT_IDENTITY_PROOF'
                            except (OSError, KeyError):
                                operation['processObservation'] = 'PID_NOT_OBSERVED'
                    by_key[key]['builds'].append(operation)
                    if meta.get('release'):
                        by_key[key]['observedRelease'] = meta['release']
                    for item in meta.get('inputs', []) + meta.get('outputs', []):
                        if item.get('path') in files:
                            file = files[item['path']]
                            attach(file, rid, assembly(item['path']) or build, 'OPERATION')
                            if item.get('hashes'):
                                file['recordedOperationHashes'] = item['hashes']
                            if meta.get('kind') == 'convert' and meta.get('status') == 'SUCCEEDED' and file['kind'] == 'ecc' and item in meta.get('outputs', []):
                                file['buildReportedStatus'] = 'SUCCEEDED'

    for table, entries in tables:
        for entry in entries:
            output_path = entry.get('output') or entry.get('path')
            if not output_path:
                continue
            output_path = str(Path(output_path).resolve())
            rid = identify(entry.get('resource') or entry.get('resource_id') or output_path)
            build = assembly(entry.get('assembly')) or assembly(output_path)
            candidates = [f for p, f in files.items() if p == output_path or (table.name.endswith('build-status.tsv') and str(Path(p).parent) == output_path)]
            for file in candidates:
                attach(file, rid, build, 'STATUS_TABLE')
                file['evidence'].append(str(table))
                if table.name.endswith('build-status.tsv'):
                    file['buildReportedStatus'] = entry.get('status')
                else:
                    file['auditReportedStatus'] = entry.get('status')
                if entry.get('log'):
                    file['logPath'] = entry['log']
                    log = Path(entry['log'])
                    if log.is_file() and any(log.resolve().is_relative_to(Path(root).resolve()) for root in roots):
                        with log.open('rb') as stream:
                            stream.seek(max(0, log.stat().st_size - 256 * 1024))
                            text = stream.read().decode('utf-8', 'replace')
                        for field, pattern in [('records', r'\[(?:ECC_VERIFIED|INTERVAL_ECC_WRITTEN|ECC_WRITTEN)\] records=(\d+)'),
                                               ('groupCount', r'groups=(\d+)'), ('fieldCount', r'fields=(\d+)')]:
                            matches = re.findall(pattern, text)
                            if matches:
                                file.setdefault('metadata', {}).setdefault(field, int(matches[-1]))
                        file['logTail'] = text[-12000:]
                if table.name == 'verification.tsv' and entry.get('sha256'):
                    file.setdefault('declaredHashes', {})['sha256'] = entry['sha256']

    for checksum_path in checksum_files:
        algorithm = 'md5' if checksum_path.suffix == '.md5' else 'sha256'
        expected_length = 32 if algorithm == 'md5' else 64
        try:
            for line in checksum_path.read_text(encoding='utf-8', errors='replace').splitlines():
                match = re.match(r'^([0-9a-fA-F]{%d})\s+[* ]?(.+)$' % expected_length, line)
                if not match:
                    continue
                digest, name = match.groups()
                candidate = str((checksum_path.parent / name.strip()).resolve())
                if candidate in files:
                    files[candidate].setdefault('declaredHashes', {})[algorithm] = digest.lower()
                    files[candidate]['evidence'].append(str(checksum_path))
        except OSError as e:
            errors.append({'path': str(checksum_path), 'error': str(e)})

    for file in files.values():
        digest = file['hashes']
        if digest.get('status') in ('COMPUTED','RECORDED_UNCHANGED') and file.get('declaredHashes'):
            file['completion'] = 'CHECKSUM_MATCH' if all(digest.get(k) == str(v).lower() for k, v in file['declaredHashes'].items()) else 'CHECKSUM_MISMATCH'
        prior_header = header_cache.get(file['path'], {})
        if file['kind'] == 'ecc' and not file['partial'] and prior_header.get('fingerprint') == fingerprint(file['path']):
            file.setdefault('metadata', {}).update(prior_header.get('metadata', {}))
            file['eccHeaderStatus'] = 'READABLE_NOT_FULL_VALIDATION'
            file['eccHeaderCheckedAt'] = prior_header.get('checkedAt')
        if file['kind'] == 'ecc' and not file['partial'] and ecc_classpath:
            try:
                before_header = fingerprint(file['path'])
                command = [java, '-Xmx256m', '-cp', ecc_classpath, 'InventoryEccInfo', file['path']]
                result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                if result.returncode:
                    raise ValueError(result.stderr.decode('utf-8', 'replace')[:1500])
                values = dict(line.split('\t', 1) for line in result.stdout.decode().splitlines() if '\t' in line)
                file.setdefault('metadata', {}).update({k: int(v) for k, v in values.items() if k in ('records', 'fieldCount', 'groupCount', 'contigRangeCount')})
                if values.get('fieldNames'):
                    file['metadata']['fieldNames'] = values['fieldNames'].split(',')
                for field, key in [('release', 'resource.release'), ('assembly', 'resource.assembly'), ('coordinateSystem', 'resource.coordinate_system')]:
                    if values.get(key):
                        file['metadata'][field] = values[key]
                for field, keys in [('release', ('annotation.release', 'annotation.version', 'source.release')),
                                    ('sourcePublishedAt', ('resource.published_at', 'source.published_at')),
                                    ('sourceUrl', ('resource.source_url', 'source.url'))]:
                    if not file['metadata'].get(field):
                        for key in keys:
                            if values.get(key):
                                file['metadata'][field] = values[key]
                                break
                file['metadata']['eccHeaderEvidence'] = dict(path=file['path'], checkedAt=now(), method='ECCTable metadata only')
                file['eccHeaderStatus'] = 'READABLE_NOT_FULL_VALIDATION'
                file['eccHeaderCheckedAt'] = now()
                if fingerprint(file['path']) != before_header:
                    raise ValueError('ECC changed while reading header')
                header_fields = ('records','fieldCount','groupCount','fieldNames','contigRangeCount','release','assembly',
                    'coordinateSystem','sourcePublishedAt','sourceUrl','eccHeaderEvidence')
                header_cache[file['path']] = dict(fingerprint=before_header, checkedAt=file['eccHeaderCheckedAt'],
                    metadata={k:v for k,v in file['metadata'].items() if k in header_fields})
            except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                file['eccHeaderStatus'] = 'FAILED'
                file['eccHeaderError'] = str(e)

    # Audit evidence is valid only for the same unchanged file fingerprint.
    for root in roots:
        audit_root = Path(root).resolve() / 'management/ecc-audits'
        for report in sorted(audit_root.glob('*/[0-9]*.json')):
            try:
                audit = read_json(report)
                file = files.get(audit.get('path'))
                if file and audit.get('schema') == 'sdfa-ecc-stream-audit/v1' and audit.get('fingerprint') == fingerprint(file['path']):
                    prior = file.get('streamAudit', {})
                    if audit.get('checkedAt', '') >= prior.get('checkedAt', ''):
                        file['streamAudit'] = audit
            except (OSError, ValueError) as e:
                errors.append(dict(path=str(report), error=str(e)))

    for item in bindings or []:
        file = files.get(str(Path(item['path']).resolve()))
        if file:
            file['bindings'] = [b for b in file.get('bindings', []) if b['method'] == 'MANUAL_BINDING']
            attach(file, item['resourceId'], item['assembly'], 'MANUAL_BINDING')
    for row in rows:
        # Remove path-hint membership if stronger explicit evidence assigns the same file elsewhere.
        row['files'] = [f for f in row['files'] if not any(b['method'] != 'PATH_HINT' and b['key'] != row['key'] for b in f.get('bindings', []))]
        raw = [f for f in row['files'] if f['kind'] == 'raw']
        ecc = [f for f in row['files'] if f['kind'] == 'ecc']
        mismatch = any(f['completion'] == 'CHECKSUM_MISMATCH' for f in row['files'])
        metadata_failed = any(f.get('eccHeaderStatus') == 'FAILED' for f in ecc)
        verified_ecc = [f for f in ecc if not f['partial'] and not f['empty'] and f.get('buildReportedStatus') == 'SUCCEEDED' and f.get('eccHeaderStatus') != 'FAILED']
        row['status'] = 'CHECKSUM_MISMATCH' if mismatch else 'ECC_HEADER_FAILED' if metadata_failed else 'BUILD_REPORTED_SUCCESS' if verified_ecc else 'PARTIAL' if any(f['partial'] or f['empty'] for f in raw + ecc) else 'ECC_PRESENT' if ecc else 'RAW_PRESENT' if raw else 'NOT_OBSERVED'
        row['hasPartialFiles'] = any(f['partial'] or f['empty'] for f in raw + ecc)
        row['hasFailedOperations'] = any(b.get('status') in ('FAILED', 'OUTPUT_MISSING', 'METADATA_FAILED') for b in row['builds'])
        row['hasRunningOperations'] = any(b.get('status') == 'RUNNING' for b in row['builds'])
        row['rawBytes'] = sum(f['bytes'] for f in raw)
        row['eccBytes'] = sum(f['bytes'] for f in ecc)
        releases = sorted({str(f['metadata']['release']) for f in ecc if f.get('metadata', {}).get('release')})
        if releases:
            row['observedRelease'] = releases[0] if len(releases) == 1 else '多版本 (' + str(len(releases)) + ')'
        row['files'].sort(key=lambda f: (f['kind'], f['path']))
        row['builds'].sort(key=lambda b: b.get('startedAt', ''), reverse=True)
        row['metadataEvidence'] = sorted(set(row.get('metadataEvidence', [])))
    disk = []
    import shutil
    for root in roots:
        if Path(root).exists():
            usage = shutil.disk_usage(str(root))
            disk.append(dict(root=str(Path(root).resolve()), total=usage.total, used=usage.used, free=usage.free))
    snapshot = dict(schema='sdfa-resource-inventory/v1', generatedAt=now(), host=socket.gethostname(),
        label=label or socket.gethostname(), roots=[str(Path(r).resolve()) for r in roots],
        scanMode='filesystem', hashMode=mode, resources=rows, unassigned=[f for f in files.values() if not f.get('bindings')],
        errors=errors, disks=disk, fileCount=len(files), snapshotId=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    snapshot['excludedResources'] = [dict(resourceId=rid, reason=EXCLUSION_REASON) for rid in sorted(EXCLUDED_IDS)]
    enrich(snapshot, HERE / 'collection-manifest.json')
    atomic(cache_path, json.dumps(cache, ensure_ascii=False))
    atomic(header_cache_path, json.dumps(header_cache, ensure_ascii=False))
    publish(snapshot, output)
    write_report(snapshot, output)
    return snapshot


def publish(snapshot, output):
    output = Path(output)
    encoded = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    template = (HERE / 'inventory.html').read_text(encoding='utf-8')
    import html as html_module
    icons = read_json(HERE / 'icons.json')
    for name, nodes in icons.items():
        shapes = ''.join('<' + tag + ' ' + ' '.join(k + '="' + html_module.escape(v, quote=True) + '"' for k, v in attrs.items()) + '/>' for tag, attrs in nodes)
        icon = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + shapes + '</svg>'
        template = template.replace('__ICON_' + name + '__', icon)
    template = template.replace('__ICONS_LICENSE__', (HERE / 'ICONS-LICENSE.txt').read_text())
    html = template.replace('__INVENTORY_CSS__', (HERE / 'inventory.css').read_text(encoding='utf-8')).replace('__INVENTORY_JS__', (HERE / 'inventory.js').read_text(encoding='utf-8'))
    html = html.replace('__INVENTORY_DATA__', encoded.replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))
    history = output / 'history'
    atomic(history / (snapshot['snapshotId'] + '.json'), encoded)
    for path in sorted(history.glob('*.json'))[:-30]:
        path.unlink()
    atomic(output / 'snapshot.json', encoded)
    atomic(output / 'index.html', html)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, action='append', required=True)
    parser.add_argument('--catalog', type=Path, default=HERE / 'resource-plan.tsv')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--hash', choices=('none', 'missing', 'all'), default='none', help='none reuses unchanged cached hashes; missing computes new hashes; all recomputes')
    parser.add_argument('--bindings', type=Path)
    parser.add_argument('--label')
    parser.add_argument('--ecc-classpath', help='Optional compiled InventoryEccInfo class directory plus ECC jar; reads headers only')
    parser.add_argument('--java', default=os.environ.get('JAVA_BIN', 'java'))
    parser.add_argument('--read-ecc-headers', action='store_true', help='Compile the header reader and inspect all ECC headers; no full record scan')
    parser.add_argument('--javac', default=os.environ.get('JAVAC_BIN', 'javac'))
    parser.add_argument('--jar', type=Path)
    parser.add_argument('--watch', type=int, default=0, help='Repeat scan interval in seconds; 0 scans once')
    args = parser.parse_args()
    if args.read_ecc_headers:
        jar = (args.jar or args.root[0] / 'runtime/ecc-alpha-5.1.jar').resolve()
        if not jar.is_file(): parser.error('ECC jar missing; use --jar')
        classes = args.output.resolve() / 'header-reader-classes'
        classes.mkdir(parents=True, exist_ok=True)
        subprocess.run([args.javac, '-cp', str(jar), '-d', str(classes), str(HERE / 'InventoryEccInfo.java')], check=True)
        args.ecc_classpath = str(classes) + os.pathsep + str(jar)
    if args.watch and args.watch < 30:
        parser.error('--watch must be at least 30 seconds')
    bindings = read_json(args.bindings) if args.bindings else []
    while True:
        started = time.monotonic()
        snapshot = scan(args.root, args.catalog, args.output, args.hash, bindings, args.label, args.ecc_classpath, args.java)
        print('[SNAPSHOT] {} files={} resources={} errors={}'.format(args.output / 'index.html', snapshot['fileCount'], len(snapshot['resources']), len(snapshot['errors'])), flush=True)
        if not args.watch:
            break
        time.sleep(max(1, args.watch - (time.monotonic() - started)))


if __name__ == '__main__':
    main()
