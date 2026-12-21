#!/usr/bin/env python3
"""Build a normalized, streaming SQLite and offline report from annotate-ecc output."""
import argparse
import collections
import contextlib
import csv
import datetime as dt
import gzip
import hashlib
import json
import itertools
import os
import re
import sqlite3
import sys
import time
import shutil
from pathlib import Path

from svlink_report_export.build_report import length_bin, write_locus_assets
from svlink_report_export.locus import build_indexes
from svlink_report_export.report_quality import frequency, parse_reference, sites_only_reference, embedded_source
from svlink_report_export.object_store import ObjectWriter, compact_record, detail_record, record_prefix
from svlink_report_export.annotation_export import attributes as export_attribute_values
from svlink_report_export.reference_attributes import present, source_attributes
from svlink_report_export.gene_evidence import (
    KINDS, OPEN_TARGETS, classify_record, evidence_types, load_index, merge_target, target_fields, write_index,
)


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def text_open(path):
    return gzip.open(path, 'rt', encoding='utf-8') if str(path).endswith('.gz') else Path(path).open(encoding='utf-8')


def schema(connection):
    connection.executescript('''
      PRAGMA journal_mode=DELETE; PRAGMA cache_size=-65536; PRAGMA temp_store=FILE;
      CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,row INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL,carrier_count INTEGER,json TEXT);
      CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,resource_id TEXT,resource TEXT,record_id TEXT,json TEXT);
      CREATE TABLE hits(variant_key TEXT,record_key TEXT,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,metric_status TEXT,type_match INTEGER,retained INTEGER,filter_reasons TEXT);
      CREATE TABLE variant_genes(variant_key TEXT,gene_id TEXT,resource TEXT,PRIMARY KEY(variant_key,gene_id,resource));
      CREATE TABLE variant_gene_evidence(variant_key TEXT,evidence TEXT,PRIMARY KEY(variant_key,evidence));
      CREATE TEMP TABLE record_gene_evidence(record_key TEXT,evidence TEXT,PRIMARY KEY(record_key,evidence));
      CREATE TABLE genes(gene_id TEXT PRIMARY KEY,json TEXT);
      CREATE TABLE resources(resource_id TEXT PRIMARY KEY,json TEXT);
      CREATE TABLE metadata(key TEXT PRIMARY KEY,json TEXT);
    ''')


def scan_normalized_input(connection, path, task_id, assembly):
    """Use the Java engine's parent/sub-event model; never re-parse complex events for rendering."""
    n = 0
    with text_open(path) as stream:
        for line in stream:
            v = json.loads(line)
            n += 1
            required = {'variantKey', 'ordinal', 'assembly', 'id', 'chrom', 'start', 'end', 'type', 'length', 'subEvents'}
            if not required.issubset(v) or v['ordinal'] != n or v['assembly'] != assembly or not v['subEvents']:
                raise ValueError('Invalid normalized input contract; rebuild with the current Java runtime')
            if v.get('format') is not None or v.get('genotypes') is not None:
                raise ValueError('Normalized annotation input must omit sample genotypes')
            af = frequency(v.get('af'), 'Saved input INFO/AF; not inferred from genotypes')['value']
            connection.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (v['variantKey'], n, v.get('row', n), v['id'], v['chrom'], v['start'], v['end'],
                                v['type'], v['length'], af, None, dump(v)))
            if n % 1000 == 0:
                connection.commit()
    connection.commit()
    if not n:
        raise ValueError('Java normalized input contains no SV records')
    return normalized_overview(connection, task_id, assembly)


def normalized_overview(connection, task_id, assembly):
    """The same saved sites statistics for Java materialization and replay; AF is never inferred from GT."""
    counts=collections.Counter();chroms=collections.Counter();lengths=collections.Counter()
    filters=collections.Counter();bins=collections.Counter();statuses=collections.Counter();qualities=collections.Counter();n=0;total_length=0
    for text, in connection.execute('SELECT json FROM variants ORDER BY ordinal'):
        v=json.loads(text);n+=1;counts[v['type']]+=1;chroms[v['chrom']]+=1;lengths[length_bin(v['length'])]+=1;total_length+=v['length']
        filters[str(v.get('filter') or 'MISSING').strip() or 'MISSING']+=1
        qualities['MISSING' if v.get('quality') is None or str(v['quality']).strip() in ('', '.') else 'PRESENT'] += 1
        freq=frequency(v.get('af'),'Saved input INFO/AF; not inferred from genotypes');af=freq['value'];statuses[freq['status']]+=1
        bucket='Missing' if freq['status']=='missing' else 'Invalid/unavailable' if af is None else '<1%' if af<.01 else '1-5%' if af<.05 else '5-50%' if af<.5 else '>=50%'
        bins[bucket]+=1
    passed = sum(count for state, count in filters.items() if state.upper() == 'PASS')
    unassessed = sum(count for state, count in filters.items() if state.upper() in ('.', 'MISSING'))
    return dict(taskId=task_id, genomeBuild=assembly, variantCount=n, sampleCount=0, samples=[],
                datasetType='ANNOTATED_SV', svTypeCounts=dict(counts), chromosomeCounts=dict(chroms),
                lengthBins=dict(lengths), alleleFrequencyBins=dict(bins), carrierBins={'Not calculable': n}, filterCounts=dict(filters),qualityCounts=dict(qualities),
                alleleFrequencyStatusCounts=dict(statuses),totalLength=total_length,meanLength=round(total_length/n,2) if n else 0,
                passCount=passed,filteredCount=n-passed-unassessed,unassessedFilterCount=unassessed)


def normalize_record(record):
    raw=record.get('rawAttributes','')
    prefix,source=embedded_source(raw)
    if prefix and source:
        record['rawAttributes']=sites_only_reference(raw)
        record['parsedAttributes'],_=parse_reference(record['rawAttributes'],record.get('recordId',''))
    record['resource'] = record.get('resource') or record.get('resourceLabel') or record['resourceId']
    record['resourceLabel'] = record['resource']
    fields = record.get('fields', [])
    if isinstance(fields, dict):
        fields = [{'field': key, 'value': value} for key, value in fields.items()]
    record['fields'] = fields
    for field in fields:
        if field.get('field') in ('attributes','raw') and isinstance(field.get('value'),str):
            field['value']=sites_only_reference(field['value'])
    attrs = record.get('parsedAttributes')
    if not attrs:
        attrs, ref = parse_reference(record.get('rawAttributes', ''), record.get('recordId', ''))
        if ref:
            record.setdefault('referenceType', ref['type'])
            record['referenceRecord'] = ref
    record['parsedAttributes'] = source_attributes(attrs or {})
    record['frequency'] = frequency(record['parsedAttributes'].get('AF'), 'Reference population INFO/AF', max(0, int(re.search(r':ALT(\d+)$', record.get('recordId', '')).group(1)) - 1) if re.search(r':ALT(\d+)$', record.get('recordId', '')) else 0)
    record['detailKey'] = record['recordKey']
    resource_id = record['resourceId']
    record['detailAsset'] = 'assets/annotation-details/' + resource_id + '/' + record_prefix(record['recordKey']) + '.js'
    pair = gene_from_record(record)
    if pair:
        record['geneId'], record['geneSymbol'] = pair
    return present(record)


def resource_run_id(run):
    return run.get('resourceId') or run.get('id')


def resource_audit(selected, run_map):
    """Build a resource-use audit from explicit per-resource execution states."""
    entries = []
    for resource in selected:
        run = run_map[resource['id']]
        status = run.get('status')
        if status in ('SUCCEEDED', 'SUCCEEDED_ZERO_HITS'):
            usage = 'ANNOTATION_HITS_CONFIRMED' if int(run.get('retainedHitCount', 0)) else 'CONFIGURED_NO_HITS'
        elif status == 'UNAVAILABLE':
            usage = 'UNAVAILABLE'
        else:
            usage = 'FAILED'
        entries.append({'relativePath': resource.get('path', resource['id']), 'resource': resource.get('label', resource['id']),
                        'status': usage, 'annotationHits': int(run.get('retainedHitCount', 0)),
                        'overlappingVariantCount': int(run.get('retainedVariantCount', 0)),
                        'executionStatus': status})
    confirmed = sum(item['status'] == 'ANNOTATION_HITS_CONFIRMED' for item in entries)
    return {'eccCount': len(entries), 'annotationEccCount': confirmed, 'entries': entries,
            'notes': ['Resource status is derived from the immutable annotate-ecc run manifest.',
                      'Transcript extraction is separate from SV annotation.',
                      'UNAVAILABLE and FAILED are not zero-hit results.']}


def import_resource(connection, directory, run, resource, shared=False):
    resource_id = resource['id']
    raw = directory / 'raw' / resource_id
    status = run.get('status')
    if status not in ('SUCCEEDED', 'SUCCEEDED_ZERO_HITS'):
        return
    records_file, hits_file = raw / 'records.jsonl.gz', raw / 'hits.tsv.gz'
    # Keep only reference records that participate in a candidate relationship.
    # The raw records stream remains untouched on disk, while the indexed report
    # avoids materialising millions of non-overlapping gene/interval features.
    connection.execute('CREATE TEMP TABLE IF NOT EXISTS candidate_keys(key TEXT PRIMARY KEY)')
    connection.execute('DELETE FROM candidate_keys')
    keys = []
    with text_open(hits_file) as stream:
        for hit in csv.DictReader(stream, delimiter='\t'):
            key = hit.get('record_key')
            if key:
                keys.append((key,))
                if len(keys) == 10000:
                    connection.executemany('INSERT OR IGNORE INTO candidate_keys VALUES(?)', keys)
                    keys.clear()
    connection.executemany('INSERT OR IGNORE INTO candidate_keys VALUES(?)', keys)
    records = []
    detail_bytes = 0
    export_attributes = set()
    evidence = evidence_types(resource) if not shared else ()
    with (contextlib.nullcontext() if shared else ObjectWriter(directory)) as objects, text_open(records_file) as stream:
        for line in stream:
            record = json.loads(line)
            if not connection.execute('DELETE FROM candidate_keys WHERE key=?', (record['recordKey'],)).rowcount:
                continue
            if shared:
                if record.get('sharedRef') != {'packageDigest': resource['packageDigest'], 'recordKey': record['recordKey']} or 'objectRef' in record:
                    raise ValueError('Invalid shared Java reference contract')
                record['resource'] = resource['label']
                compact = record
            else:
                record = normalize_record(record)
                kinds = classify_record(record, resource)
                for kind in kinds:
                    connection.execute('INSERT OR IGNORE INTO record_gene_evidence VALUES(?,?)',
                                       (record['recordKey'], kind))
                export_attributes.update(export_attribute_values(record))
                ref = objects.put(record)
                detail_bytes += ref['size']
                compact = compact_record(record, ref)
                if OPEN_TARGETS in evidence:
                    compact.update(target_fields(record, record.get('parsedAttributes') or {}, load_index()))
            records.append((record['recordKey'], resource_id, record['resource'], record['recordId'], dump(compact)))
            if len(records) == 1000:
                connection.executemany('INSERT OR IGNORE INTO reference_records VALUES(?,?,?,?,?)', records)
                records.clear()
    connection.executemany('INSERT OR IGNORE INTO reference_records VALUES(?,?,?,?,?)', records)
    if not shared:
        resource['exportAttributes'] = sorted(export_attributes - {'attributes'})
    if evidence:
        resource['geneEvidenceIndexed'] = evidence
    if connection.execute('SELECT 1 FROM candidate_keys LIMIT 1').fetchone():
        raise ValueError('Candidate references missing from raw resource output')
    rows = []
    def number(value, cls=float):
        return cls(value) if value not in ('', '.', 'null', 'NA', None) else None
    def boolean(value, default=1):
        if value in ('', '.', 'null', 'NA', None):
            return default
        if isinstance(value, bool):
            return int(value)
        return int(str(value).strip().lower() in ('1', 'true', 'yes', 'y'))
    with text_open(hits_file) as stream:
        for hit in csv.DictReader(stream, delimiter='\t'):
            rows.append((hit['variant_key'], hit['record_key'], hit.get('sub_event', '0'), number(hit.get('overlap_bp'), int),
                         number(hit.get('input_fraction')), number(hit.get('reference_fraction')), number(hit.get('reciprocal_overlap')),
                         hit.get('metric_status', 'not_evaluated'), boolean(hit.get('type_match'), None), boolean(hit.get('retained', '1')), hit.get('filter_reasons', '')))
            if len(rows) == 10000:
                connection.executemany('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)', rows)
                rows.clear()
    connection.executemany('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)', rows)
    connection.commit()
    return detail_bytes


def gene_from_record(record):
    attrs = record.get('parsedAttributes') or {}
    fm = {field['field']: str(field['value']) for field in record.get('fields', [])}
    gene_id = record.get('geneId') or attrs.get('gene_id') or attrs.get('gene') or fm.get('gene_id')
    symbol = record.get('geneSymbol') or attrs.get('gene_name') or attrs.get('gene_symbol') or attrs.get('gene') or fm.get('name') or gene_id
    if not gene_id:
        return None
    return re.sub(r'\.\d+$', '', str(gene_id)), str(symbol or gene_id)


def finish_indexes(connection, overview, resources, include_filtered=False):
    # Filtered HTML has already selected its relationship occurrences in SQL.
    # Count those occurrences without rewriting their original retained state.
    visible = '1=1' if include_filtered else 'h.retained=1'
    connection.executescript('''
      CREATE INDEX hits_variant ON hits(variant_key,retained);
      CREATE INDEX hits_record ON hits(record_key,retained);
      CREATE INDEX records_resource ON reference_records(resource_id,record_id);
      CREATE INDEX records_label ON reference_records(resource,record_id);
      CREATE INDEX variants_type_length ON variants(type,length);
      CREATE INDEX variants_chrom_start ON variants(chrom,start);
      CREATE INDEX variants_id ON variants(id);
    ''')
    genes = {}
    gene_resources = [r['id'] for r in resources if r['category'] == 'gene']
    connection.execute('CREATE TEMP TABLE record_genes(record_key TEXT,gene_id TEXT,resource TEXT)')
    relation_batch = []
    for resource_id in gene_resources:
        for row in connection.execute('SELECT json FROM reference_records WHERE resource_id=?', (resource_id,)):
            record = json.loads(row[0])
            pair = gene_from_record(record)
            if not pair:
                continue
            gene_id, symbol = pair
            gene = genes.setdefault(gene_id, {'id': gene_id, 'symbol': symbol, 'variantCount': 0, 'variants': [], 'evidence': [], 'features': [], 'resources': []})
            if gene['symbol'] == gene_id:
                gene['symbol'] = symbol
            merge_target(gene, record)
            if record['resource'] not in gene['resources']:
                gene['resources'].append(record['resource'])
            relation_batch.append((record['recordKey'], gene_id, record['resource']))
            if len(relation_batch) == 1000:
                connection.executemany('INSERT INTO record_genes VALUES(?,?,?)', relation_batch)
                relation_batch.clear()
    connection.executemany('INSERT INTO record_genes VALUES(?,?,?)', relation_batch)
    connection.execute('CREATE INDEX record_genes_key ON record_genes(record_key)')
    connection.execute('INSERT OR IGNORE INTO variant_genes SELECT h.variant_key,g.gene_id,g.resource FROM hits h JOIN record_genes g ON h.record_key=g.record_key WHERE '+visible)
    overview['geneEvidenceAvailable'] = sorted({
        kind for r in resources for kind in r.get('geneEvidenceIndexed', [])
        if kind in KINDS
    })
    if OPEN_TARGETS in overview['geneEvidenceAvailable']:
        overview['openTargetsEvidence'] = load_index()['snapshot']
    connection.executescript('CREATE INDEX gene_variants ON variant_genes(gene_id,variant_key);')
    for gene_id, variant_key in connection.execute('SELECT DISTINCT gene_id,variant_key FROM variant_genes ORDER BY gene_id,variant_key'):
        genes[gene_id]['variants'].append(variant_key)
    for gene_id, gene in genes.items():
        gene['variantCount'] = len(gene['variants'])
        connection.execute('INSERT INTO genes VALUES(?,?)', (gene_id, dump(gene)))
    connection.execute("""
        INSERT OR IGNORE INTO variant_gene_evidence
        SELECT h.variant_key, e.evidence FROM record_gene_evidence e
        JOIN hits h ON h.record_key=e.record_key
        WHERE h.retained=1 AND (e.evidence<>'open_targets_disease' OR EXISTS (
            SELECT 1 FROM record_genes rg JOIN genes g ON g.gene_id=rg.gene_id
            WHERE rg.record_key=e.record_key AND json_extract(g.json,'$.openTargetsGeneId') IS NOT NULL
        ))
    """)
    overview['geneCount'] = len(genes)
    overview['annotationHitCount'] = connection.execute('SELECT COUNT(*) FROM hits h WHERE '+visible).fetchone()[0]
    overview['candidateAnnotationHitCount'] = connection.execute('SELECT COUNT(*) FROM hits').fetchone()[0]
    overview['annotatedVariantCount'] = connection.execute('SELECT COUNT(DISTINCT variant_key) FROM hits h WHERE '+visible).fetchone()[0]
    coverage, matrix, raw_matrix = [], {}, {}
    for resource in resources:
        name = resource['label']
        counts = connection.execute('SELECT COUNT(*),COUNT(DISTINCT h.record_key),COUNT(DISTINCT h.variant_key) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE '+visible+' AND r.resource_id=?', (resource['id'],)).fetchone()
        coverage.append({'resource': name, 'resourceId': resource['id'], 'hitCount': counts[0], 'uniqueRecordCount': counts[1], 'overlappingVariantCount': counts[2]})
        matrix[name] = dict(connection.execute('SELECT v.type,COUNT(DISTINCT h.variant_key) FROM hits h JOIN reference_records r ON r.record_key=h.record_key JOIN variants v ON v.variant_key=h.variant_key WHERE '+visible+' AND r.resource_id=? GROUP BY v.type', (resource['id'],)))
        raw_matrix[name] = dict(connection.execute('SELECT v.type,COUNT(*) FROM hits h JOIN reference_records r ON r.record_key=h.record_key JOIN variants v ON v.variant_key=h.variant_key WHERE '+visible+' AND r.resource_id=? GROUP BY v.type', (resource['id'],)))
    known = [r['label'] for r in resources if r['category'] == 'known_sv']
    marks = ','.join('?' for _ in known) or 'NULL'
    k = connection.execute('SELECT COUNT(*),COUNT(DISTINCT h.record_key),COUNT(DISTINCT h.variant_key) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE '+visible+' AND r.resource IN (' + marks + ')', known).fetchone()
    overview.update(resourceCoverage=coverage, annotationResources=[r['label'] for r in resources], resourceVariantTypeCounts=matrix,
                    resourceTypeCounts=raw_matrix, knownSvCount=k[1], knownSvUniqueRecordCount=k[1], knownSvHitCount=k[0], knownSvOverlappingVariantCount=k[2])
    overview['countDefinitions'] = {'annotationHitCount': 'Retained input sub-event / reference record relations', 'annotatedVariantCount': 'Distinct input records with retained annotation', 'resourceVariantTypeCounts': 'Distinct input records per resource and input SV type', 'knownSvCount': 'Distinct resource records, not input SVs; sources are not independent confirmations'}
    if include_filtered:
        overview['countDefinitions'].update(annotationHitCount='Input sub-event / reference record relations matching the recorded export filters',annotatedVariantCount='Distinct input records with relations matching the recorded export filters')
    connection.commit()
    return list(genes.values())


def write_js(path, name, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('window.' + name + '=' + dump(value).replace('</', '<\\/') + ';', encoding='utf-8')


def offline_summary_assets(connection, output, include_details=True):
    """Write a compact per-input-SV index without shipping all hit details."""
    detail_root = output / 'assets' / 'resource-details'
    if detail_root.exists():
        shutil.rmtree(detail_root)
    detail_root.mkdir(parents=True, exist_ok=True)
    rows = connection.execute('SELECT variant_key,ordinal,id,chrom,start,end,type,length,af,carrier_count FROM variants ORDER BY ordinal')
    # Retain one existing 250-input asset chunk, including only its representative
    # details, rather than every input/resource detail across the complete task.
    with (output/'assets/variant-index.js').open('w', encoding='utf-8') as stream:
        stream.write('window.__SVLINK_VARIANT_INDEX__=[')
        first = True
        for chunk_id, group in itertools.groupby(rows, lambda row: (row[1]-1)//250):
            variants = list(group)
            keys = [row[0] for row in variants]
            marks = ','.join('?' for _ in keys)
            resource_by_variant = collections.defaultdict(list)
            summaries_by_variant = collections.defaultdict(dict)
            details = {}
            query = '''SELECT h.variant_key,r.resource,r.record_id,r.json FROM hits h
                       JOIN reference_records r ON r.record_key=h.record_key
                       WHERE h.retained=1 AND h.variant_key IN (''' + marks + ''')
                       ORDER BY h.variant_key,r.resource'''
            for variant_key, resource, record_id, record_json in connection.execute(query, keys):
                if resource not in resource_by_variant[variant_key]:
                    resource_by_variant[variant_key].append(resource)
                summary = summaries_by_variant[variant_key].setdefault(resource, {'count': 0, 'records': []})
                summary['count'] += 1
                if record_id and len(summary['records']) < 5 and not any(item['recordId'] == record_id for item in summary['records']):
                    compact = json.loads(record_json)
                    if include_details:
                        detail_key = variant_key + '|' + resource + '|' + record_id
                        detail = {key: compact.get(key) for key in (
                            'recordId', 'resourceId', 'resource', 'resourceLabel', 'release', 'assembly',
                            'referenceCoordinates', 'referenceType', 'frequency', 'sourceEccRow',
                            'geneId', 'geneSymbol', 'feature', 'associationKind', 'identifierPolicy') if compact.get(key) is not None}
                        if not summary['records'] and compact.get('objectRef'):
                            full = detail_record(output.parent, compact)
                            for key in ('parsedAttributes', 'rawAttributes', 'fields'):
                                if full.get(key) is not None:
                                    detail[key] = full[key]
                        details[detail_key] = detail
                    summary['records'].append({'recordId': record_id, 'recordKey': compact.get('recordKey') or variant_key + '|' + resource + '|' + record_id})
            genes_by_variant = collections.defaultdict(list)
            query = '''SELECT vg.variant_key,vg.gene_id,coalesce(json_extract(g.json,'$.symbol'),vg.gene_id)
                       FROM variant_genes vg LEFT JOIN genes g ON g.gene_id=vg.gene_id
                       WHERE vg.variant_key IN (''' + marks + ''') ORDER BY vg.variant_key,vg.gene_id'''
            for variant_key, gene_id, symbol in connection.execute(query, keys):
                value = {'id': gene_id, 'symbol': symbol or gene_id}
                if value not in genes_by_variant[variant_key]:
                    genes_by_variant[variant_key].append(value)
            for row in variants:
                value = [*row, resource_by_variant.get(row[0], []), genes_by_variant.get(row[0], []), summaries_by_variant.get(row[0], {})]
                if not first:
                    stream.write(',')
                stream.write(dump(value).replace('</', '<\\/'))
                first = False
            if details:
                path = detail_root / (str(chunk_id).zfill(6) + '.js')
                path.write_text('window.__SVLINK_RESOURCE_DETAILS__=Object.assign(window.__SVLINK_RESOURCE_DETAILS__||{},' + dump(details) + ');', encoding='utf-8')
        stream.write('];')
    write_js(output / 'assets' / 'entities-data.js', '__SVLINK_ENTITIES__', {'genes': []})


def offline_assets(connection, output, genes, resources, object_root=None, reader=None, include_filtered=False, overview=None):
    visible = '1=1' if include_filtered else 'h.retained=1'
    object_root = object_root or output.parent
    from svlink_report_export.point_annotations import write_assets
    write_assets(connection, output, resources, object_root, reader)
    assets = output / 'assets'
    compact = []
    gene_by_variant = collections.defaultdict(list)
    symbols = {g['id']: g['symbol'] for g in genes}
    for key, gene_id in connection.execute('SELECT DISTINCT variant_key,gene_id FROM variant_genes'):
        gene_by_variant[key].append({'id': gene_id, 'symbol': symbols[gene_id]})
    resource_masks = collections.defaultdict(set)
    for key, resource in connection.execute('SELECT DISTINCT h.variant_key,r.resource FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE '+visible):
        resource_masks[key].add(resource)
    for row in connection.execute('SELECT variant_key,ordinal,id,chrom,start,end,type,length,af,carrier_count FROM variants ORDER BY ordinal'):
        compact.append([*row, sorted(resource_masks[row[0]]), gene_by_variant.get(row[0], [])])
    write_js(assets / 'variant-index.js', '__SVLINK_VARIANT_INDEX__', compact)
    write_js(assets / 'entities-data.js', '__SVLINK_ENTITIES__', {'genes': [{k: v for k, v in g.items() if k not in ('variants', 'features')} for g in genes]})
    # Shards contain relations, never duplicate reference attributes.
    shard_id, shard = None, {}
    query = '''SELECT v.ordinal,v.json,h.record_key,r.resource,r.record_id,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status,h.type_match,r.resource_id,v.variant_key,h.sub_event,h.retained,h.filter_reasons,json_extract(r.json,'$.associationKind'),json_extract(r.json,'$.identifierPolicy')
               FROM variants v LEFT JOIN hits h ON h.variant_key=v.variant_key AND '''+visible+''' LEFT JOIN reference_records r ON r.record_key=h.record_key ORDER BY v.ordinal'''
    def save_shard(index, values):
        if index is not None:
            file = assets / 'variants' / ('%06d.js' % index)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('window.__SVLINK_VARIANT_CHUNKS__=window.__SVLINK_VARIANT_CHUNKS__||{};window.__SVLINK_VARIANT_CHUNKS__[' + str(index) + ']=' + dump(values) + ';', encoding='utf-8')
    for row in connection.execute(query):
        index = (row[0] - 1) // 250
        if index != shard_id:
            save_shard(shard_id, shard)
            shard_id, shard = index, {}
        key = row[12]
        if key not in shard:
            shard[key] = {**json.loads(row[1]), 'geneRefs': gene_by_variant.get(key, []), 'annotations': []}
        variant = shard[key]
        if row[2]:
            variant['annotations'].append({'resource': row[3], 'resourceId': row[11], 'recordId': row[4], 'detailKey': row[2],
                                           'detailAsset': 'assets/annotation-details/' + row[11] + '/' + record_prefix(row[2]) + '.js',
                                           'overlap': {'bp': row[5], 'inputFraction': row[6], 'referenceFraction': row[7], 'reciprocal': row[8], 'status': row[9]}, 'typeMatch': None if row[10] is None else bool(row[10]),
                                           'subEvent': row[13], 'retained': None if row[14] is None else bool(row[14]), 'filterReasons': row[15],
                                           'associationKind': row[16], 'identifierPolicy': row[17]})
    save_shard(shard_id, shard)
    # One resource search dictionary is loaded only when that resource is searched/exported.
    for resource in resources:
        search_by_id = collections.defaultdict(set)
        query = '''SELECT r.record_id,v.ordinal FROM reference_records r JOIN hits h ON h.record_key=r.record_key
                   JOIN variants v ON v.variant_key=h.variant_key WHERE r.resource_id=? AND '''+visible
        for record_id, ordinal in connection.execute(query, (resource['id'],)):
            search_by_id[record_id].add(ordinal)
        search = [[key, sorted(values)] for key, values in search_by_id.items()]
        file = assets / 'resource-search' / (resource['id'] + '.js')
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('window.__SVLINK_RESOURCE_SEARCH__=window.__SVLINK_RESOURCE_SEARCH__||{};window.__SVLINK_RESOURCE_SEARCH__[' + dump(resource['label']) + ']=' + dump(search) + ';', encoding='utf-8')
    # Stream hash-prefix bundles: close each file as soon as its prefix is complete.
    previous, stream, written_bundles = None, None, set()
    try:
        for key, text in connection.execute('SELECT record_key,json FROM reference_records ORDER BY resource_id,record_key'):
            record = detail_record(object_root, json.loads(text),reader)
            path = assets / 'annotation-details' / record['resourceId'] / (record_prefix(key) + '.js')
            if path != previous:
                if stream:
                    stream.close()
                path.parent.mkdir(parents=True, exist_ok=True)
                stream = path.open('a' if path in written_bundles else 'w', encoding='utf-8')
                if path not in written_bundles:
                    stream.write('window.__SVLINK_ANNOTATION_DETAILS__=window.__SVLINK_ANNOTATION_DETAILS__||{};\n')
                    written_bundles.add(path)
                previous = path
            stream.write('window.__SVLINK_ANNOTATION_DETAILS__[' + dump(key) + ']=' + dump(record) + ';\n')
    finally:
        if stream:
            stream.close()
    evidence_index = {kind: set() for kind in (overview or {}).get('geneEvidenceAvailable', []) if kind in KINDS}
    if evidence_index:
        for key, kind in connection.execute('SELECT variant_key,evidence FROM variant_gene_evidence'):
            if kind in evidence_index:
                evidence_index[kind].add(key)
        write_index(output, evidence_index, (overview or {}).get('openTargetsEvidence'))


def write_text_exports(connection, directory):
    text_dir = directory / 'text'
    text_dir.mkdir(exist_ok=True)
    with gzip.open(text_dir / 'annotation-hits.tsv.gz', 'wt', encoding='utf-8') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['variant_key', 'variant_id', 'resource', 'record_key', 'record_id', 'sub_event', 'overlap_bp', 'input_fraction', 'reference_fraction', 'reciprocal_overlap', 'metric_status', 'type_match', 'retained', 'filter_reasons'])
        query = 'SELECT h.variant_key,v.id,r.resource,h.record_key,r.record_id,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status,h.type_match,h.retained,h.filter_reasons FROM hits h JOIN variants v ON v.variant_key=h.variant_key JOIN reference_records r ON r.record_key=h.record_key ORDER BY v.ordinal,r.resource'
        for row in connection.execute(query):
            writer.writerow(row)
    with gzip.open(text_dir / 'reference-records.tsv.gz', 'wt', encoding='utf-8') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['record_key', 'resource', 'record_id', 'record_json'])
        writer.writerows(connection.execute('SELECT record_key,resource,record_id,json FROM reference_records'))
    with gzip.open(text_dir / 'variants.tsv.gz', 'wt', encoding='utf-8') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['variant_key', 'variant_id', 'contig', 'start', 'end', 'type', 'length', 'input_af', 'carrier_count'])
        writer.writerows(connection.execute('SELECT variant_key,id,chrom,start,end,type,length,af,carrier_count FROM variants ORDER BY ordinal'))


def validate_published_index(connection, directory, manifest, overview, resources, lock):
    """Validate the immutable index immediately before it becomes publishable."""
    integrity = connection.execute('PRAGMA integrity_check').fetchone()
    if integrity is None or integrity[0] != 'ok':
        raise ValueError('SQLite integrity check failed: ' + str(integrity[0] if integrity else 'no result'))

    required = {
        'variants': 'table', 'resources': 'table', 'metadata': 'table', 'genes': 'table',
        'variant_genes': 'table', '_variant_keys': 'table', '_resource_slots': 'table',
        '_record_payloads': 'table', '_reference_records': 'table', '_hit_codes': 'table',
        '_hits': 'table', 'hits': 'view', 'reference_records': 'view',
    }
    for name, kind in required.items():
        row = connection.execute('SELECT type FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if row is None or row[0] != kind:
            raise ValueError(f'Published index is missing {kind} {name}')
    for name in ('hits_variant', 'hits_record', 'records_resource', 'variants_type_length', 'variants_chrom_start', 'variants_id'):
        if connection.execute('SELECT 1 FROM sqlite_master WHERE type="index" AND name=?', (name,)).fetchone() is None:
            raise ValueError('Published index is missing index ' + name)

    index_schema = connection.execute("SELECT json FROM metadata WHERE key='indexSchema'").fetchone()
    if not index_schema or json.loads(index_schema[0]) != manifest.get('indexSchema'):
        raise ValueError('Published index schema metadata mismatch')
    if manifest.get('indexSchema') != 'svevi-integer-relations/v2':
        raise ValueError('Unsupported published index schema')

    counts = {
        'variantCount': connection.execute('SELECT count(*) FROM variants').fetchone()[0],
        'referenceRecordCount': connection.execute('SELECT count(*) FROM reference_records').fetchone()[0],
        'candidateAnnotationHitCount': connection.execute('SELECT count(*) FROM hits').fetchone()[0],
        'annotationHitCount': connection.execute('SELECT count(*) FROM hits WHERE retained=1').fetchone()[0],
    }
    if counts['variantCount'] != overview['variantCount']:
        raise ValueError('Published variant count differs from overview')
    if counts['candidateAnnotationHitCount'] != overview.get('candidateAnnotationHitCount', counts['candidateAnnotationHitCount']):
        raise ValueError('Published candidate hit count differs from overview')
    if counts['annotationHitCount'] != overview['annotationHitCount']:
        raise ValueError('Published retained hit count differs from overview')
    existing_counts = manifest.get('publishedIndexCounts')
    if existing_counts is not None and existing_counts != counts:
        raise ValueError('Published index count manifest mismatch')

    for resource in resources:
        actual = connection.execute('''SELECT count(*),coalesce(sum(h.retained),0),count(DISTINCT h.record_key),
             count(DISTINCT h.variant_key),count(DISTINCT CASE WHEN h.retained=1 THEN h.variant_key END)
             FROM hits h JOIN reference_records r ON r.record_key=h.record_key
             WHERE r.resource_id=?''', (resource['id'],)).fetchone()
        expected = tuple(int(resource.get(key, 0)) for key in (
            'rawHitCount', 'retainedHitCount', 'matchedRecordCount',
            'overlappingVariantCount', 'retainedVariantCount'))
        if tuple(actual) != expected:
            raise ValueError('Published resource counter differs from Java run: ' + resource['id'])

    if lock is not None:
        if manifest.get('analysisLock') != lock:
            raise ValueError('Published analysis lock differs from manifest')
        lock_resources = {entry['id']: entry for entry in lock.get('resources', [])}
        slots = {row[0]: row[1] for row in connection.execute('SELECT resource_id,digest FROM _resource_slots')}
        if set(slots) != set(lock_resources):
            raise ValueError('Published resource slots differ from analysis lock')
        for resource_id, entry in lock_resources.items():
            if slots.get(resource_id) != entry.get('packageDigest'):
                raise ValueError('Published resource package digest differs from analysis lock: ' + resource_id)

    return counts


def build(args):
    started = time.monotonic()
    profile = getattr(args, 'profile', 'portable')
    if profile not in ('portable', 'server'):
        raise ValueError('Unsupported report profile')
    output, directory = args.output, args.annotation_dir
    output.mkdir(parents=True, exist_ok=True)
    (output / 'data').mkdir(exist_ok=True)
    (output / 'assets').mkdir(exist_ok=True)
    context_only = getattr(args, 'reference_context_only', False)
    context = None
    context_path = directory / 'dbnsfp.json'
    if context_path.is_file():
        context = json.loads(context_path.read_text())
    if context_only and (not context or context.get('status') != 'READY'
                         or not re.fullmatch('[a-f0-9]{64}', context.get('generation', ''))):
        raise ValueError('Reference-context-only report requires a READY dbNSFP generation')
    shared = (directory / 'analysis.lock').is_file()
    if context_only and shared:
        raise ValueError('Reference-context-only cannot bypass the ordinary resource lock')
    lock = json.loads((directory / 'analysis.lock').read_text()) if shared else None
    if shared and (lock.get('resultSchemaVersion') != 4 or lock.get('renderSchemaVersion') != 2):
        raise ValueError('Unsupported Java result/render contract')
    if shared:
        if digest(directory/'input-variants.jsonl.gz') != lock.get('normalizedInputSha256'):
            raise ValueError('Normalized Java input checksum differs from lock')
        if digest(args.vcf) != lock.get('inputSha256'):
            raise ValueError('Analyzed input checksum differs from Java lock')
        engine_manifest=json.loads((directory/'engine-manifest.json').read_text())
        if engine_manifest.get('analysisLock') != lock:
            raise ValueError('Java engine manifest differs from lock')
    catalog = [] if context_only else json.loads((directory / 'local-resources.json' if shared else args.catalog).read_text())
    run_file = directory / 'resource-runs.json'
    run_data = json.loads(run_file.read_text()) if run_file.is_file() else []
    if not context_only and not run_file.is_file():
        raise ValueError('Ordinary annotation reports require resource execution states')
    runs = run_data if isinstance(run_data, list) else run_data.get('resources') or run_data.get('runs') or []
    if context_only and any(run.get('status') != 'NOT_SELECTED' for run in runs):
        raise ValueError('Reference-context-only cannot omit selected ordinary resources')
    run_map = {resource_run_id(run): run for run in runs}
    selected = [r for r in catalog if r['id'] in run_map and run_map[r['id']].get('status') != 'NOT_SELECTED']
    active = [r for r in selected if run_map[r['id']].get('status') in ('SUCCEEDED', 'SUCCEEDED_ZERO_HITS')]
    if shared:
        identities={r['id']:r for r in lock['resources']}
        if set(identities) != {r['id'] for r in selected} or len(selected)!=len(identities):
            raise ValueError('Java resource selection differs from lock')
        for r in selected:
            if any(r.get(k)!=identities[r['id']].get(k) for k in ('packageDigest','dataDigest','schemaDigest','indexDigest')):
                raise ValueError('Java resource identity differs from lock')
    if not active and not context_only:
        raise RuntimeError('No annotation resource completed successfully; raw logs retained.')
    if (directory / 'results.sqlite').exists():
        raise RuntimeError('A published task index already exists; create a new task instead of overwriting it.')
    temporary = directory / 'results.v3.sqlite.building'
    prepared = getattr(args, 'prepared_index', None)
    if prepared is not None and prepared.resolve() != temporary.resolve():
        raise ValueError('Prepared index must be the task staging database')
    if temporary.exists() and prepared is None:
        raise RuntimeError('Unfinished v3 build exists. Preserve it and create a new task directory for a clean rebuild.')
    normalized_input = directory / 'input-variants.jsonl.gz'
    if not normalized_input.is_file():
        raise ValueError('Java normalized input snapshot is required; rebuild annotation with the current runtime')
    if prepared is not None:
        if not temporary.is_file():
            raise ValueError('Prepared Java index is missing')
        connection = sqlite3.connect(temporary.resolve().as_uri() + '?mode=ro', uri=True)
        connection.execute('PRAGMA query_only=ON')
        def metadata(name):
            row = connection.execute('SELECT json FROM metadata WHERE key=?', (name,)).fetchone()
            if row is None:
                raise ValueError('Missing prepared metadata: ' + name)
            return json.loads(row[0])
        writer = metadata('resultWriter')
        if (writer.get('contract') != 'svevi-java-result-writer/v1'
                or writer.get('taskId') != args.task_id or writer.get('assembly') != args.assembly
                or writer.get('profile') != profile or writer.get('shared') != shared
                or writer.get('contextOnly') != context_only
                or writer.get('normalizedInputSha256') != digest(normalized_input)
                or writer.get('sourceInputSha256') != digest(args.vcf)
                or writer.get('analysisLock') != lock):
            raise ValueError('Prepared Java index differs from render request')
        overview, resources, genes = (metadata(name) for name in ('overview', 'resources', 'genes'))
        if metadata('resource-runs') != runs:
            raise ValueError('Prepared Java resource execution states changed')
    else:
        connection = sqlite3.connect(temporary)
        schema(connection)
        print('[report] importing saved Java normalized input', flush=True)
        overview = scan_normalized_input(connection, normalized_input, args.task_id, args.assembly)
        resources = []
        for entry in selected:
            run = run_map[entry['id']]
            value = {**entry, **run, 'name': entry['label'], 'version': entry['release'],
                     'path': 'package:'+entry['packageDigest'] if shared else str(args.resource_root / entry['path'])}
            print('[report] import ' + entry['id'], flush=True)
            value['indexedDetailBytes'] = import_resource(connection, directory, run, value, shared) or 0
            resources.append(value)
            connection.execute('INSERT INTO resources VALUES(?,?)', (entry['id'], dump(value)))
            connection.commit()
        if shared:
            if overview['variantCount']!=lock['inputRecordCount']:
                raise ValueError('Normalized Java input count differs from lock')
            dangling=connection.execute('''SELECT count(*) FROM hits h LEFT JOIN variants v ON v.variant_key=h.variant_key
                LEFT JOIN reference_records r ON r.record_key=h.record_key WHERE v.variant_key IS NULL OR r.record_key IS NULL OR
                NOT EXISTS(SELECT 1 FROM json_each(v.json,'$.subEvents') s WHERE CAST(json_extract(s.value,'$.subEvent') AS TEXT)=h.sub_event)''').fetchone()[0]
            if dangling:raise ValueError('Java result relation/sub-event closure violation')
            for resource in resources:
                actual=connection.execute('''SELECT count(*),coalesce(sum(h.retained),0),count(DISTINCT h.record_key),
                     count(DISTINCT h.variant_key),count(DISTINCT CASE WHEN h.retained=1 THEN h.variant_key END)
                     FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE r.resource_id=?''',(resource['id'],)).fetchone()
                for key,value in zip(('rawHitCount','retainedHitCount','matchedRecordCount','overlappingVariantCount','retainedVariantCount'),actual):
                    if resource.get(key)!=value:raise ValueError('Java declared counter differs from result: '+key)
        print('[report] building indexes', flush=True)
        genes = finish_indexes(connection, overview, resources)
    manifest = {'taskId': args.task_id, 'generatedAt': dt.datetime.now(dt.timezone.utc).isoformat(), 'status': 'complete' if len(active) == len(selected) else 'partial',
                'assembly': {'value': args.assembly, 'provenance': 'explicit_task_configuration'},
                'analysisScope': {'status': 'full', 'description': 'Full original input: ' + str(overview['variantCount']) + ' records, ' + str(overview['sampleCount']) + ' samples. All selected resources have explicit execution states.'},
                'sourceVcf': str(args.vcf), 'sourceAnnotation': str(directory / 'raw'), 'inputChecksums': [{'path': str(args.vcf), 'sha256': digest(args.vcf), 'size': args.vcf.stat().st_size}],
                'resourceSnapshots': resources, 'resourceRuns': runs, 'countDefinitions': overview['countDefinitions'], 'reportSchemaVersion': 2, 'parser': 'SVLINK annotate-ecc + normalized streaming report',
                'knownSvFilters': run_data.get('knownSvFilters', {}) if isinstance(run_data, dict) else {}, 'offlineChunkSize': 250,
                'storageSchemaVersion': 3, 'detailStorage': 'independent_gzip_members',
                'indexedDetailBytes': sum(r['indexedDetailBytes'] for r in resources)}
    manifest['conservationSummary'] = {r['id']: r['scoreSummary'] for r in runs
                                       if r.get('status', '').startswith('SUCCEEDED') and 'scoreSummary' in r}
    if prepared is not None:
        manifest['resultWriter'] = writer
        manifest['publishedIndexCounts'] = {
            'variantCount': connection.execute('SELECT count(*) FROM variants').fetchone()[0],
            'referenceRecordCount': connection.execute('SELECT count(*) FROM reference_records').fetchone()[0],
            'candidateAnnotationHitCount': connection.execute('SELECT count(*) FROM hits').fetchone()[0],
            'annotationHitCount': connection.execute('SELECT count(*) FROM hits WHERE retained=1').fetchone()[0],
        }
    manifest['resourceAudit'] = resource_audit(selected, run_map)
    manifest['reportProfile'] = profile
    manifest['textExportsAvailable'] = not shared and profile == 'portable'
    manifest['deferredAssets'] = ['offline_variant_previews', 'text_exports', 'locus_javascript'] if profile == 'server' else []
    manifest.update(parser='Java normalized parent/sub-event model',
                    normalizedInputSha256=digest(normalized_input), genotypesIncluded=False)
    if context_only:
        manifest['referenceContext'] = context
        manifest['analysisScope']['description'] = str(overview['variantCount']) + ' input SV records; dbNSFP reference background is stored separately, with no ordinary annotation resources.'
    elif context and context.get('status') == 'FAILED':
        manifest['referenceContext'] = {'status': 'FAILED', 'assembly': args.assembly}
        manifest['status'] = 'partial'
    if shared:
        manifest.update(storageSchemaVersion=4, detailStorage='shared_package', analysisLock=lock,
                        engine=lock['engine'], engineProfile=lock['engineProfile'], knownSvFilters=lock['filters'],
                        genotypesIncluded=False, parser='Java normalized parent/sub-event model')
        manifest['analysisScope'] = dict(status='first_n_records' if lock.get('inputTruncated', False) else 'full',
                                         description=f'{overview["variantCount"]} normalized sites; logical shared references')
    filtering_path = directory / 'input-filtering.json'
    if filtering_path.is_file():
        filtering = json.loads(filtering_path.read_text())
        if filtering['annotatedRecords'] != overview['variantCount']:
            raise ValueError('Input filtering count differs from analyzed variant count')
        invalid_intervals = filtering.get('removedByInvalidInterval')
        if invalid_intervals is not None:
            if filtering['consideredRecords'] != filtering['annotatedRecords'] + filtering['removedByLength'] + invalid_intervals:
                raise ValueError('Input filtering counts do not add up to the considered records')
            if filtering['originalRecords'] != filtering['consideredRecords'] + filtering['skippedByRecordLimit']:
                raise ValueError('Input filtering counts do not add up to the original records')
        invalid_note = '' if invalid_intervals is None else f"excluded {invalid_intervals:,} with invalid intervals; "
        manifest['inputFiltering'] = filtering
        manifest['analysisScope'] = dict(status='filtered_input', description=(
            f"Input: {filtering['originalRecords']:,} SVs; considered the first {filtering['consideredRecords']:,}; "
            f"removed {filtering['removedByLength']:,} longer than {filtering['maxSvLengthBp']:,} bp; "
            f"{invalid_note}annotated {filtering['annotatedRecords']:,}. Skipped {filtering['skippedByRecordLimit']:,} beyond the record limit."))
    figures = {}
    try:
        from .plot_report import build_figures, HAS_SCIENCE_STACK
        figures = build_figures({'overview': overview}, output / 'assets')
        manifest['plotting'] = {
            'engine': 'matplotlib + seaborn + scienceplots' if HAS_SCIENCE_STACK else 'dependency-free SVG fallback',
            'status': 'complete',
            'optionalScienceStack': HAS_SCIENCE_STACK,
        }
    except ImportError as error:
        manifest['plotting'] = {'status': 'unavailable', 'error': str(error)}
    full_offline = (not shared and overview['variantCount'] <= int(os.environ.get('SVLINK_HTML_MAX_VARIANTS', '20000'))
                    and overview['annotationHitCount'] <= int(os.environ.get('SVLINK_HTML_MAX_HITS', '500000'))
                    and manifest['indexedDetailBytes'] <= int(os.environ.get('SVLINK_HTML_MAX_DETAIL_BYTES', str(512 * 1024 * 1024))))
    manifest['offlineExplorerAvailable'] = full_offline
    manifest['offlineScope'] = 'complete' if full_offline else 'summary_only'
    if profile == 'server':
        manifest.update(offlineExplorerAvailable=False, offlineVariantIndexAvailable=False, offlineScope='server_only')
    elif full_offline:
        print('[report] offline shards', flush=True)
        offline_assets(connection, output, genes, resources, directory, overview=overview)
    else:
        print('[report] lightweight variant index', flush=True)
        offline_summary_assets(connection, output)
        manifest['offlineVariantIndexAvailable'] = True
    print('[report] text exports', flush=True)
    if not shared and profile == 'portable':
        write_text_exports(connection, directory)
    shared_gene_loci = {}
    for run in runs:
        if run.get('sharedGeneLocus') and run.get('status') in ('SUCCEEDED', 'SUCCEEDED_ZERO_HITS'):
            reference = run['sharedGeneLocus']
            source = str(run.get('id') or run.get('resourceId') or '').lower()
            if source == 'gene':
                source = 'gencode'
            if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,127}', source):
                raise ValueError('Invalid gene locus resource ID')
            if source in shared_gene_loci:
                raise ValueError('Cannot select two gene locus versions for the same source')
            shared_gene_loci[source] = reference
    if shared_gene_loci:
        from .gene_locus_store import locate
        for ref in shared_gene_loci.values():
            locate(os.environ.get('SVLINK_GENE_LOCUS_ROOT'), ref)
        manifest['sharedGeneLoci'] = shared_gene_loci
        manifest['locusPreparation'] = 'shared_index_on_demand'
    loci_paths = {}
    if shared:
        for resource in resources:
            if resource.get('locusInputFile'):
                candidate = (directory/resource['locusInputFile']).resolve()
                if not candidate.is_relative_to(directory.resolve()) or not candidate.is_file():
                    raise ValueError('Invalid Java locus input')
                loci_paths[resource['label']] = candidate
    for source, supplied, filename in [('GENCODE', args.gencode_gtf, 'GENCODE.from-ecc.gtf'), ('RefSeq', args.refseq_gtf, 'RefSeq.from-ecc.gtf')]:
        if ('refseq' if source == 'RefSeq' else 'gencode') in shared_gene_loci:
            continue
        candidate = supplied or directory / 'locus-inputs' / filename
        resource_id = 'gene' if source == 'GENCODE' else 'refseq'
        discovered = run_map.get(resource_id, {}).get('locusInputFile')
        if not supplied and discovered:
            candidate = directory / discovered
        if not shared and candidate.is_file():
            loci_paths[source] = candidate
    manifest['locusInputs'] = {source: {'path': str(path), 'sha256': digest(path)} for source, path in loci_paths.items()}
    if loci_paths:
        print('[report] transcript indexes', flush=True)
    gene_aliases = {str(g.get(key, '')) for g in genes for key in ('id', 'symbol')}
    locus_indexes = build_indexes(loci_paths, gene_aliases)
    if shared_gene_loci and profile == 'portable':
        from .gene_locus_store import materialize
        locus_indexes.update(materialize(os.environ.get('SVLINK_GENE_LOCUS_ROOT'), shared_gene_loci, genes, connection))
    write_locus_assets({'genes': genes, 'manifest': manifest}, output, locus_indexes,
                       portable_assets=profile == 'portable')
    manifest['reportRuntimeSeconds'] = round(time.monotonic() - started, 3)
    for name, value in [('overview', overview), ('resources', resources), ('manifest', manifest), ('figures', figures), ('genes', genes), ('resource-runs', runs)]:
        (output / 'data' / (name + '.json')).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        if prepared is None:
            connection.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)', (name, dump(value)))
    if prepared is None:
        connection.commit()
    if shared and profile=='server' and prepared is not None:
        manifest['indexSchema'] = metadata('indexSchema')
        manifest['intermediateFiles'] = [dict(path=str(path.relative_to(directory)), bytes=path.stat().st_size, sha256=digest(path)) for path in sorted((directory/'raw').rglob('*')) if path.is_file()]
        manifest['intermediateLifetime'] = 'removed_after_validated_index_and_report_publication'
        manifest['publishedIndexCounts'] = validate_published_index(connection, directory, manifest, overview, resources, lock)
        (output/'data/manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    if shared and profile=='server' and prepared is None:
        from .compact_storage import compact_index, INDEX_SCHEMA
        compact_index(connection)
        manifest['indexSchema']=INDEX_SCHEMA
        manifest['intermediateFiles']=[dict(path=str(path.relative_to(directory)),bytes=path.stat().st_size,sha256=digest(path)) for path in sorted((directory/'raw').rglob('*')) if path.is_file()]
        manifest['intermediateLifetime']='removed_after_validated_index_and_report_publication'
        connection.execute("UPDATE metadata SET json=? WHERE key='manifest'",(dump(manifest),))
        connection.commit();connection.execute('VACUUM')
        manifest['publishedIndexCounts'] = validate_published_index(connection, directory, manifest, overview, resources, lock)
        connection.execute("UPDATE metadata SET json=? WHERE key='manifest'",(dump(manifest),))
        connection.commit()
        (output/'data/manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    if prepared is None:
        connection.execute('PRAGMA optimize')
    connection.close()
    if prepared is None:
        os.replace(temporary, directory / 'results.sqlite')
    from .refresh_report_assets import refresh
    refresh(output)
    if prepared is None and shared and profile=='server' and (directory/'raw').is_dir():shutil.rmtree(directory/'raw')
    print('[report] complete ' + dump({'records': overview['variantCount'], 'hits': overview['annotationHitCount'], 'resources': len(active), 'status': manifest['status'], 'seconds': manifest['reportRuntimeSeconds']}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--vcf', required=True, type=Path)
    parser.add_argument('--annotation-dir', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--assembly', required=True)
    parser.add_argument('--resource-root', required=True, type=Path)
    parser.add_argument('--catalog', required=True, type=Path)
    parser.add_argument('--prepared-index', type=Path, help='Render a Java-built staging index read-only; Java publishes the result')
    parser.add_argument('--reference-context-only', action='store_true', help='Build the input SV index for a READY dbNSFP-only task; no ordinary resource fallback')
    parser.add_argument('--profile', choices=('portable', 'server'), default='portable',
                        help='server keeps indexed results and locus JSON; portable also materializes offline previews and text copies')
    parser.add_argument('--gencode-gtf', type=Path)
    parser.add_argument('--refseq-gtf', type=Path)
    build(parser.parse_args())


if __name__ == '__main__':
    main()
