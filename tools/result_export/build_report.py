#!/usr/bin/env python3
"""Build a dependency-free, offline SVLINK result report from VCF + unified.annot."""

import argparse
import collections
import datetime as dt
import gzip
import hashlib
import html
import json
import math
import os
import re
from pathlib import Path

from svlink_report_export.gene_evidence import load_index, merge_target, target_fields
from svlink_report_export.locus import build_indexes, locus_payload
from svlink_report_export.report_quality import enrich_payload


def fmt_html(value):
    try:
        return f'{int(value):,}'
    except (TypeError, ValueError):
        return html.escape(str(value or 0))


def parse_info(text):
    result = {}
    for token in (text or '').split(';'):
        if '=' in token:
            key, value = token.split('=', 1)
            result[key] = value
        elif token:
            result[token] = True
    return result


def as_int(value, fallback):
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return fallback


def sv_type(info, alt):
    value = str(info.get('SVTYPE', '')).strip()
    if value:
        return value.upper()
    if alt and alt.startswith('<') and alt.endswith('>'):
        return alt[1:-1].upper()
    return 'UNKNOWN'


def length_bin(length):
    if length < 50:
        return '<50 bp'
    if length < 1000:
        return '50-999 bp'
    if length < 10000:
        return '1-9.9 kb'
    if length < 100000:
        return '10-99.9 kb'
    if length < 1000000:
        return '100-999.9 kb'
    return '>=1 Mb'


def af_bin(value):
    try:
        af = float(str(value).split(',', 1)[0])
    except (TypeError, ValueError):
        return 'Missing'
    if af < 0.01:
        return '<1%'
    if af < 0.05:
        return '1-5%'
    if af < 0.5:
        return '5-50%'
    return '>=50%'


def parse_vcf(path):
    variants = []
    samples = []
    opener = gzip.open if path.name.endswith(('.gz', '.bgz')) else open
    with opener(path, 'rt', encoding='utf-8', errors='replace') as stream:
        for line_number, line in enumerate(stream, 1):
            if line.startswith('##'):
                continue
            if line.startswith('#CHROM'):
                samples = line.rstrip('\n').split('\t')[9:]
                continue
            if not line.strip():
                continue
            fields = line.rstrip('\n').split('\t')
            if len(fields) < 8:
                continue
            info = parse_info(fields[7])
            start = as_int(fields[1], 0)
            end = as_int(info.get('END'), start)
            if end < start:
                end = start
            length = abs(as_int(str(info.get('SVLEN', '')).split(',')[0], 0)) or max(1, end - start + 1)
            identifier = fields[2] if fields[2] and fields[2] != '.' else f"{fields[0]}:{start}-{end}:{line_number}"
            carriers = 0
            format_keys = fields[8].split(':') if len(fields) > 8 else []
            gt_index = format_keys.index('GT') if 'GT' in format_keys else None
            for sample in fields[9:]:
                values = sample.split(':')
                genotype = values[gt_index] if gt_index is not None and gt_index < len(values) else '.'
                if any(allele.isdigit() and int(allele) > 0 for allele in re.split(r'[/|]', genotype)):
                    carriers += 1
            variants.append({
                'id': identifier,
                'row': line_number,
                'chrom': fields[0],
                'start': start,
                'end': end,
                'type': sv_type(info, fields[4]),
                'length': length,
                'filter': fields[6] or 'MISSING',
                'quality': None if fields[5] in ('', '.') else fields[5],
                'af': info.get('AF'),
                'afBin': af_bin(info.get('AF')),
                'carrierCount': carriers,
                'info': info,
                'annotations': [],
            })
    return variants, samples


def parse_annotation(path):
    resources = []
    rows = []
    if not path or not path.exists():
        return resources, rows
    with path.open('r', encoding='utf-8', errors='replace') as stream:
        columns = []
        for line in stream:
            if line.startswith('##<fileID='):
                match = re.search(r'fileID=(\d+), value=(.*)>', line.rstrip('\n'))
                if match:
                    resources.append({'id': match.group(1), 'name': Path(match.group(2)).name, 'path': match.group(2)})
            elif line.startswith('#FileIndex'):
                columns = line.rstrip('\n').split('\t')
            elif line and not line.startswith('#'):
                fields = line.rstrip('\n').split('\t')
                if fields:
                    rows.append({'fields': fields, 'columns': columns})
    return resources, rows


def key_for_variant(item):
    return (str(item['chrom']), int(item['start']), int(item['end']), str(item['type']).upper())


def normalized_annotation_rows(variants, annotation_rows):
    by_key = collections.defaultdict(list)
    by_position = collections.defaultdict(list)
    for variant in variants:
        by_key[key_for_variant(variant)].append(variant)
        by_position[(str(variant['chrom']), int(variant['start']))].append(variant)
    for row in annotation_rows:
        fields = row['fields']
        if len(fields) < 6:
            continue
        chrom = fields[1]
        start = as_int(fields[2], 0)
        end = as_int(fields[3], start)
        type_name = str(fields[4]).upper()
        columns = row['columns'] or []
        ordinal = as_int(fields[0], 0)
        if 'source_record_id' in columns and 0 < ordinal <= len(variants):
            candidate = variants[ordinal - 1]
            target = [candidate] if key_for_variant(candidate) == (chrom, start, end, type_name) else []
        else:
            target = by_key.get((chrom, start, end, type_name)) or by_position.get((chrom, start), [])
        if not target:
            continue
        annotations = []
        columns = row['columns'] or []
        for index in range(6, len(fields)):
            value = fields[index].strip()
            if not value or value == '.':
                continue
            name = columns[index] if index < len(columns) else f'annotation_{index - 5}'
            annotations.append({'field': name, 'value': value})
        if not annotations:
            continue
        field_map = {item['field'].lower(): item['value'] for item in annotations}
        resource_name = field_map.get('resource') or field_map.get('source') or 'annotation'
        record_id = (field_map.get('source_record_id') or field_map.get('record_id') or
                     field_map.get('id') or field_map.get('name') or
                     f'{chrom}:{start}-{end}:{type_name}')
        record_id_type = ('source_record_id' if field_map.get('source_record_id') else
                          'record_id' if field_map.get('record_id') else
                          'id' if field_map.get('id') else
                          'name' if field_map.get('name') else 'coordinate_fallback')
        payload = {
            'chrom': chrom, 'start': start, 'end': end, 'type': fields[4],
            'resource': resource_name, 'resourceLabel': resource_name,
            'recordId': record_id, 'recordIdType': record_id_type,
            'rawAttributes': field_map.get('attributes', ''),
            'overlap': {'bp': max(0, min(end, end) - max(start, start) + 1), 'reciprocal': None},
            'fields': annotations,
        }
        for variant in target:
            hit = dict(payload)
            overlap_start = max(int(variant['start']), start)
            overlap_end = min(int(variant['end']), end)
            overlap_bp = max(0, overlap_end - overlap_start + 1)
            hit['overlap'] = {
                'bp': overlap_bp,
                'reciprocal': round(overlap_bp / max(1, int(variant['length'])), 6),
            }
            variant['annotations'].append(hit)


def split_values(value):
    if value is None:
        return []
    return [part.strip() for part in re.split(r'[,|;]+', str(value)) if part.strip() and part.strip() != '.']


def build_payload(task_id, vcf_path, annotation_path, selected_columns=None):
    variants, samples = parse_vcf(vcf_path)
    resources, annotation_rows = parse_annotation(annotation_path)
    normalized_annotation_rows(variants, annotation_rows)

    type_counts = collections.Counter(item['type'] for item in variants)
    chrom_counts = collections.Counter(item['chrom'] for item in variants)
    length_counts = collections.Counter(length_bin(item['length']) for item in variants)
    af_counts = collections.Counter(item['afBin'] for item in variants)
    carrier_counts = collections.Counter(str(item['carrierCount']) for item in variants)
    filter_counts = collections.Counter(item['filter'] for item in variants)
    quality_counts = collections.Counter('Present' if item['quality'] is not None else 'Missing' for item in variants)

    genes = {}
    known_svs = {}
    resource_counts = collections.Counter()
    resource_type_counts = collections.defaultdict(collections.Counter)
    for variant in variants:
        for annotation in variant['annotations']:
            resource_names = [field['value'] for field in annotation['fields'] if field['field'].lower() in ('resource', 'source')]
            for resource_name in resource_names:
                resource_type_counts[resource_name][variant['type']] += 1
            for field in annotation['fields']:
                field_name = field['field']
                value = field['value']
                resource_counts[field_name] += 1
                lower = field_name.lower()
                if lower in ('gene', 'gene_id', 'gene_name', 'gene_symbol', 'symbol'):
                    for gene in split_values(value):
                        normalized_id = re.sub(r'\.\d+$', '', gene) if re.match(r'^ENSG\d+(?:\.\d+)?$', gene) else gene
                        record = genes.setdefault(normalized_id, {'id': normalized_id, 'symbol': gene, 'variantCount': 0, 'variants': [], 'evidence': [], 'features': []})
                        if gene.startswith('ENSG') and not record.get('symbol', '').startswith('ENSG'):
                            record['symbol'] = gene
                        if variant['id'] not in record['variants']:
                            record['variants'].append(variant['id'])
                            record['variantCount'] += 1
                        evidence = {'variantId': variant['id'], 'resource': field_name, 'value': value}
                        if evidence not in record['evidence']:
                            record['evidence'].append(evidence)
                        feature_fields = [item for item in annotation['fields'] if item['field'].lower() in ('feature', 'transcript_id', 'gene_type')]
                        for feature in feature_fields:
                            feature_item = {'variantId': variant['id'], 'resource': annotation.get('resource', 'annotation'), 'chrom': annotation['chrom'], 'start': annotation['start'], 'end': annotation['end'], 'label': feature['value']}
                            if feature_item not in record['features']:
                                record['features'].append(feature_item)
                if any(token in lower for token in ('clinvar', 'known', 'sv_id', 'variant_id', 'accession')):
                    for known_id in split_values(value):
                        if len(known_id) < 2:
                            continue
                        record = known_svs.setdefault(known_id, {
                            'id': known_id, 'chrom': variant['chrom'], 'start': variant['start'], 'end': variant['end'],
                            'type': variant['type'], 'variantIds': [], 'attributes': {},
                            'clinicalSignificance': 'Unknown', 'reviewStatus': 'Not available',
                            'externalLinks': [f'https://www.ncbi.nlm.nih.gov/clinvar/?term={known_id}'],
                        })
                        if variant['id'] not in record['variantIds']:
                            record['variantIds'].append(variant['id'])
                        record['attributes'][field_name] = value
                        if 'significance' in lower or 'pathogenic' in lower:
                            record['clinicalSignificance'] = value
                        if 'review' in lower:
                            record['reviewStatus'] = value

    symbol_candidates = collections.defaultdict(set)
    for variant in variants:
        for annotation in variant['annotations']:
            values = {field['field'].lower(): field['value'] for field in annotation['fields']}
            if values.get('gene_id') and values.get('gene_name'):
                symbol_candidates[values['gene_name']].add(re.sub(r'\.\d+$', '', values['gene_id']))
    symbol_ids = {symbol: next(iter(ids)) for symbol, ids in symbol_candidates.items() if len(ids) == 1}
    merged_genes = {}
    for gene in genes.values():
        canonical = symbol_ids.get(gene['id'], gene['id'])
        merged = merged_genes.setdefault(canonical, dict(gene, id=canonical, variants=[], evidence=[], features=[]))
        if gene['id'] in symbol_ids:
            merged['symbol'] = gene['id']
        for field in ('variants', 'evidence', 'features'):
            for item in gene[field]:
                if item not in merged[field]:
                    merged[field].append(item)
        merged['variantCount'] = len(merged['variants'])
    genes = merged_genes
    for variant in variants:
        variant.pop('info', None)

    total_length = sum(item['length'] for item in variants)
    pass_count = sum(1 for item in variants if str(item['filter']).upper() == 'PASS')
    unassessed_count = sum(1 for item in variants if str(item.get('filter') or 'MISSING').strip().upper() in ('', '.', 'MISSING'))
    overview = {
        'taskId': task_id,
        'datasetType': 'ANNOTATED_SV',
        'genomeBuild': 'Not confirmed',
        'variantCount': len(variants),
        'sampleCount': len(samples),
        'samples': samples,
        'totalLength': total_length,
        'meanLength': round(total_length / len(variants), 2) if variants else 0,
        'passCount': pass_count,
        'filteredCount': len(variants) - pass_count - unassessed_count,
        'unassessedFilterCount': unassessed_count,
        'geneCount': len(genes),
        'knownSvCount': len({(annotation['resource'], annotation['recordId']) for variant in variants for annotation in variant['annotations'] if any(token in annotation['resource'].lower() for token in ('gnomad', '1000g', 'hgsvc', 'dbvar', 'clinvar'))}),
        'annotationHitCount': sum(len(item['annotations']) for item in variants),
        'deNovoCandidateCount': 0,
        'svTypeCounts': dict(type_counts),
        'chromosomeCounts': dict(chrom_counts),
        'lengthBins': dict(length_counts),
        'alleleFrequencyBins': dict(af_counts),
        'carrierBins': dict(carrier_counts),
        'filterCounts': dict(filter_counts),
        'qualityCounts': dict(quality_counts),
        'resourceCounts': dict(resource_counts),
        'annotationResources': sorted({str(name) for name in resource_type_counts}),
        'resourceTypeCounts': {name: dict(counts) for name, counts in resource_type_counts.items()},
        'notes': ['FILTER values are preserved from the caller and are not relabeled as a platform quality verdict.', 'de novo candidates require family genotype metadata and are not inferred from a single-sample VCF.'],
    }
    return {
        'overview': overview,
        'variants': variants,
        'genes': list(genes.values()),
        'knownSvs': list(known_svs.values()),
        'resources': resources,
        'manifest': {
            'taskId': task_id,
            'generatedAt': dt.datetime.now(dt.timezone.utc).isoformat(),
            'sourceVcf': str(vcf_path),
            'sourceAnnotation': str(annotation_path) if annotation_path else None,
            'parser': 'SVLINK Web standard-library report exporter',
            'status': 'complete',
            'selectedColumns': selected_columns or [],
        },
    }


def write_locus_assets(payload, output, locus_indexes, portable_assets=True):
    """Write source-specific alias indexes and explain missing models without inventing them."""
    data_dir, assets_dir = output / 'data', output / 'assets'
    locus_index, data_index, availability = {}, {}, {}
    available_counts = collections.Counter()
    unavailable_counts = collections.defaultdict(collections.Counter)
    shared_sources = {ref['source']: ref for ref in payload.get('manifest', {}).get('sharedGeneLoci', {}).values()}
    sources = tuple(dict.fromkeys(('GENCODE', 'RefSeq', *locus_indexes, *shared_sources)))
    for source in sources:
        genes = locus_indexes.get(source, {})
        source_key = re.sub(r'[^a-z0-9_.-]+', '_', source.lower())
        source_dir = data_dir / 'loci' / source_key
        source_asset_dir = assets_dir / 'loci' / source_key
        source_dir.mkdir(parents=True, exist_ok=True)
        source_asset_dir.mkdir(parents=True, exist_ok=True)
        for gene in payload.get('genes', []):
            aliases = [value for value in (gene.get('id'), gene.get('symbol')) if value]
            if source in shared_sources and not portable_assets:
                for alias in aliases:
                    normalized_alias = re.sub(r'\.[0-9]+$', '', str(alias))
                    availability[f'{source}|{normalized_alias}'] = {
                        'status': 'ON_DEMAND', 'source': source, 'geneId': gene.get('id')}
                continue
            item = locus_payload(locus_indexes, gene.get('id') or gene.get('symbol'), source)
            if not item and gene.get('symbol'):
                item = locus_payload(locus_indexes, gene['symbol'], source)
            if not item or not any(tx.get('segments') for tx in item.get('transcripts', [])):
                status = 'SOURCE_NOT_CONFIGURED' if not genes else 'GENE_NOT_MAPPED_IN_LOCAL_INDEX' if not item else 'NO_TRANSCRIPT_FEATURES'
                unavailable_counts[source][status] += 1
                for alias in aliases:
                    normalized_alias = re.sub(r'\.\d+$', '', str(alias))
                    availability[f'{source}|{normalized_alias}'] = {'status': status, 'source': source, 'geneId': gene.get('id'), 'indexedGeneCount': len(genes)}
                continue
            available_counts[source] += 1
            safe_id = re.sub(r'[^A-Za-z0-9_.-]+', '_', str(item['geneId']))
            text = json.dumps(item, ensure_ascii=False, separators=(',', ':'))
            json_path = source_dir / f'{safe_id}.json'
            json_path.write_text(text, encoding='utf-8')
            asset_path = f'assets/loci/{source_key}/{safe_id}.js'
            if portable_assets:
                (source_asset_dir / f'{safe_id}.js').write_text(
                    'window.__SVLINK_LOCI__=window.__SVLINK_LOCI__||{};window.__SVLINK_LOCI__[' + json.dumps(asset_path) + ']=' + text + ';window.__SVLINK_LOCUS__=' + text + ';',
                    encoding='utf-8')
            for alias in {*aliases, item['geneId'], item.get('symbol')}:
                if not alias:
                    continue
                versionless_alias = re.sub(r'\.\d+$', '', alias)
                key = f'{source}|{versionless_alias}'
                locus_index[key] = asset_path
                data_index[key] = f'loci/{source_key}/{safe_id}.json'
                availability[key] = {'status': 'AVAILABLE', 'source': source, 'geneId': item['geneId'], 'transcriptCount': len(item['transcripts'])}
            # Online endpoints receive the input gene ID, which can differ from the source's ID.
            for alias in aliases:
                alias_path = source_dir / (re.sub(r'[^A-Za-z0-9_.-]+', '_', re.sub(r'\.\d+$', '', alias)) + '.json')
                if alias_path != json_path:
                    alias_path.write_text(text, encoding='utf-8')
    (assets_dir / 'loci-index.js').write_text('window.__SVLINK_LOCUS_INDEX__=' + json.dumps(locus_index, ensure_ascii=False) + ';window.__SVLINK_LOCUS_STATUS__=' + json.dumps(availability, ensure_ascii=False) + ';', encoding='utf-8')
    (data_dir / 'loci-index.json').write_text(json.dumps({'paths': data_index, 'availability': availability}, ensure_ascii=False, indent=2), encoding='utf-8')
    manifest = payload.setdefault('manifest', {})
    manifest['locusSources'] = {source: len(genes) for source, genes in locus_indexes.items()}
    manifest['locusCoverage'] = {source: {'taskGeneCount': len(payload.get('genes', [])), 'availableTaskGenes': available_counts[source], 'unavailableTaskGenes': len(payload.get('genes', [])) - available_counts[source], 'unavailableReasons': dict(unavailable_counts[source])} for source in sources}
    if not portable_assets:
        for source, ref in shared_sources.items():
            manifest['locusSources'][source] = ref['models']
            manifest['locusCoverage'][source] = {'status': 'ON_DEMAND', 'indexedResourceGenes': ref['models'],
                                                'taskGeneCount': len(payload.get('genes', []))}
    return availability

def write_report(payload, output, locus_indexes=None):
    enrich_payload(payload)
    index = load_index()
    if index:
        genes = {gene['id']: gene for gene in payload.get('genes', [])}
        for variant in payload.get('variants', []):
            for hit in variant.get('annotations', []):
                if hit.get('resource', '').lower() not in ('gene', 'gencode', 'refseq'):
                    continue
                attrs = {field['field'].lower(): field['value'] for field in hit.get('fields', [])}
                attrs.update(hit.get('parsedAttributes') or {})
                gene_id = attrs.get('gene_id') or attrs.get('gene')
                if gene_id:
                    gene = genes.get(re.sub(r'\.\d+$', '', str(gene_id)))
                    if gene:
                        merge_target(gene, target_fields(hit, attrs, index))
    data_dir = output / 'data'
    assets_dir = output / 'assets'
    data_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)
    locus_indexes = locus_indexes or {}
    loci_data_dir = data_dir / 'loci'
    loci_assets_dir = assets_dir / 'loci'
    loci_data_dir.mkdir(parents=True, exist_ok=True)
    loci_assets_dir.mkdir(parents=True, exist_ok=True)
    detail_data_dir = data_dir / 'annotation-details'
    detail_data_dir.mkdir(parents=True, exist_ok=True)
    annotation_hits = []
    detail_assets_written = set()
    known_records = {}
    for variant in payload.get('variants', []):
        for hit in variant.get('annotations', []):
            detail = dict(hit)
            detail['variantId'] = variant.get('id')
            annotation_hits.append(detail)
            resource_key = re.sub(r'[^A-Za-z0-9_.-]+', '_', str(hit.get('resource') or 'annotation'))
            # Different gene feature rows may share a display ID. Preserve each original record.
            reference_fields = [(field['field'], field['value']) for field in hit.get('fields', []) if field['field'].lower() not in ('resource', 'attributes', 'raw')]
            record_fingerprint = hashlib.sha256(json.dumps([hit.get('recordId'), hit.get('rawAttributes'), reference_fields], ensure_ascii=False).encode()).hexdigest()[:24]
            record_key = record_fingerprint
            resource_dir = detail_data_dir / resource_key
            resource_dir.mkdir(parents=True, exist_ok=True)
            reference_detail = {key: value for key, value in detail.items() if key not in ('variantId', 'inputCoordinates', 'overlap', 'typeMatch')}
            (resource_dir / f'{record_key}.json').write_text(json.dumps(reference_detail, ensure_ascii=False, indent=2), encoding='utf-8')
            asset_key = resource_key + '/' + record_fingerprint
            hit['detailAsset'] = 'assets/annotation-details/' + asset_key + '.js'
            if asset_key not in detail_assets_written:
                asset = assets_dir / 'annotation-details' / (asset_key + '.js')
                asset.parent.mkdir(parents=True, exist_ok=True)
                asset.write_text('window.__SVLINK_ANNOTATION_DETAILS__=window.__SVLINK_ANNOTATION_DETAILS__||{};window.__SVLINK_ANNOTATION_DETAILS__[' + json.dumps(asset_key) + ']=' + json.dumps(reference_detail, ensure_ascii=False, separators=(',', ':')) + ';', encoding='utf-8')
                detail_assets_written.add(asset_key)
            hit['detailKey'] = asset_key
            if str(hit.get('resource', '')).lower() in ('gnomad', '1000g', 'hgsvc', 'dbvar', 'clinvar'):
                known_key = (hit['resource'], hit['recordId'])
                known = known_records.setdefault(known_key, {'id': hit['resource'] + ':' + hit['recordId'], 'recordId': hit['recordId'], 'resource': hit['resource'], 'referenceCoordinates': hit.get('referenceCoordinates'), 'type': hit.get('referenceType'), 'frequency': hit.get('frequency'), 'detailKey': asset_key, 'variantIds': []})
                if variant['id'] not in known['variantIds']:
                    known['variantIds'].append(variant['id'])
    if known_records:
        payload['knownSvs'] = list(known_records.values())
    (data_dir / 'annotation-hits.json').write_text(json.dumps(annotation_hits, ensure_ascii=False, indent=2), encoding='utf-8')
    write_locus_assets(payload, output, locus_indexes)
    payload['manifest']['resourceSnapshots'] = payload.get('resources', [])
    payload['manifest']['countDefinitions'] = payload['overview'].get('countDefinitions', {})
    try:
        from .plot_report import build_figures
        payload['figures'] = build_figures(payload, assets_dir)
        payload['manifest']['plotting'] = {'engine': 'matplotlib + seaborn + scienceplots', 'status': 'complete'}
    except Exception as error:
        payload['figures'] = {}
        payload['manifest']['plotting'] = {'engine': 'matplotlib + seaborn + scienceplots', 'status': 'unavailable', 'error': str(error)}
    names = {'overview': 'overview.json', 'variants': 'variants.json', 'genes': 'genes.json', 'knownSvs': 'known-svs.json', 'resources': 'resources.json', 'manifest': 'manifest.json', 'figures': 'figures.json'}
    for key, filename in names.items():
        (data_dir / filename).write_text(json.dumps(payload[key], ensure_ascii=False, indent=2), encoding='utf-8')
    if not payload.get('gwas'):
        template_dir = Path(__file__).parent
        for name in ('report.css', 'report.js', 'attribute-export.js', 'genome-locus.js', 'reference-locus.js'):
            (assets_dir / name).write_text((template_dir / name).read_text(encoding='utf-8'), encoding='utf-8')
        browser_variants = []
        lightweight_fields = ('resource', 'recordId', 'detailKey')
        gene_lookup = {str(value).split('.')[0]: gene for gene in payload.get('genes', []) for value in (gene.get('id'), gene.get('symbol')) if value}
        for variant in payload['variants']:
            browser = {key: value for key, value in variant.items() if key not in ('annotations', 'info', 'raw')}
            browser['annotations'] = []
            gene_refs = {}
            seen_details = set()
            for hit in variant.get('annotations', []):
                for field in hit.get('fields', []):
                    if field['field'].lower() in ('gene', 'gene_id', 'gene_name', 'gene_symbol', 'symbol'):
                        candidate = str(field['value']).split('.')[0]
                        gene = gene_lookup.get(candidate)
                        if gene:
                            gene_refs[gene['id']] = {'id': gene['id'], 'symbol': gene['symbol']}
                if hit.get('detailKey') in seen_details:
                    continue
                seen_details.add(hit.get('detailKey'))
                light = {key: hit.get(key) for key in lightweight_fields}
                light['feature'] = next((field['value'] for field in hit.get('fields', []) if field['field'].lower() == 'feature'), None)
                browser['annotations'].append(light)
            browser['geneRefs'] = list(gene_refs.values())
            browser_variants.append(browser)
        (assets_dir / 'variants-data.js').write_text('window.__SVLINK_VARIANTS__=' + json.dumps(browser_variants, ensure_ascii=False, separators=(',', ':')) + ';', encoding='utf-8')
        browser_genes = [{key: value for key, value in gene.items() if key not in ('features', 'annotations')} for gene in payload.get('genes', [])]
        (assets_dir / 'entities-data.js').write_text('window.__SVLINK_ENTITIES__=' + json.dumps({'genes': browser_genes}, ensure_ascii=False, separators=(',', ':')) + ';', encoding='utf-8')
        summary_payload = {key: value for key, value in payload.items() if key not in ('variants', 'genes', 'knownSvs')}
        embedded = json.dumps(summary_payload, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
        standalone_html = (template_dir / 'report_template.html').read_text(encoding='utf-8').replace('__SVLINK_EMBEDDED_DATA__', embedded)
        (output / 'index.html').write_text(standalone_html, encoding='utf-8')
        return
    (assets_dir / 'report.css').write_text(CSS + LOCUS_CSS, encoding='utf-8')
    (assets_dir / 'report.js').write_text(JS2 + OFFLINE_RESOURCE_PATCH, encoding='utf-8')
    browser_variants = []
    for variant in payload.get('variants', []):
        browser = dict(variant)
        browser['annotations'] = [dict(hit, rawAttributes='', fields=[field for field in hit.get('fields', []) if field['field'].lower() not in ('attributes', 'raw')]) for hit in variant.get('annotations', [])]
        browser_variants.append(browser)
    (assets_dir / 'variants-data.js').write_text('window.__SVLINK_VARIANTS__=' + json.dumps(browser_variants, ensure_ascii=False, separators=(',', ':')) + ';', encoding='utf-8')
    (assets_dir / 'entities-data.js').write_text('window.__SVLINK_ENTITIES__=' + json.dumps({'genes': payload.get('genes', []), 'knownSvs': payload.get('knownSvs', [])}, ensure_ascii=False, separators=(',', ':')) + ';', encoding='utf-8')
    summary_payload = {key: value for key, value in payload.items() if key not in ('variants', 'genes', 'knownSvs')}
    embedded = json.dumps(summary_payload, ensure_ascii=False, separators=(',', ':')).replace('</script>', '<\\/script>')
    standalone_html = HTML.replace('__SVLINK_EMBEDDED_DATA__', embedded)
    standalone_html = standalone_html.replace('<script src="assets/report.js"></script>', '<script src="assets/loci-index.js"></script><script src="assets/report.js"></script>')
    standalone_html = standalone_html.replace('<div class="toolbar"><input id="query" placeholder="Search ID, chromosome, gene, or annotation"><select id="type"></select><select id="resource"></select></div>', '<div class="toolbar"><button class="close" id="toggleUnannotated">Show annotated SVs only</button><button class="close" id="resetFilters">Reset filters</button><select id="type"></select><select id="resource"></select><details class="column-visibility"><summary>Column visibility</summary><div id="columnOptions"></div></details><button class="close" id="exportTsv">Export TSV</button></div>')
    standalone_html = standalone_html.replace('<button class="close" id="prev">Previous</button><span class="muted" id="pageLabel">Page 1</span><button class="close" id="next">Next</button>', '<button class="close" id="prev">Previous</button><span class="muted" id="pageLabel">Page 1 of 1</span><label class="muted" for="pageSize">Rows per page</label><select id="pageSize"><option>10</option><option selected>25</option><option>50</option><option>100</option></select><label class="muted" for="pageJump">Go to page</label><input id="pageJump" type="number" min="1" value="1" style="width:70px" aria-label="Page number"><button class="close" id="jumpPage">Go</button><button class="close" id="next">Next</button>')
    standalone_html = standalone_html.replace('<p class="section-note" id="variantCountLabel">Loading...</p><div class="toolbar">', '<div class="table-topbar"><label class="entries-control" for="pageSizeTop">Show <select id="pageSizeTop"><option>10</option><option selected>25</option><option>50</option><option>100</option></select> entries</label><p class="section-note" id="variantCountLabel">Loading...</p></div><div class="toolbar">')
    standalone_html = standalone_html.replace('<div class="toolbar" style="justify-content:flex-end;margin-top:14px"><button class="close" id="prev">Previous</button><span class="muted" id="pageLabel">Page 1 of 1</span><label class="muted" for="pageSize">Rows per page</label><select id="pageSize"><option>10</option><option selected>25</option><option>50</option><option>100</option></select><label class="muted" for="pageJump">Go to page</label><input id="pageJump" type="number" min="1" value="1" style="width:70px" aria-label="Page number"><button class="close" id="jumpPage">Go</button><button class="close" id="next">Next</button></div>', '<div class="pagination-bar"><span class="muted" id="pageLabel">Page 1 of 1</span><div class="pagination-actions"><button class="close" id="prev">Previous</button><label class="muted" for="pageJump">Go to page</label><input id="pageJump" type="number" min="1" value="1" style="width:70px" aria-label="Page number"><button class="close" id="jumpPage">Go</button><button class="close" id="next">Next</button></div></div>')
    standalone_html = standalone_html.replace('<div class="card"><h2 class="section-title">Annotation coverage</h2><p class="section-note">Each field can be selected in the online result explorer.</p><div id="resourceChart"></div></div>', '')
    standalone_html = standalone_html.replace('<thead><tr><th>Variant</th><th>Contig</th><th>Coordinates</th><th>Type</th><th>Length</th><th>AF</th><th>Carriers</th><th>Annotation fields</th></tr></thead>', '<thead><tr><th>Variant</th><th>Contig</th><th>Start</th><th>End</th><th>Type</th><th>Length</th><th>AF</th><th>Carriers</th><th>Annotation evidence</th></tr><tr class="filter-row"><th><input data-filter="id" placeholder="Search ID"></th><th><input data-filter="chrom" placeholder="Search contig"></th><th><input data-filter="start" placeholder="Search start"></th><th><input data-filter="end" placeholder="Search end"></th><th><input data-filter="type" placeholder="Search type"></th><th><input data-filter="length" placeholder="Search length"></th><th><input data-filter="af" placeholder="Search AF"></th><th><input data-filter="carriers" placeholder="Search count"></th><th><input data-filter="annotation" placeholder="Search evidence"></th></tr></thead>')
    standalone_html = standalone_html.replace('<link rel="stylesheet" href="assets/report.css">', '<link rel="stylesheet" href="assets/report.css"><style>.figure-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.figure-grid img{width:100%;height:auto;display:block}.filter-row input{width:100%;min-width:72px;padding:6px 7px;border:1px solid #dfe7ef;border-radius:4px;background:#fff}.inline-link,.external-link{border:0;background:transparent;color:#1677ff;cursor:pointer;text-decoration:none;font-weight:600;margin:2px 4px 2px 0}.detail-row{display:flex;gap:14px;justify-content:space-between;border-bottom:1px solid #e5edf5;padding:8px 0}.detail-row b{color:#64748b}.metric-small{font-size:16px;line-height:1.2}@media(max-width:850px){.figure-grid{grid-template-columns:1fr}.charts{column-count:1}}</style>')
    standalone_html = standalone_html.replace('<main class="wrap" id="app"><section class="grid">', '<main class="wrap" id="app"><nav class="report-tabs"><button class="report-tab active" id="summaryTab">Summary</button><button class="report-tab" id="variantsTab">Variant explorer</button></nav><section id="summaryPanel"><section class="grid">')
    standalone_html = standalone_html.replace('</section><section class="card"><h2 class="section-title">Variant explorer</h2>', '</section><section class="card resource-matrix-card"><h2 class="section-title">Annotation resource overlap matrix</h2><p class="section-note">Which annotation resources support each SV type?</p><div id="resourceMatrix"></div></section></section><section id="variantPanel" class="card report-panel"><h2 class="section-title">Variant explorer</h2>')
    standalone_html = standalone_html.replace('<style>.figure-grid{', '<style>.report-tabs{display:flex;gap:8px;margin:0 0 18px}.report-tab{border:1px solid var(--line);background:#fff;color:var(--muted);border-radius:7px;padding:9px 15px;cursor:pointer;font-weight:650}.report-tab.active{background:var(--navy);color:#fff;border-color:var(--navy)}.report-panel{min-height:0}.table-topbar{display:flex;justify-content:space-between;align-items:center;gap:16px;margin:2px 0 12px}.entries-control{display:flex;align-items:center;gap:6px;color:var(--muted);white-space:nowrap}.entries-control select{border:1px solid var(--line);border-radius:5px;padding:6px 8px;background:#fff;color:var(--ink)}.table-topbar .section-note{margin:0}.column-visibility{position:relative}.column-visibility summary{border:1px solid var(--line);border-radius:5px;padding:8px 10px;background:#fff;color:var(--ink);cursor:pointer}.column-visibility[open]{z-index:4}.column-visibility>div{position:absolute;right:0;top:38px;min-width:190px;background:#fff;border:1px solid var(--line);border-radius:6px;padding:10px;box-shadow:0 8px 24px rgba(16,42,67,.14);display:grid;gap:7px}.column-option{display:block;color:var(--ink);white-space:nowrap}.pagination-bar{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-top:12px}.pagination-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.resource-matrix-card{column-span:all}.resource-matrix-row{display:grid;grid-template-columns:150px repeat(5,minmax(48px,1fr));gap:6px;align-items:center;margin:5px 0}.resource-matrix-row>b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted)}.resource-matrix-row>span{background:#A8D8EA;border-radius:4px;padding:6px 4px;text-align:center;font-size:12px;color:#17324d}.charts{display:block;column-count:2;column-gap:12px}.charts>.card,.grid>.card{display:inline-block;width:100%;break-inside:avoid;vertical-align:top;align-self:start;margin:0 0 12px}.donut-layout{display:flex;align-items:center;gap:24px;min-height:220px}.donut{width:170px;height:170px;border-radius:50%;display:grid;place-items:center}.donut-hole{width:92px;height:92px;border-radius:50%;background:#fff;display:grid;place-items:center;color:var(--navy);font-weight:700}.legend-list{display:grid;gap:7px;min-width:170px}.legend-list>div{display:grid;grid-template-columns:12px 1fr auto;gap:8px;align-items:center}.legend-list i{width:10px;height:10px;border-radius:50%}.column-chart{display:flex;align-items:end;gap:8px;min-height:220px;width:100%}.column-item{display:grid;grid-template-rows:auto 190px auto;gap:5px;align-items:end;flex:1;text-align:center;min-width:48px}.column-value{font-size:12px;color:var(--muted)}.column-track{height:190px;display:flex;align-items:end;justify-content:center;background:linear-gradient(to top,#f5f8fc,#fff);border-bottom:1px solid var(--line)}.column-track>div{width:min(30px,70%);border-radius:5px 5px 0 0}.column-item>span{font-size:11px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.dot-row{display:grid;grid-template-columns:100px 1fr 54px;gap:8px;align-items:center;margin:10px 0}.dot-row>span{color:var(--muted);overflow:hidden;text-overflow:ellipsis}.dot-track{display:flex;gap:4px;min-height:15px;align-items:center}.dot-track i{width:10px;height:10px;border-radius:50%}.figure-grid{')
    standalone_html = standalone_html.replace('</head>', '<style>.svlink-locus-track{position:relative;height:104px;margin:14px 4px 0;background:linear-gradient(to bottom,#f8fbff,#fff);border:1px solid #dce6ef;border-radius:6px;overflow:hidden}.svlink-locus-axis{display:flex;justify-content:space-between;color:#64748b;font-size:11px;padding:8px;position:relative;z-index:4}.svlink-locus-line{position:absolute;left:1%;right:1%;top:64px;height:3px;background:#b8c7d6}.svlink-locus-feature,.svlink-locus-sv{position:absolute;top:54px;height:20px;border-radius:4px;min-width:6px}.svlink-locus-feature{background:#8fc7df;border:1px solid #4e9fbd;z-index:2}.svlink-locus-sv{background:#ef8f8f;border:2px solid #c0392b;z-index:3;top:46px;height:36px}.svlink-locus-legend{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:10px;color:#64748b;font-size:12px}.svlink-locus-legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:4px;vertical-align:-2px}.svlink-locus-legend .feature{background:#8fc7df;border:1px solid #4e9fbd}.svlink-locus-legend .sv{background:#ef8f8f;border:2px solid #c0392b}</style></head>')
    figure_html = '<section class="card"><h2 class="section-title">Publication-ready figures</h2><p class="section-note">Generated with matplotlib, seaborn and scienceplots using the same report data.</p><div class="figure-grid">' + ''.join(f'<img src="assets/{name}" alt="{key.replace("_", " ")}">' for key, name in payload.get('figures', {}).items()) + '</div></section>'
    manifest = payload.get('manifest', {})
    resource_names = [str(item.get('name') or item.get('id') or item) for item in payload.get('resources', [])]
    provenance_html = f'<section class="card"><h2 class="section-title">Provenance and resource contract</h2><div class="detail-row"><b>Generated</b><span>{html.escape(str(manifest.get("generatedAt", "Not reported")))}</span></div><div class="detail-row"><b>Parser</b><span>{html.escape(str(manifest.get("parser", "Not reported")))}</span></div><div class="detail-row"><b>Input VCF</b><span>{html.escape(str(manifest.get("sourceVcf", "Not reported")))}</span></div><div class="detail-row"><b>Resources</b><span>{html.escape(", ".join(resource_names) if resource_names else "No resource block was parsed")}</span></div></section>'
    gwas_html = ''
    if payload.get('gwas'):
        filtering = payload.get('overview', {}).get('filtering', {})
        reasons = filtering.get('reasons', {})
        parameters = filtering.get('parameters', {})
        reason_rows = ''.join(f'<tr><td>{html.escape(str(key))}</td><td>{html.escape(str(value))}</td></tr>' for key, value in reasons.items()) or '<tr><td colspan="2" class="muted">No variants were removed by the selected filters.</td></tr>'
        parameter_rows = ''.join(f'<tr><td>{html.escape(str(key))}</td><td>{html.escape(str(value))}</td></tr>' for key, value in parameters.items()) or '<tr><td colspan="2" class="muted">No explicit filters were selected.</td></tr>'
        association_meta = ''
        if payload['gwas'].get('associationRequested'):
            performance = payload['gwas'].get('performance', {})
            association_meta = f'<div class="detail-row"><b>Association design</b><span>{html.escape(str(payload["gwas"].get("phenotypeType", "unknown")))} phenotype · column {html.escape(str(payload["gwas"].get("phenotypeColumn", "unknown")))} · {html.escape(str(payload["gwas"].get("threads", "unknown")))} workers · {fmt_html(payload["gwas"].get("testedVariants", 0))} tested SVs · {html.escape(str(performance.get("runtimeSeconds", "n/a")))} s</span></div>'
        gwas_html = f'<section class="card"><h2 class="section-title">Population GWAS summary</h2><p class="section-note">Association statistics are shown only when an association engine is configured.</p><div class="grid"><div><div class="label">Input SVs</div><div class="metric">{fmt_html(filtering.get("inputVariants", 0))}</div></div><div><div class="label">Retained SVs</div><div class="metric">{fmt_html(filtering.get("retainedVariants", 0))}</div></div><div><div class="label">Removed SVs</div><div class="metric">{fmt_html(filtering.get("removedVariants", 0))}</div></div><div><div class="label">de novo status</div><div class="metric metric-small">{html.escape(str(payload["gwas"].get("deNovoStatus", "Not evaluated")))}</div></div></div>{association_meta}<div class="charts"><div><h3 class="section-title">Filter parameters</h3><table><thead><tr><th>Parameter</th><th>Value</th></tr></thead><tbody>{parameter_rows}</tbody></table></div><div><h3 class="section-title">Filter removal counts</h3><table><thead><tr><th>Reason</th><th>Count</th></tr></thead><tbody>{reason_rows}</tbody></table></div></div><p class="section-note">{html.escape(str(payload["gwas"].get("message", "")))}</p></section>'
    standalone_html = standalone_html.replace('<section class="card"><h2 class="section-title">Variant explorer</h2>', figure_html + '<section class="card"><h2 class="section-title">Variant explorer</h2>')
    standalone_html = standalone_html.replace(figure_html + '<section class="card"><h2 class="section-title">Variant explorer</h2>', figure_html + gwas_html + provenance_html + '<section class="card"><h2 class="section-title">Variant explorer</h2>')
    (output / 'index.html').write_text(standalone_html, encoding='utf-8')


LOCUS_CSS = r'''
.locus-svg-scroll{position:relative;overflow:auto;max-height:620px;border:1px solid #e5edf5;border-radius:8px;background:#fff}.locus-svg{display:block;width:100%;min-width:760px;height:auto;padding:8px}.locus-tick{font-size:11px;fill:#64748b}.locus-transcript-label{font-size:12px;font-weight:650;fill:#17324d}.locus-transcript-meta{font-size:10px;fill:#64748b}.locus-legend{display:flex;gap:14px;flex-wrap:wrap;padding:8px;color:#64748b;font-size:12px}.locus-legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:4px;vertical-align:-2px}.locus-controls{margin-bottom:10px;color:#64748b}.locus-controls select{margin-left:8px;padding:5px;border:1px solid #dce6ef;border-radius:5px;background:#fff}
.offline-detail-overlay{position:fixed;inset:0;z-index:20;background:rgba(16,42,67,.35);display:flex;align-items:flex-start;justify-content:center;padding:8vh 18px}.offline-detail-modal{position:relative;width:min(700px,100%);max-height:78vh;overflow:auto;background:#fff;border:1px solid #e5edf5;border-radius:8px;padding:24px;box-shadow:0 16px 48px rgba(16,42,67,.25)}.offline-detail-close{position:absolute;right:16px;top:16px}
.fallback-note{padding:8px 10px;margin-bottom:8px;background:#fff7e6;border:1px solid #ffd591;border-radius:6px;color:#8b5d00;font-size:12px}
.resource-id-list{max-height:110px;overflow:auto;min-width:230px;text-align:left}.resource-id-list .record-id{display:block;text-align:left;overflow-wrap:anywhere;font-size:12px}.annotation-group{text-align:center}.offline-detail-modal .detail-row span{overflow-wrap:anywhere;min-width:0}.offline-detail-modal pre{white-space:pre-wrap;overflow-wrap:anywhere}.drawer-panel{width:min(940px,100%)}
'''

CSS = r'''
:root{--navy:#102a43;--blue:#1677ff;--cyan:#13c2c2;--ink:#1f2d3d;--muted:#64748b;--line:#e5edf5;--paper:#f5f8fc;--green:#1f9d68;--orange:#f59e0b}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:14px/1.55 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}header{background:linear-gradient(120deg,#102a43,#19466b);color:#fff;padding:28px max(22px,calc((100% - 1180px)/2)) 32px}header h1{font-size:30px;line-height:1.15;margin:0 0 8px}header p{margin:0;color:#c7e5ff;max-width:740px}.wrap{max-width:1180px;margin:0 auto;padding:22px}.toolbar{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 18px}.toolbar input,.toolbar select{border:1px solid var(--line);border-radius:6px;background:#fff;padding:9px 11px;color:var(--ink);min-width:190px}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.card{background:#fff;border:1px solid var(--line);border-radius:8px;padding:18px;box-shadow:0 4px 18px rgba(16,42,67,.05);margin-bottom:16px}.metric{font-size:28px;font-weight:700;color:var(--navy)}.label{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}.section-title{font-size:18px;margin:0 0 4px}.section-note{color:var(--muted);margin:0 0 14px}.charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.bar{display:flex;align-items:center;gap:8px;margin:8px 0}.bar span:first-child{width:120px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.track{height:9px;background:#edf2f7;border-radius:5px;flex:1;overflow:hidden}.fill{height:100%;background:linear-gradient(90deg,var(--blue),var(--cyan));border-radius:5px}.bar b{width:52px;text-align:right}.table-wrap{overflow:auto}table{border-collapse:collapse;width:100%;min-width:880px}th,td{padding:10px 9px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}th{font-size:12px;color:var(--muted);background:#f8fbff;position:sticky;top:0}tr:hover td{background:#f8fbff}.link{color:var(--blue);cursor:pointer;text-decoration:none}.tag{display:inline-block;padding:2px 7px;border-radius:999px;background:#e8f3ff;color:#1457a6;margin:2px 3px 2px 0;font-size:12px}.muted{color:var(--muted)}.pill-row{display:flex;gap:8px;flex-wrap:wrap}.drawer{position:fixed;inset:0;background:rgba(16,42,67,.4);display:flex;justify-content:flex-end;z-index:5}.drawer-panel{background:#fff;width:min(620px,100%);height:100%;overflow:auto;padding:26px;box-shadow:-10px 0 30px rgba(0,0,0,.18)}.drawer-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}.close{border:0;background:#eef5fb;color:var(--navy);border-radius:5px;padding:7px 11px;cursor:pointer}.empty{padding:28px;color:var(--muted);text-align:center}.footer{color:var(--muted);font-size:12px;margin:28px 0}@media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}.charts{grid-template-columns:1fr}header h1{font-size:24px}}@media(max-width:520px){.grid{grid-template-columns:1fr}.wrap{padding:14px}header{padding:22px 14px}.toolbar input,.toolbar select{width:100%}}
'''

JS = r'''
const state={payload:{},query:'',type:'all',resource:'all',page:1,pageSize:25};
const $=s=>document.querySelector(s); const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=v=>Number(v||0).toLocaleString();
const palette=['#A8D8EA','#AAE3C3','#FFD3B6','#FFAAA5','#D7BDE2','#F9E79F','#B8E0D2','#F6C1C1','#C7CEEA','#E2F0CB'];
const columnDefs=[['id','Variant'],['chrom','Contig'],['start','Start'],['end','End'],['type','Type'],['length','Length'],['af','AF'],['carriers','Carriers'],['annotation','Annotation evidence']];
const columnValues=(v,key)=>key==='id'?v.id:key==='chrom'?v.chrom:key==='start'?v.start:key==='end'?v.end:key==='type'?v.type:key==='length'?v.length:key==='af'?(v.af||'Not reported'):key==='carriers'?v.carrierCount:key==='gene'?allFields(v).filter(f=>['gene','gene_name','gene_id','gene_symbol','symbol'].includes(f.field.toLowerCase())).map(f=>f.value).join(' | '):key.startsWith('resource:')?resourceIds(v,key.slice(9)).join(' | '):annotationText(v);
function applyColumnVisibility(){columnDefs.forEach(([key],index)=>{const display=state.columns.includes(key)?'':'none';document.querySelectorAll(`#variantPanel th:nth-child(${index+1}),#variantPanel td:nth-child(${index+1})`).forEach(cell=>cell.style.display=display);});}
function setupColumnOptions(){const node=$('#columnOptions');if(!node||node.children.length)return;node.innerHTML=columnDefs.map(([key,label])=>`<label class="column-option"><input type="checkbox" data-column="${key}" ${state.columns.includes(key)?'checked':''}> ${label}</label>`).join('');node.querySelectorAll('[data-column]').forEach(input=>input.onchange=e=>{const key=e.target.dataset.column;if(e.target.checked){if(!state.columns.includes(key))state.columns.push(key);}else{if(state.columns.length>1)state.columns=state.columns.filter(item=>item!==key);else e.target.checked=true;}applyColumnVisibility();});const exportButton=$('#exportTsv');if(exportButton)exportButton.onclick=exportTsv;}
function exportTsv(){const rows=(state.payload.variants||[]).filter(rowMatches);const header=state.columns.map(key=>columnDefs.find(item=>item[0]===key)?.[1]||key);const body=rows.map(row=>state.columns.map(key=>String(columnValues(row,key)??'').replace(/\t|\r?\n/g,' ')));const text=[header,...body].map(row=>row.join('\t')).join('\n')+'\n';const blob=new Blob([text],{type:'text/tab-separated-values;charset=utf-8'});const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download='svlink-variant-explorer.tsv';anchor.click();URL.revokeObjectURL(url);}
const columnDefs=[['id','Variant'],['chrom','Contig'],['start','Start'],['end','End'],['type','Type'],['length','Length'],['af','AF'],['carriers','Carriers'],['annotation','Annotation evidence']];
const columnValues=(v,key)=>key==='id'?v.id:key==='chrom'?v.chrom:key==='start'?v.start:key==='end'?v.end:key==='type'?v.type:key==='length'?v.length:key==='af'?(v.af||'Not reported'):key==='carriers'?v.carrierCount:key==='gene'?allFields(v).filter(f=>['gene','gene_name','gene_id','gene_symbol','symbol'].includes(f.field.toLowerCase())).map(f=>f.value).join(' | '):key.startsWith('resource:')?resourceIds(v,key.slice(9)).join(' | '):annotationText(v);
function applyColumnVisibility(){columnDefs.forEach(([key],index)=>{const display=state.columns.includes(key)?'':'none';document.querySelectorAll(`#variantPanel th:nth-child(${index+1}),#variantPanel td:nth-child(${index+1})`).forEach(cell=>cell.style.display=display);});}
function setupColumnOptions(){const node=$('#columnOptions');if(!node||node.children.length)return;node.innerHTML=columnDefs.map(([key,label])=>`<label class="column-option"><input type="checkbox" data-column="${key}" ${state.columns.includes(key)?'checked':''}> ${label}</label>`).join('');node.querySelectorAll('[data-column]').forEach(input=>input.onchange=e=>{const key=e.target.dataset.column;if(e.target.checked){if(!state.columns.includes(key))state.columns.push(key);}else{if(state.columns.length>1)state.columns=state.columns.filter(item=>item!==key);else e.target.checked=true;}applyColumnVisibility();});const exportButton=$('#exportTsv');if(exportButton)exportButton.onclick=exportTsv;}
function exportTsv(){const rows=(state.payload.variants||[]).filter(rowMatches);const header=state.columns.map(key=>columnDefs.find(item=>item[0]===key)?.[1]||key);const body=rows.map(row=>state.columns.map(key=>String(columnValues(row,key)??'').replace(/\t|\r?\n/g,' ')));const text=[header,...body].map(row=>row.join('\t')).join('\n')+'\n';const blob=new Blob([text],{type:'text/tab-separated-values;charset=utf-8'});const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download='svlink-variant-explorer.tsv';anchor.click();URL.revokeObjectURL(url);}
function bars(obj){const entries=Object.entries(obj||{}); const max=Math.max(1,...entries.map(([,v])=>Number(v))); return entries.sort((a,b)=>b[1]-a[1]).slice(0,14).map(([k,v])=>`<div class="bar"><span title="${esc(k)}">${esc(k)}</span><div class="track"><div class="fill" style="width:${Math.max(2,Number(v)/max*100)}%"></div></div><b>${fmt(v)}</b></div>`).join('')||'<div class="empty">No data</div>'}
function render(){const o=state.payload.overview||{},vs=state.payload.variants||[]; $('#subtitle').textContent=`${o.genomeBuild||'Genome build unavailable'} · ${fmt(o.variantCount)} structural variants · ${fmt(o.sampleCount)} sample(s) · generated ${state.payload.manifest?.generatedAt||''}`; for(const [id,val] of [['variantCount',o.variantCount],['geneCount',o.geneCount],['knownSvCount',o.knownSvCount],['annotationHitCount',o.annotationHitCount]]) $(`#${id}`).textContent=fmt(val); $('#typeChart').innerHTML=bars(o.svTypeCounts); $('#chromChart').innerHTML=bars(o.chromosomeCounts); $('#lengthChart').innerHTML=bars(o.lengthBins); $('#afChart').innerHTML=bars(o.alleleFrequencyBins); $('#carrierChart').innerHTML=bars(o.carrierBins); $('#resourceChart').innerHTML=bars(o.resourceCounts); const filtered=vs.filter(v=>(state.type==='all'||v.type===state.type)&&(state.resource==='all'||(v.annotations||[]).some(a=>a.fields.some(f=>f.field===state.resource)))&&(!state.query||JSON.stringify(v).toLowerCase().includes(state.query.toLowerCase()))); const start=(state.page-1)*state.pageSize; $('#variantCountLabel').textContent=`Showing ${fmt(Math.min(start+1,filtered.length))}-${fmt(Math.min(start+state.pageSize,filtered.length))} of ${fmt(filtered.length)}`; $('#variantRows').innerHTML=filtered.slice(start,start+state.pageSize).map(v=>`<tr><td><a class="link" data-variant="${esc(v.id)}">${esc(v.id)}</a></td><td>${esc(v.chrom)}</td><td>${fmt(v.start)}-${fmt(v.end)}</td><td><span class="tag">${esc(v.type)}</span></td><td>${fmt(v.length)}</td><td>${esc(v.af||'—')}</td><td>${fmt(v.carrierCount)}</td><td>${(v.annotations||[]).slice(0,3).map(a=>a.fields.map(f=>`<span class="tag">${esc(f.field)}: ${esc(f.value)}</span>`).join('')).join('')||'<span class="muted">—</span>'}</td></tr>`).join('')||'<tr><td colspan="8" class="empty">No variants match the current filters.</td></tr>'; $('#pageLabel').textContent=`Page ${state.page}`; $('#prev').disabled=state.page===1; $('#next').disabled=start+state.pageSize>=filtered.length; document.querySelectorAll('[data-variant]').forEach(el=>el.onclick=()=>openVariant(el.dataset.variant));}
function openVariant(id){const v=(state.payload.variants||[]).find(x=>x.id===id); if(!v)return; $('#drawer').innerHTML=`<div class="drawer-panel"><div class="drawer-head"><div><div class="label">Variant detail</div><h2>${esc(v.id)}</h2></div><button class="close" onclick="closeDrawer()">Close</button></div><div class="pill-row"><span class="tag">${esc(v.chrom)}:${fmt(v.start)}-${fmt(v.end)}</span><span class="tag">${esc(v.type)}</span><span class="tag">${fmt(v.length)} bp</span></div><div class="card"><h3 class="section-title">Population signal</h3><p>Allele frequency: <b>${esc(v.af||'not reported')}</b><br>Carrier count: <b>${fmt(v.carrierCount)}</b><br>Filter: <b>${esc(v.filter)}</b><br>Quality: <b>${esc(v.quality||'not reported')}</b></p></div><div class="card"><h3 class="section-title">Annotation evidence</h3>${(v.annotations||[]).map(a=>`<div style="margin:10px 0"><span class="muted">${esc(a.chrom)}:${fmt(a.start)}-${fmt(a.end)}</span><div>${a.fields.map(f=>`<span class="tag">${esc(f.field)}: ${esc(f.value)}</span>`).join('')}</div></div>`).join('')||'<div class="empty">No overlapping annotation was reported for this SV.</div>'}</div></div>`; $('#drawer').style.display='flex';}
function closeDrawer(){$('#drawer').style.display='none';}
async function load(){const embedded=window.__SVLINK_DATA__; if(embedded){state.payload=embedded; render(); return;} const files=['overview.json','variants.json','genes.json','known-svs.json','resources.json','manifest.json']; const vals=await Promise.all(files.map(f=>fetch(`data/${f}`).then(r=>r.json()))); state.payload={overview:vals[0],variants:vals[1],genes:vals[2],knownSvs:vals[3],resources:vals[4],manifest:vals[5]}; render();}
$('#query').oninput=e=>{state.query=e.target.value;state.page=1;render()}; $('#type').onchange=e=>{state.type=e.target.value;state.page=1;render()}; $('#resource').onchange=e=>{state.resource=e.target.value;state.page=1;render()}; $('#prev').onclick=()=>{state.page--;render()}; $('#next').onclick=()=>{state.page++;render()}; $('#drawer').onclick=e=>{if(e.target.id==='drawer')closeDrawer()}; load().catch(e=>{$('#app').innerHTML=`<div class="card"><b>Report data could not be loaded.</b><p class="muted">${esc(e.message)}</p></div>`});
'''

OFFLINE_RESOURCE_PATCH = r'''
function resolveOpenTargetsGeneId(gene){
  if(gene.openTargetsGeneIdStatus==='ambiguous')return {ambiguous:true};
  const direct=String(gene.id||'').replace(/\.\d+$/,'');
  if(/^ENSG\d+$/.test(direct))return {id:direct};
  if(/^ENSG\d+$/.test(gene.openTargetsGeneId||''))return {id:gene.openTargetsGeneId};
  return {};
}
function geneForField(value){
  const genes=state.payload.genes||[];
  const direct=genes.find(gene=>gene.id===value);
  if(direct)return direct;
  if(/^ENSG\d+(?:\.\d+)?$/.test(value)){
    const stable=value.replace(/\.\d+$/,'');
    const versioned=genes.filter(gene=>String(gene.id||'').replace(/\.\d+$/,'')===stable);
    if(versioned.length===1)return versioned[0];
  }
  const symbols=genes.filter(gene=>gene.symbol===value);
  if(symbols.length===1)return symbols[0];
}
function loadOpenTargets({id:targetId,ambiguous}){
  const button=$('#loadOpenTargets'),status=$('#openTargetsStatus'),body=$('#openTargetsBody');
  if(!targetId){status.textContent=ambiguous?'UNAVAILABLE · Conflicting gene identifiers.':'UNAVAILABLE · No exact Ensembl gene ID is available.';return;}
  button.disabled=true;body.innerHTML='';status.textContent='Loading…';
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),10000);
  return fetch('https://api.platform.opentargets.org/api/v4/graphql',{method:'POST',signal:controller.signal,headers:{'content-type':'application/json'},body:JSON.stringify({query:'query GeneEvidence($id:String!){target(ensemblId:$id){id approvedSymbol approvedName biotype associatedDiseases(page:{index:0,size:5}){count rows{score disease{id name}}}}}',variables:{id:targetId}})})
    .then(async response=>{const result=await response.json();const target=result.data?.target;if(!response.ok||result.errors||target?.id!==targetId)throw new Error(result.errors?.[0]?.message||'No exact Open Targets target returned.');return target;})
    .then(target=>{status.textContent='LIVE';body.innerHTML=`<div class="detail-row"><b>Matched gene ID</b><span>${esc(target.id)}</span></div><div class="detail-row"><b>Approved name</b><span>${esc(target.approvedName||'Not reported')}</span></div><div class="detail-row"><b>Biotype</b><span>${esc(target.biotype||'Not reported')}</span></div><div class="detail-row"><b>Disease associations</b><span>${fmt(target.associatedDiseases?.count||0)}</span></div>${(target.associatedDiseases?.rows||[]).map(row=>`<div class="detail-row"><b>${esc(row.disease.name)}</b><span>score ${Number(row.score||0).toFixed(3)}</span></div>`).join('')}`;})
    .catch(error=>{status.textContent='UNAVAILABLE';body.innerHTML=`<div class="empty">${esc(error.name==='AbortError'?'Open Targets did not respond in time.':error.message||'Open Targets is unavailable.')}</div>`;})
    .finally(()=>{clearTimeout(timeout);button.disabled=false;});
}
function resourceNames(){return [...new Set([...(state.payload.overview?.annotationResources||[]),...(state.payload.variants||[]).flatMap(v=>(v.annotations||[]).map(a=>a.resource||''))])].filter(n=>n&&!['gene','gencode','refseq'].includes(n.toLowerCase()));}
function geneGroups(v){
  const groups=new Map();
  allFields(v).filter(f=>['gene','gene_name','gene_symbol','symbol','gene_id'].includes(f.field.toLowerCase())).forEach(f=>{
    const value=String(f.value||'');
    const gene=geneForField(value);
    if(!gene)return;
    const label=gene.symbol||value;
    if(!groups.has(label))groups.set(label,new Map());
    groups.get(label).set(gene.id,gene);
  });
  return groups;
}
function geneLinks(v, row=0){
  return [...geneGroups(v)].map(([label,genes])=>{
    const key=genes.size===1?'data-gene':'data-gene-label';
    const value=genes.size===1?genes.keys().next().value:label;
    return '<button class="inline-link" '+key+'="'+esc(value)+'" data-variant-row="'+row+'">'+esc(label)+'</button>';
  }).join(', ')||'<span class="muted">—</span>';
}
function openGeneGroup(label,v){
  const genes=v&&geneGroups(v).get(label);
  if(!genes)return;
  const drawer=$('#drawer');
  drawer.innerHTML='<div class="drawer-panel"><div class="drawer-head"><h2>'+esc(label)+'</h2><button class="close" onclick="closeDrawer()">Close</button></div>'
    +[...genes.values()].map(gene=>'<button class="inline-link" data-gene="'+esc(gene.id)+'">'+esc([...(gene.resources||[]),gene.id].join(' · '))+'</button>').join('<br>')+'</div>';
  drawer.style.display='flex';
  drawer.querySelectorAll('[data-gene]').forEach(el=>el.onclick=()=>openGene(el.dataset.gene,v));
}
function resourceHits(v,name){return [...new Map((v.annotations||[]).filter(a=>a.resource===name).map(a=>[a.recordId||a.chrom+':'+a.start+'-'+a.end,a])).values()];}
function resourceIds(v,name){return resourceHits(v,name).map(a=>a.recordId||a.chrom+':'+a.start+'-'+a.end);}
function renderResourceTable(){
  const names=resourceNames(),panel=$('#variantPanel'),table=panel?.querySelector('table');if(!table)return;
  if(!columnDefs.some(([k])=>k==='gene')){columnDefs.splice(8,1,['gene','Reference gene']);state.columns=state.columns.filter(k=>k!=='annotation');state.columns.push('gene');}
  names.forEach(name=>{const key='resource:'+name;if(!columnDefs.some(([k])=>k===key)){columnDefs.push([key,name]);state.columns.push(key);}});
  const visible=columnDefs.filter(([k])=>state.columns.includes(k)),base=visible.filter(([k])=>!k.startsWith('resource:')),res=visible.filter(([k])=>k.startsWith('resource:'));
  const headers=base.map(([k,label])=>'<th rowspan="2" data-col="'+esc(k)+'">'+esc(label)+'</th>').join('');
  const annotationHeader=res.length?'<th colspan="'+res.length+'" class="annotation-group">Annotation</th>':'';
  const children=res.map(([k,label])=>'<th data-col="'+esc(k)+'">'+esc(label)+'</th>').join('');
  const filters=visible.map(([k,label])=>'<th><input aria-label="Search '+esc(label)+'" data-resource-filter="'+esc(k)+'" value="'+esc(state.filters[k]||'')+'" placeholder="Search '+esc(label)+'"></th>').join('');
  table.querySelector('thead').innerHTML='<tr>'+headers+annotationHeader+'</tr><tr>'+children+'</tr><tr class="filter-row">'+filters+'</tr>';
  const matching=(state.payload.variants||[]).filter(rowMatches),slice=matching.slice((state.page-1)*state.pageSize,state.page*state.pageSize);
  $('#variantRows').innerHTML=slice.map((v,row)=>'<tr>'+visible.map(([k])=>{
    let content;if(k==='gene')content=geneLinks(v,row);else if(k.startsWith('resource:'))content=resourceHits(v,k.slice(9)).map(a=>'<button class="inline-link record-id" data-hit-resource="'+esc(a.resource)+'" data-hit-record="'+esc(a.recordId)+'" data-variant-row="'+row+'">'+esc(a.recordId)+'</button>').join('')||'—';
    else if(k==='id')content='<button class="inline-link" data-variant-row="'+row+'" data-variant>'+esc(v.id)+'</button>';
    else content=esc(columnValues(v,k));
    if(k.startsWith('resource:'))content='<div class="resource-id-list">'+content+'</div>';
    return '<td data-col="'+esc(k)+'">'+content+'</td>';
  }).join('')+'</tr>').join('')||'<tr><td colspan="'+visible.length+'" class="empty">No SVs match the current filters.</td></tr>';
  const options=$('#columnOptions');if(options){options.innerHTML=columnDefs.map(([k,label])=>'<label class="column-option"><input type="checkbox" data-new-column="'+esc(k)+'" '+(state.columns.includes(k)?'checked':'')+'> '+esc(label)+'</label>').join('');options.querySelectorAll('[data-new-column]').forEach(e=>e.onchange=()=>{const k=e.dataset.newColumn;state.columns=e.checked?[...new Set([...state.columns,k])]:state.columns.filter(x=>x!==k);render();});}
  table.querySelectorAll('[data-resource-filter]').forEach(el=>el.oninput=()=>{state.filters[el.dataset.resourceFilter]=el.value;state.page=1;const key=el.dataset.resourceFilter,caret=el.selectionStart;render();const updated=Array.from(table.querySelectorAll('[data-resource-filter]')).find(x=>x.dataset.resourceFilter===key);updated?.focus();updated?.setSelectionRange(caret,caret);});
  table.querySelectorAll('[data-gene]').forEach(el=>el.onclick=()=>openGene(el.dataset.gene,slice[Number(el.dataset.variantRow)]));
  table.querySelectorAll('[data-gene-label]').forEach(el=>el.onclick=()=>openGeneGroup(el.dataset.geneLabel,slice[Number(el.dataset.variantRow)]));
  table.querySelectorAll('[data-variant]').forEach(el=>el.onclick=()=>openVariant(slice[Number(el.dataset.variantRow)]));
  table.querySelectorAll('[data-hit-record]').forEach(el=>el.onclick=()=>{
    const v=slice[Number(el.dataset.variantRow)];
    const hit=v?.annotations.find(a=>a.resource===el.dataset.hitResource&&a.recordId===el.dataset.hitRecord);
    if(hit)openAnnotationRecord(hit,v);
  });
  const resourceSelect=$('#resource');if(resourceSelect){resourceSelect.innerHTML='<option value="all">All annotation resources</option>'+names.map(n=>'<option>'+esc(n)+'</option>').join('');resourceSelect.value=state.resource;}
}
async function openAnnotationRecord(hit,v){
  if(hit.detailAsset){try{if(!window.__SVLINK_ANNOTATION_DETAILS__?.[hit.detailKey])await loadLocalScript(hit.detailAsset);hit={...hit,...window.__SVLINK_ANNOTATION_DETAILS__?.[hit.detailKey]};}catch(error){alert('Annotation detail could not be loaded.');return;}}
  const overlay=document.createElement('div');overlay.className='offline-detail-overlay';overlay.setAttribute('role','dialog');overlay.setAttribute('aria-label','Annotation record');const raw=hit.rawAttributes||(hit.fields||[]).find(f=>f.field==='attributes')?.value||'';
  const infoText=raw;
  const attrs={};infoText.split(';').forEach(item=>{const p=item.indexOf('=');if(p>0){const k=item.slice(0,p).trim().split(' ').pop();if(/^[A-Za-z0-9_]+$/.test(k))attrs[k]=item.slice(p+1);}});
  overlay.innerHTML='<div class="offline-detail-modal"><button class="close offline-detail-close">Close</button><h2>'+esc(hit.resource)+' · '+esc(hit.recordId)+'</h2><div class="detail-row"><b>Matched input SV</b><span>'+esc(v.id)+' · '+esc(v.type)+' · '+esc(v.chrom)+':'+fmt(v.start)+'–'+fmt(v.end)+'</span></div><h3>Original resource attributes</h3>'+Object.entries(attrs).map(([k,val])=>'<div class="detail-row"><b>'+esc(k)+'</b><span>'+esc(val)+'</span></div>').join('')+'<details><summary>Raw record</summary><pre>'+esc(raw)+'</pre></details></div>';
  overlay.onclick=e=>{if(e.target===overlay||e.target.classList.contains('offline-detail-close'))overlay.remove();};document.body.appendChild(overlay);
}
'''

JS2 = r'''
const state={payload:{},type:'all',resource:'all',page:1,pageSize:25,hideUnannotated:false,filters:{},activeView:'summary',columns:['id','chrom','start','end','type','length','af','carriers','annotation']};
const $=s=>document.querySelector(s);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=v=>Number(v||0).toLocaleString();
const palette=['#A8D8EA','#AAE3C3','#FFD3B6','#FFAAA5','#D7BDE2','#F9E79F','#B8E0D2','#F6C1C1','#C7CEEA','#E2F0CB'];
const columnDefs=[['id','Variant'],['chrom','Contig'],['start','Start'],['end','End'],['type','Type'],['length','Length'],['af','AF'],['carriers','Carriers'],['annotation','Annotation evidence']];
const columnValues=(v,key)=>key==='id'?v.id:key==='chrom'?v.chrom:key==='start'?v.start:key==='end'?v.end:key==='type'?v.type:key==='length'?v.length:key==='af'?(v.af||'Not reported'):key==='carriers'?v.carrierCount:key==='gene'?allFields(v).filter(f=>['gene','gene_name','gene_id','gene_symbol','symbol'].includes(f.field.toLowerCase())).map(f=>f.value).join(' | '):key.startsWith('resource:')?resourceIds(v,key.slice(9)).join(' | '):annotationText(v);
function applyColumnVisibility(){columnDefs.forEach(([key],index)=>{const display=state.columns.includes(key)?'':'none';document.querySelectorAll(`#variantPanel th:nth-child(${index+1}),#variantPanel td:nth-child(${index+1})`).forEach(cell=>cell.style.display=display);});}
function setupColumnOptions(){const node=$('#columnOptions');if(!node||node.children.length)return;node.innerHTML=columnDefs.map(([key,label])=>`<label class="column-option"><input type="checkbox" data-column="${key}" ${state.columns.includes(key)?'checked':''}> ${label}</label>`).join('');node.querySelectorAll('[data-column]').forEach(input=>input.onchange=e=>{const key=e.target.dataset.column;if(e.target.checked){if(!state.columns.includes(key))state.columns.push(key);}else{if(state.columns.length>1)state.columns=state.columns.filter(item=>item!==key);else e.target.checked=true;}applyColumnVisibility();});const exportButton=$('#exportTsv');if(exportButton)exportButton.onclick=exportTsv;}
function exportTsv(){const rows=(state.payload.variants||[]).filter(rowMatches);const header=state.columns.map(key=>columnDefs.find(item=>item[0]===key)?.[1]||key);const body=rows.map(row=>state.columns.map(key=>String(columnValues(row,key)??'').replace(/\t|\r?\n/g,' ')));const text=[header,...body].map(row=>row.join('\t')).join('\n')+'\n';const blob=new Blob([text],{type:'text/tab-separated-values;charset=utf-8'});const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download='svlink-variant-explorer.tsv';anchor.click();URL.revokeObjectURL(url);}
function allFields(v){return (v.annotations||[]).flatMap(a=>a.fields||[]);}
function hasAnnotation(v){return allFields(v).some(f=>String(f.value||'').trim()!==''&&String(f.value||'')!=='.');}
function annotationText(v){return allFields(v).map(f=>`${f.field}: ${f.value}`).join(' | ');}
function hit(values, key){const q=String(values[key]||'').toLowerCase().trim(); if(!q)return true; return String(values.value||'').toLowerCase().includes(q);}
function bars(obj){const entries=Object.entries(obj||{});const max=Math.max(1,...entries.map(([,v])=>Number(v)));return entries.sort((a,b)=>b[1]-a[1]).slice(0,14).map(([k,v],i)=>`<div class="bar"><span title="${esc(k)}">${esc(k)}</span><div class="track"><div class="fill" style="width:${Math.max(2,Number(v)/max*100)}%;background:${palette[i%palette.length]}"></div></div><b>${fmt(v)}</b></div>`).join('')||'<div class="empty">No data</div>';}
function donut(obj){const entries=Object.entries(obj||{}).sort((a,b)=>b[1]-a[1]).slice(0,8);const total=Math.max(1,entries.reduce((sum,[,v])=>sum+Number(v),0));let cursor=0;const stops=entries.map(([,v],i)=>{const start=cursor;cursor+=Number(v)/total*360;return `${palette[i%palette.length]} ${start}deg ${cursor}deg`;}).join(',');return entries.length?`<div class="donut-layout"><div class="donut" style="background:conic-gradient(${stops})"><div class="donut-hole">${fmt(total)}</div></div><div class="legend-list">${entries.map(([k,v],i)=>`<div><i style="background:${palette[i%palette.length]}"></i><span>${esc(k)}</span><b>${fmt(v)}</b></div>`).join('')}</div></div>`:'<div class="empty">No data</div>';}
function columns(obj){const entries=Object.entries(obj||{});const max=Math.max(1,...entries.map(([,v])=>Number(v)));return entries.length?`<div class="column-chart">${entries.map(([k,v],i)=>`<div class="column-item"><div class="column-value">${fmt(v)}</div><div class="column-track"><div style="height:${Math.max(5,Number(v)/max*100)}%;background:${palette[i%palette.length]}"></div></div><span title="${esc(k)}">${esc(k)}</span></div>`).join('')}</div>`:'<div class="empty">No data</div>';}
function dots(obj){const entries=Object.entries(obj||{}).sort((a,b)=>Number(a[0])-Number(b[0])).slice(0,16);const max=Math.max(1,...entries.map(([,v])=>Number(v)));return entries.map(([k,v],i)=>`<div class="dot-row"><span>${esc(k)}</span><div class="dot-track">${Array.from({length:Math.max(1,Math.min(24,Math.round(Number(v)/max*24)))},()=>`<i style="background:${palette[i%palette.length]}"></i>`).join('')}</div><b>${fmt(v)}</b></div>`).join('')||'<div class="empty">No data</div>';}
function linkForField(field,variant){
  const value=field.value;
  const gene=geneForField(String(value??''));
  if(gene)return `<button class="inline-link" data-gene="${esc(gene.id)}" data-variant-context="${esc(variant?.id||'')}">${esc(value)}</button>`;
  const known=(state.payload.knownSvs||[]).find(x=>x.id===value);
  if(known)return `<button class="inline-link" data-known="${esc(known.id)}">${esc(value)}</button>`;
  return `<span class="tag">${esc(field.field)}: ${esc(value)}</span>`;
}
function rowMatches(v){
  if(state.hideUnannotated&&!hasAnnotation(v))return false;
  if(state.type!=='all'&&v.type!==state.type)return false;
  if(state.resource!=='all'&&!(v.annotations||[]).some(a=>a.resource===state.resource))return false;
  const values={id:v.id,chrom:v.chrom,start:v.start,end:v.end,type:v.type,length:v.length,af:v.af||'',carriers:v.carrierCount,annotation:annotationText(v)};
  for(const key of Object.keys(state.filters)){const value=key.startsWith('resource:')?resourceIds(v,key.slice(9)).join(' '):key==='gene'?allFields(v).filter(f=>['gene','gene_name','gene_id','gene_symbol','symbol'].includes(f.field.toLowerCase())).map(f=>f.value).join(' '):values[key];if(!String(value??'').toLowerCase().includes(String(state.filters[key]||'').toLowerCase()))return false;}
  return true;
}
function loadLocalScript(src){return new Promise((resolve,reject)=>{const script=document.createElement('script');script.src=src;script.onload=resolve;script.onerror=reject;document.head.appendChild(script);});}
async function ensureVariants(){if(state.payload.variants)return render();const label=$('#variantCountLabel');if(label)label.textContent='Loading variant data…';try{await Promise.all([loadLocalScript('assets/variants-data.js'),loadLocalScript('assets/entities-data.js')]);state.payload.variants=window.__SVLINK_VARIANTS__||[];state.payload.genes=window.__SVLINK_ENTITIES__?.genes||[];state.payload.knownSvs=window.__SVLINK_ENTITIES__?.knownSvs||[];render();}catch(error){if(label)label.textContent=`Variant data could not be loaded: ${error.message}`;}}
function render(){
  setupColumnOptions();
  if(state.activeView==='variants'&&!state.payload.variants){ensureVariants();return;}
  const o=state.payload.overview||{},vs=state.payload.variants||[];
  $('#subtitle').textContent=`${o.genomeBuild||'Genome build unavailable'} · ${fmt(o.variantCount)} structural variants · ${fmt(o.sampleCount)} sample(s) · generated ${state.payload.manifest?.generatedAt||''}`;
  for(const [id,val] of [['variantCount',o.variantCount],['geneCount',o.geneCount],['knownSvCount',o.knownSvCount],['annotationHitCount',o.annotationHitCount]]){const node=$(`#${id}`);if(node)node.textContent=fmt(val);}
  const chartBuilders=[['typeChart',()=>donut(o.svTypeCounts)],['chromChart',()=>bars(o.chromosomeCounts)],['lengthChart',()=>columns(o.lengthBins)],['afChart',()=>columns(o.alleleFrequencyBins)],['carrierChart',()=>dots(o.carrierBins)],['resourceChart',()=>bars(o.resourceCounts)]];for(const [id,builder] of chartBuilders){const node=$(`#${id}`);if(node)node.innerHTML=builder();}const matrixNode=$('#resourceMatrix');if(matrixNode){const types=Object.keys(o.svTypeCounts||{}),matrix=o.resourceTypeCounts||{},max=Math.max(1,...Object.values(matrix).flatMap(row=>types.map(type=>Number(row[type]||0))));matrixNode.innerHTML=Object.entries(matrix).map(([resource,row])=>`<div class="resource-matrix-row"><b>${esc(resource)}</b>${types.map(type=>`<span title="${esc(type)}: ${fmt(row[type]||0)}" style="opacity:${Math.max(.18,(row[type]||0)/max)}">${fmt(row[type]||0)}</span>`).join('')}</div>`).join('')||'<div class="empty">No resource overlap matrix was returned.</div>';}
  if(state.activeView!=='variants'){const rows=$('#variantRows');if(rows)rows.innerHTML='';const label=$('#variantCountLabel');if(label)label.textContent='Open Variant explorer to load the table.';return;}
  const filtered=vs.filter(rowMatches);const start=(state.page-1)*state.pageSize;
  const pages=Math.max(1,Math.ceil(filtered.length/state.pageSize)); if(state.page>pages){state.page=pages;return render();}
  $('#variantCountLabel').textContent=`${fmt(filtered.length)} matching records`;
  $('#toggleUnannotated').textContent=state.hideUnannotated?'Show all SVs':'Hide unannotated SVs';
  $('#pageLabel').textContent=`Page ${state.page} of ${pages}`;$('#pageJump').value=state.page;$('#pageSizeTop').value=state.pageSize;$('#prev').disabled=state.page===1;$('#next').disabled=start+state.pageSize>=filtered.length;
  renderResourceTable();
}
function openVariant(v){if(!v)return;$('#drawer').innerHTML=`<div class="drawer-panel"><div class="drawer-head"><div><div class="label">Variant detail</div><h2>${esc(v.id)}</h2></div><button class="close" onclick="closeDrawer()">Close</button></div><div class="pill-row"><span class="tag">${esc(v.chrom)}:${fmt(v.start)}-${fmt(v.end)}</span><span class="tag">${esc(v.type)}</span><span class="tag">${fmt(v.length)} bp</span></div><div class="card"><h3 class="section-title">Population signal</h3><p>Allele frequency: <b>${esc(v.af||'Not reported')}</b><br>Carrier count: <b>${fmt(v.carrierCount)}</b><br>Caller FILTER: <b>${esc(v.filter)}</b><br>Quality: <b>${esc(v.quality||'Not reported')}</b></p></div><div class="card"><h3 class="section-title">Annotation evidence</h3>${allFields(v).map(linkForField).join('')||'<div class="empty">No overlapping annotation was reported for this SV.</div>'}</div></div>`;$('#drawer').style.display='flex';bindDrawerLinks(v);}
function openKnown(id){const known=(state.payload.knownSvs||[]).find(x=>x.id===id);if(!known)return;$('#drawer').innerHTML=`<div class="drawer-panel"><div class="drawer-head"><div><div class="label">Known structural variant</div><h2>${esc(known.id)}</h2></div><button class="close" onclick="closeDrawer()">Close</button></div><div class="card"><h3 class="section-title">Normalized attributes</h3><div class="detail-row"><b>Coordinates</b><span>${esc(known.chrom)}:${fmt(known.start)}-${fmt(known.end)}</span></div><div class="detail-row"><b>Type</b><span>${esc(known.type)}</span></div><div class="detail-row"><b>Clinical significance</b><span>${esc(known.clinicalSignificance)}</span></div><div class="detail-row"><b>Review status</b><span>${esc(known.reviewStatus)}</span></div></div><div class="card"><h3 class="section-title">All source attributes</h3>${Object.entries(known.attributes||{}).map(([key,value])=>`<div class="detail-row"><b>${esc(key)}</b><span>${esc(value)}</span></div>`).join('')}</div><div class="card"><h3 class="section-title">Source records</h3>${(known.externalLinks||[]).map(link=>`<a class="external-link" href="${esc(link)}" target="_blank" rel="noopener">Open official record ↗</a>`).join('<br>')}</div></div>`;$('#drawer').style.display='flex';}
function locusSvg(data,variant){
  const min=Number(data.region.start), max=Number(data.region.end), span=Math.max(1,max-min+1), width=960, label=235, row=42, top=46;
  const pos=value=>label+(Number(value)-min)/span*(width-label-16), rows=data.transcripts||[], height=top+Math.max(1,rows.length)*row+20;
  const colors={UTR5:'#F6B6C8',EXON:'#A8D8C0',UTR3:'#AFC8F2'}, svColors={DEL:'#F29A9A',DUP:'#C8B6E9',INV:'#9BC7E5',INS:'#F3C78E',BND:'#F6D58F'};
  const ticks=Array.from({length:6},(_,i)=>Math.round(min+(max-min)*i/5));
  let out='<div class="locus-svg-scroll"><svg class="locus-svg" viewBox="0 0 '+width+' '+height+'" role="img" aria-label="'+esc(data.symbol)+' transcript and SV locus">';
  out+='<line x1="'+label+'" x2="'+(width-16)+'" y1="34" y2="34" stroke="#8da2b5"/>';
  ticks.forEach(t=>{out+='<line x1="'+pos(t)+'" x2="'+pos(t)+'" y1="29" y2="39" stroke="#8da2b5"/><text x="'+pos(t)+'" y="18" text-anchor="middle" class="locus-tick">'+fmt(t)+'</text>';});
  if(variant){const kind=String(variant.type||'').toUpperCase(), color=svColors[kind]||'#C9CCD6', left=pos(variant.start), right=pos(variant.end);if(kind==='INS'){out+='<line x1="'+left+'" x2="'+left+'" y1="'+(top-7)+'" y2="'+(height-16)+'" stroke="'+color+'" stroke-width="6" stroke-dasharray="4 3" opacity=".8">';}else{out+='<rect x="'+left+'" y="'+(top-8)+'" width="'+Math.max(4,right-left)+'" height="'+(height-top-4)+'" fill="'+color+'" fill-opacity=".22" stroke="'+color+'" stroke-width="2" stroke-dasharray="7 4">';}out+='<title>'+esc(variant.id+' · '+kind+' · '+variant.chrom+':'+variant.start+'-'+variant.end+' · '+variant.length+' bp')+'</title>';out+=kind==='INS'?' </line>':'</rect>';}
  rows.forEach((transcript,index)=>{const y=top+index*row;out+='<text x="8" y="'+(y+17)+'" class="locus-transcript-label">'+esc(transcript.transcriptId)+'</text><text x="8" y="'+(y+31)+'" class="locus-transcript-meta">'+esc(transcript.strand+' · '+transcript.start+'–'+transcript.end)+'</text><line x1="'+pos(transcript.start)+'" x2="'+pos(transcript.end)+'" y1="'+(y+20)+'" y2="'+(y+20)+'" stroke="#B8C2CC" stroke-width="2"/>';(transcript.segments||[]).forEach(segment=>{const title=[transcript.transcriptId,segment.kind,'exon '+(segment.exonNumber||'—'),segment.start+'-'+segment.end,segment.length+' bp',data.source].join(' · ');out+='<rect x="'+pos(segment.start)+'" y="'+(y+11)+'" width="'+Math.max(1,pos(segment.end+1)-pos(segment.start))+'" height="18" rx="3" fill="'+(colors[segment.kind]||colors.EXON)+'" stroke="#7890A4"><title>'+esc(title)+'</title></rect>';});out+='</g>';});
  out+='</svg><div class="locus-legend"><span><i style="background:#F6B6C8"></i>UTR5</span><span><i style="background:#A8D8C0"></i>Exon</span><span><i style="background:#AFC8F2"></i>UTR3</span>'+(variant?'<span><i style="background:#F29A9A"></i>'+esc(variant.type)+' overlay</span>':'')+'</div></div>';return out;
}
function fallbackLocus(gene,variant,source){const features=(gene.features||[]);if(!features.length)return '<div class="empty">No '+esc(source)+' transcript index is available and no overlap feature coordinates were retained.</div>';const starts=features.map(f=>Number(f.start)),ends=features.map(f=>Number(f.end));const data={symbol:gene.symbol,source:source,region:{start:Math.min(...starts,variant?.start||Infinity),end:Math.max(...ends,variant?.end||0)},transcripts:[{transcriptId:'overlap-features',transcriptName:'Annotation overlap fallback',strand:'.',start:Math.min(...starts),end:Math.max(...ends),segments:features.map(f=>({kind:String(f.label||'EXON').toUpperCase().includes('UTR')?String(f.label).toUpperCase():'EXON',start:Number(f.start),end:Number(f.end),length:Number(f.end)-Number(f.start)+1}))}]};return '<div class="fallback-note">Transcript index unavailable for '+esc(source)+'; showing overlap-feature fallback.</div>'+locusSvg(data,variant);}
function loadGeneLocus(gene,variant,source){const key=source+'|'+gene.id, path=window.__SVLINK_LOCUS_INDEX__?.[key];if(!path){$('#locusBody').innerHTML=fallbackLocus(gene,variant,source);return;}$('#locusBody').innerHTML='<div class="empty">Loading transcript coordinates…</div>';window.__SVLINK_LOCUS__=null;loadLocalScript(path).then(()=>{$('#locusBody').innerHTML=window.__SVLINK_LOCUS__?locusSvg(window.__SVLINK_LOCUS__,variant):fallbackLocus(gene,variant,source);}).catch(error=>{$('#locusBody').innerHTML='<div class="empty">'+esc(error.message||'Locus asset could not be loaded.')+'</div>';});}
function openGene(id,variant){
  const gene=geneForField(id);if(!gene)return;const resolution=resolveOpenTargetsGeneId(gene);
  const targetId=resolution.id;
  const targetUrl=targetId?'https://platform.opentargets.org/target/'+encodeURIComponent(targetId):'https://platform.opentargets.org/search?q='+encodeURIComponent(gene.symbol);$('#drawer').innerHTML='<div class="drawer-panel"><div class="drawer-head"><div><div class="label">Reference gene</div><h2>'+esc(gene.symbol)+'</h2></div><button class="close" onclick="closeDrawer()">Close</button></div><div class="card"><h3 class="section-title">UCSC-style gene / SV locus view</h3><div class="locus-controls"><label>Annotation source <select id="locusSource"><option value="GENCODE">GENCODE v50</option><option value="RefSeq">RefSeq RS2025_08</option></select></label></div><div id="locusBody"></div></div><div class="card"><h3 class="section-title">OpenTargets evidence</h3><p>Local gene data remains available offline. Request current evidence explicitly.</p><button class="close" id="loadOpenTargets">Load OpenTargets evidence</button><span id="openTargetsStatus" class="muted" style="margin-left:8px">Not loaded</span><div id="openTargetsBody"></div><p><a class="external-link" href="'+esc(targetUrl)+'" target="_blank" rel="noopener">Open full OpenTargets page ↗</a></p></div><div class="card"><h3 class="section-title">Linked variants</h3><p>'+fmt(gene.variantCount)+' SV(s): '+(gene.variants||[]).map(esc).join(', ')+'</p></div></div>';$('#drawer').style.display='flex';const selector=$('#locusSource');selector.onchange=()=>loadGeneLocus(gene,variant,selector.value);loadGeneLocus(gene,variant,'GENCODE');$('#loadOpenTargets').onclick=()=>loadOpenTargets(resolution);}
function bindDrawerLinks(variant){document.querySelectorAll('#drawer [data-gene]').forEach(el=>el.onclick=()=>openGene(el.dataset.gene,variant));document.querySelectorAll('#drawer [data-known]').forEach(el=>el.onclick=()=>openKnown(el.dataset.known));}
function closeDrawer(){$('#drawer').style.display='none';}
async function load(){const embedded=window.__SVLINK_DATA__;if(embedded){state.payload=embedded;init();render();return;}const files=['overview.json','variants.json','genes.json','known-svs.json','resources.json','manifest.json'];const vals=await Promise.all(files.map(f=>fetch(`data/${f}`).then(r=>r.json())));state.payload={overview:vals[0],variants:vals[1],genes:vals[2],knownSvs:vals[3],resources:vals[4],manifest:vals[5]};init();render();}
function init(){const types=Object.keys(state.payload.overview?.svTypeCounts||{});$('#type').innerHTML='<option value="all">All SV types</option>'+types.map(t=>`<option value="${esc(t)}">${esc(t)}</option>`).join('');const resources=[...new Set((state.payload.variants||[]).flatMap(v=>allFields(v).map(f=>f.field)))];$('#resource').innerHTML='<option value="all">All annotation fields</option>'+resources.map(t=>`<option value="${esc(t)}">${esc(t)}</option>`).join('');$('#variantPanel').style.display='none';$('#summaryTab').onclick=()=>{state.activeView='summary';$('#summaryTab').classList.add('active');$('#variantsTab').classList.remove('active');$('#variantPanel').style.display='none';$('#summaryPanel').style.display='block';render();};$('#variantsTab').onclick=()=>{state.activeView='variants';$('#variantsTab').classList.add('active');$('#summaryTab').classList.remove('active');$('#summaryPanel').style.display='none';$('#variantPanel').style.display='block';render();};document.querySelectorAll('[data-filter]').forEach(el=>el.oninput=e=>{state.filters[e.target.dataset.filter]=e.target.value;state.page=1;render();});$('#type').onchange=e=>{state.type=e.target.value;state.page=1;render();};$('#resource').onchange=e=>{state.resource=e.target.value;state.page=1;render();};$('#toggleUnannotated').onclick=()=>{state.hideUnannotated=!state.hideUnannotated;state.page=1;render();};$('#resetFilters').onclick=()=>{state.filters={};document.querySelectorAll('[data-filter]').forEach(el=>el.value='');state.type='all';state.resource='all';$('#type').value='all';$('#resource').value='all';state.page=1;render();};$('#pageSizeTop').onchange=e=>{state.pageSize=Number(e.target.value)||25;state.page=1;render();};$('#jumpPage').onchange=e=>{state.page=Math.max(1,Number(e.target.value)||1);render();};$('#jumpPage').onkeydown=e=>{if(e.key==='Enter'){state.page=Math.max(1,Number(e.target.value)||1);render();}};$('#jumpPage').onclick=e=>{state.page=Math.max(1,Number(e.target.value)||1);render();};$('#prev').onclick=()=>{state.page--;render();};$('#next').onclick=()=>{state.page++;render();};$('#drawer').onclick=e=>{if(e.target.id==='drawer')closeDrawer();};}
load().catch(e=>{$('#app').innerHTML=`<div class="card"><b>Report data could not be loaded.</b><p class="muted">${esc(e.message)}</p></div>`;});
'''

HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SVLINK result report</title><link rel="stylesheet" href="assets/report.css"></head><body><header><h1>Population SV analysis report</h1><p id="subtitle">Loading result manifest...</p></header><main class="wrap" id="app"><section class="grid"><div class="card"><div class="label">Structural variants</div><div class="metric" id="variantCount">—</div><div class="muted">Observed records in this dataset</div></div><div class="card"><div class="label">Genes overlapped</div><div class="metric" id="geneCount">—</div><div class="muted">Click through in the online explorer</div></div><div class="card"><div class="label">Known SV hits</div><div class="metric" id="knownSvCount">—</div><div class="muted">Local attributes remain available offline</div></div><div class="card"><div class="label">Annotation hits</div><div class="metric" id="annotationHitCount">—</div><div class="muted">Across configured resources</div></div></section><section class="charts"><div class="card"><h2 class="section-title">SV type distribution</h2><p class="section-note">Which structural variant classes dominate this dataset?</p><div id="typeChart"></div></div><div class="card"><h2 class="section-title">Contig distribution</h2><p class="section-note">Where are the calls located?</p><div id="chromChart"></div></div><div class="card"><h2 class="section-title">Length distribution</h2><p class="section-note">A quick view of event scale.</p><div id="lengthChart"></div></div><div class="card"><h2 class="section-title">Allele frequency</h2><p class="section-note">AF bins are derived from the input VCF when available.</p><div id="afChart"></div></div><div class="card"><h2 class="section-title">Carrier count</h2><p class="section-note">Useful for spotting private and recurrent events.</p><div id="carrierChart"></div></div><div class="card"><h2 class="section-title">Annotation coverage</h2><p class="section-note">Each field can be selected in the online result explorer.</p><div id="resourceChart"></div></div></section><section class="card"><h2 class="section-title">Variant explorer</h2><p class="section-note" id="variantCountLabel">Loading...</p><div class="toolbar"><input id="query" placeholder="Search ID, chromosome, gene, or annotation"><select id="type"></select><select id="resource"></select></div><div class="table-wrap"><table><thead><tr><th>Variant</th><th>Contig</th><th>Coordinates</th><th>Type</th><th>Length</th><th>AF</th><th>Carriers</th><th>Annotation fields</th></tr></thead><tbody id="variantRows"></tbody></table></div><div class="toolbar" style="justify-content:flex-end;margin-top:14px"><button class="close" id="prev">Previous</button><span class="muted" id="pageLabel">Page 1</span><button class="close" id="next">Next</button></div></section><div class="footer">Generated by SVLINK Web. Raw output, resource provenance, and the manifest are included in the downloaded task archive.</div></main><div id="drawer" class="drawer" style="display:none"></div><script>window.__SVLINK_DATA__=__SVLINK_EMBEDDED_DATA__;</script><script src="assets/report.js"></script></body></html>'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--vcf', required=True, type=Path)
    parser.add_argument('--annotation', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--selected-columns', default='')
    parser.add_argument('--resource-root', type=Path, default=None)
    parser.add_argument('--gencode-gtf', type=Path)
    parser.add_argument('--refseq-gtf', type=Path)
    parser.add_argument('--assembly', help='Explicitly confirmed task assembly; never inferred from a file name')
    parser.add_argument('--original-vcf', type=Path, help='Original cohort input when exporting a record subset')
    parser.add_argument('--preview-description', help='Display and preserve the precise subset scope')
    parser.add_argument('--resource-snapshot', action='append', default=[], metavar='LABEL=PATH')
    args = parser.parse_args()
    selected = [item for item in args.selected_columns.split(',') if item]
    payload = build_payload(args.task_id, args.vcf, args.annotation, selected)
    if args.assembly:
        payload['overview']['genomeBuild'] = args.assembly
        payload['manifest']['assembly'] = {'value': args.assembly, 'provenance': 'explicit_task_configuration'}
    if args.preview_description:
        payload['manifest']['analysisScope'] = {'status': 'preview', 'description': args.preview_description, 'recordCount': len(payload['variants'])}
    payload['manifest']['inputChecksums'] = []
    for path in (args.vcf, args.annotation, args.original_vcf):
        if path and path.is_file():
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
            payload['manifest']['inputChecksums'].append({'path': str(path), 'sha256': digest.hexdigest(), 'size': path.stat().st_size})
    for snapshot in args.resource_snapshot:
        label, separator, path = snapshot.partition('=')
        if not separator or not Path(path).is_file():
            parser.error('--resource-snapshot requires LABEL=an_existing_file')
        payload['resources'].append({'name': label, 'path': path, 'version': None, 'releaseLabel': Path(path).stem, 'provenanceStatus': 'local_configured_resource'})
    resource_root = args.resource_root or (Path(os.environ['SVLINK_RESOURCE_ROOT']) if os.environ.get('SVLINK_RESOURCE_ROOT') else None)
    def first_file(*candidates):
        return next((candidate for candidate in candidates if candidate and candidate.is_file()), None)
    gencode_gtf = first_file(
        args.gencode_gtf,
        Path(os.environ['SVLINK_GENCODE_GTF']) if os.environ.get('SVLINK_GENCODE_GTF') else None,
        resource_root / 'releases/2026-10-05/GRCh38/raw/gene/gencode/gencode.v50.primary_assembly.annotation.gtf.gz' if resource_root else None,
        resource_root / 'GRCh38/raw/gene/gencode/gencode.v50.primary_assembly.annotation.gtf.gz' if resource_root else None,
    )
    refseq_gtf = first_file(
        args.refseq_gtf,
        Path(os.environ['SVLINK_REFSEQ_GTF']) if os.environ.get('SVLINK_REFSEQ_GTF') else None,
        resource_root / 'releases/2026-10-05/GRCh38/raw/gene/refseq/GCF_000001405.40_GRCh38.p14_genomic.gtf.gz' if resource_root else None,
        resource_root / 'GRCh38/raw/gene/refseq/GCF_000001405.40_GRCh38.p14_genomic.gtf.gz' if resource_root else None,
    )
    locus_indexes = build_indexes({'GENCODE': gencode_gtf, 'RefSeq': refseq_gtf})
    payload['manifest']['locusInputs'] = {}
    for source, path in (('GENCODE', gencode_gtf), ('RefSeq', refseq_gtf)):
        if path and path.is_file():
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
            payload['manifest']['locusInputs'][source] = {'path': str(path), 'sha256': digest.hexdigest()}
    write_report(payload, args.output, locus_indexes)


if __name__ == '__main__':
    main()
