"""Attach evidence provenance without inventing missing reference coordinates."""

import collections
import gzip
import hashlib
import math
import json
import re
from pathlib import Path
from svlink_report_export.reference_attributes import source_attributes


KNOWN_SV_RESOURCES = {'gnomad', '1000g', 'hgsvc', 'dbvar', 'clinvar'}
INTERVAL_TYPES = {'DEL', 'DUP', 'INV', 'CNV'}


def frequency(value, provenance, allele_index=0):
    result = {'value': None, 'status': 'missing', 'provenance': provenance, 'raw': value}
    if value is None or str(value).strip() in ('', '.'):
        return result
    values = str(value).split(',')
    if allele_index >= len(values):
        result['status'] = 'allele_unavailable'
        return result
    try:
        number = float(values[allele_index])
        if not math.isfinite(number) or not 0 <= number <= 1:
            raise ValueError()
    except (ValueError, TypeError):
        result['status'] = 'invalid'
        return result
    return dict(result, value=number, status='reported')


def embedded_source(raw):
    parts=(raw or '').split(None,4)
    if len(parts)==5 and parts[1].isdigit() and parts[2].isdigit():
        return parts[:4],parts[4].split()
    return None,None


def is_ccre(prefix, source):
    return bool(prefix and len(source)==10 and re.fullmatch(r'EH38E\d+',source[3])
        and source[1].isdigit() and source[2].isdigit() and prefix[3]==source[3]
        and source[0].removeprefix('chr')==prefix[0].removeprefix('chr')
        and int(prefix[1])==int(source[1])+1 and int(prefix[2])==int(source[2]))


def is_embedded_vcf(prefix, source):
    return bool(prefix and len(source)>=8 and source[1].isdigit()
        and source[0].removeprefix('chr')==prefix[0].removeprefix('chr')
        and re.fullmatch(r'[ACGTNacgtn]+',source[3])
        and (source[4].startswith('<') or '[' in source[4] or ']' in source[4]
             or re.fullmatch(r'[ACGTNacgtn*,.]+',source[4])))


def sites_only_reference(raw):
    prefix,source=embedded_source(raw)
    if is_embedded_vcf(prefix,source) and len(source)>8:
        return '\t'.join(prefix+source[:8])
    return raw


def parse_reference(raw, record_id):
    """Recognize the exported interval + eight VCF fields, or GTF attributes."""
    if (raw or '').lstrip().startswith('{'):
        attrs=json.loads(raw)
        if not isinstance(attrs,dict):raise ValueError('Expected resource attribute object')
        return source_attributes(attrs),None
    prefix,source=embedded_source(raw)
    if is_ccre(prefix,source) and prefix[3]==record_id:
        attrs=dict(zip(('bedName','score','strand','thickStart','thickEnd','itemRgb','cCREClass'),source[3:]))
        return attrs,dict(chrom=prefix[0],start=int(prefix[1]),end=int(prefix[2]),type='REGULATORY',
            coordinateSystem='1-based-inclusive',provenance='embedded_reference_bed0',originalId=source[3])
    tokens = prefix+source[:8] if is_embedded_vcf(prefix,source) else []
    if len(tokens) == 12 and tokens[1].isdigit() and tokens[2].isdigit() and tokens[5].isdigit():
        chrom, pos, original_id, ref, alt, quality, filter_value, info_text = tokens[4:]
        # The duplicated VCF position is authoritative; BED prefix conventions can differ.
        if tokens[0].removeprefix('chr') == chrom.removeprefix('chr') and tokens[3] == record_id:
            info = {}
            for token in info_text.split(';'):
                key, separator, value = token.partition('=')
                if key and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.]*', key):
                    info[key] = value if separator else True
            start = int(pos)
            end_text = str(info.get('END', ''))
            end = int(end_text) if end_text.isdigit() else None
            if start < 1 or end is not None and end < start:
                return {}, None
            allele_match = re.search(r':ALT(\d+)$', record_id or '')
            allele_index = max(0, int(allele_match.group(1)) - 1) if allele_match else 0
            alts = alt.split(',')
            selected_alt = alts[allele_index] if allele_index < len(alts) else ''
            type_name = str(info.get('SVTYPE') or (selected_alt[1:-1] if selected_alt.startswith('<') and selected_alt.endswith('>') else 'UNKNOWN'))
            reference = {
                'chrom': chrom, 'start': start, 'end': end, 'coordinateSystem': '1-based-inclusive',
                'type': type_name.upper(), 'originalId': original_id, 'ref': ref, 'alt': selected_alt,
                'quality': None if quality == '.' else quality, 'filter': filter_value,
                'provenance': 'embedded_reference_vcf', 'alleleIndex': allele_index,
            }
            return info, reference
    attributes = {}
    for token in (raw or '').split(';'):
        match = re.fullmatch(r'\s*([A-Za-z_][A-Za-z0-9_.]*)\s+(?:"([^"]*)"|(\S+))\s*', token)
        if match:
            attributes[match.group(1)] = match.group(2) if match.group(2) is not None else match.group(3)
    return attributes, None


def overlap_evidence(variant, reference):
    result = {'bp': None, 'reciprocal': None, 'inputFraction': None, 'referenceFraction': None,
              'status': 'reference_coordinates_unavailable', 'coordinateSystem': '1-based-inclusive'}
    if not reference or reference.get('start') is None or reference.get('end') is None:
        return result
    if variant.get('type') not in INTERVAL_TYPES or reference.get('type') not in INTERVAL_TYPES:
        return dict(result, status='interval_metric_not_applicable')
    start, end = variant.get('start'), variant.get('end')
    if start is None or end is None or start < 1 or end < start:
        return dict(result, status='input_coordinates_invalid')
    if str(variant.get('chrom', '')).removeprefix('chr') != str(reference['chrom']).removeprefix('chr'):
        return dict(result, bp=0, reciprocal=0.0, inputFraction=0.0, referenceFraction=0.0, status='different_contig')
    bp = max(0, min(end, reference['end']) - max(start, reference['start']) + 1)
    input_fraction = bp / (end - start + 1)
    reference_fraction = bp / (reference['end'] - reference['start'] + 1)
    return dict(result, bp=bp, inputFraction=round(input_fraction, 6),
                referenceFraction=round(reference_fraction, 6),
                reciprocal=round(min(input_fraction, reference_fraction), 6), status='calculated')


def add_genotype_summary(variants, vcf_path):
    """Count GT evidence independently of reported INFO/AF; never replace AF."""
    path = Path(vcf_path)
    if not path.is_file():
        return
    by_row = {variant.get('row'): variant for variant in variants}
    opener = gzip.open if path.name.endswith(('.gz', '.bgz')) else open
    sample_count = 0
    with opener(path, 'rt', encoding='utf-8', errors='replace') as stream:
        for line_number, line in enumerate(stream, 1):
            if line.startswith('#CHROM'):
                sample_count = len(line.rstrip('\n').split('\t')[9:])
                continue
            variant = by_row.get(line_number)
            if variant is None or line.startswith('#'):
                continue
            fields = line.rstrip('\n').split('\t')
            format_keys = fields[8].split(':') if len(fields) > 8 else []
            gt_index = format_keys.index('GT') if 'GT' in format_keys else None
            summary = dict(sampleCount=sample_count, fullyCalledCount=0, partialCallCount=0,
                           missingCount=0, absentCount=max(0, sample_count - len(fields[9:])),
                           calledAlleleCount=0, altAlleleCount=0, carrierCount=0)
            for sample in fields[9:]:
                values = sample.split(':')
                genotype = values[gt_index] if gt_index is not None and gt_index < len(values) else '.'
                alleles = re.split(r'[/|]', genotype)
                called = [int(allele) for allele in alleles if allele.isdigit()]
                key = 'fullyCalledCount' if len(called) == len(alleles) else 'partialCallCount' if called else 'missingCount'
                summary[key] += 1
                summary['calledAlleleCount'] += len(called)
                summary['altAlleleCount'] += sum(allele > 0 for allele in called)
                summary['carrierCount'] += int(any(allele > 0 for allele in called))
            summary['status'] = 'GT_counted' if gt_index is not None else 'GT_unavailable'
            summary['provenance'] = 'Input VCF FORMAT/GT; partial calls contribute only observed alleles'
            summary['callRate'] = summary['fullyCalledCount'] / sample_count if sample_count else None
            summary['anyAltAlleleFrequency'] = (summary['altAlleleCount'] / summary['calledAlleleCount']) if summary['calledAlleleCount'] else None
            if not sample_count or not summary['calledAlleleCount']:
                summary['carrierCount'] = None
            variant['genotypeSummary'] = summary
            variant['carrierCount'] = summary['carrierCount']


def enrich_payload(payload):
    """Mutate and return a build_payload result; safe to call more than once."""
    variants = payload.get('variants', [])
    resource_hits = collections.Counter()
    resource_records = collections.defaultdict(set)
    resource_variants = collections.defaultdict(set)
    resource_types = collections.defaultdict(collections.Counter)
    resource_variant_types = collections.defaultdict(lambda: collections.defaultdict(set))
    af_status = collections.Counter()
    input_af_bins = collections.Counter()
    parsed_references = {}
    known_records, known_variants, known_hits = set(), set(), 0
    for ordinal, variant in enumerate(variants):
        raw_af = (variant.get('frequency') or {}).get('raw', variant.get('af'))
        variant['frequency'] = frequency(raw_af, 'Input VCF INFO/AF for first ALT allele; not inferred from carrier count')
        variant['af'] = variant['frequency']['value']
        af_status[variant['frequency']['status']] += 1
        af = variant['frequency']['value']
        variant['afBin'] = ('Missing' if variant['frequency']['status'] == 'missing' else 'Invalid/unavailable') if af is None else '<1%' if af < .01 else '1-5%' if af < .05 else '5-50%' if af < .5 else '>=50%'
        input_af_bins[variant['afBin']] += 1
        for hit in variant.get('annotations', []):
            hit['rawAttributes']=sites_only_reference(hit.get('rawAttributes',''))
            for field in hit.get('fields',[]):
                if field.get('field') in ('attributes','raw') and isinstance(field.get('value'),str):
                    field['value']=sites_only_reference(field['value'])
            resource = str(hit.get('resource') or 'annotation')
            record_id = str(hit.get('recordId') or '')
            parse_key = (resource, record_id, hit.get('rawAttributes', ''))
            if parse_key not in parsed_references:
                parsed_references[parse_key] = parse_reference(parse_key[2], record_id)
            attributes, reference = parsed_references[parse_key]
            hit['parsedAttributes'] = attributes
            hit['inputCoordinates'] = {key: variant.get(key) for key in ('chrom', 'start', 'end', 'type')}
            # Explicit source coordinates, if present, must declare their convention.
            if reference is None and (hit.get('referenceCoordinates') or {}).get('coordinateSystem') == '1-based-inclusive':
                reference = dict(hit['referenceCoordinates'], type=hit.get('referenceType', 'UNKNOWN'))
            hit['referenceCoordinates'] = {key: reference.get(key) for key in ('chrom', 'start', 'end', 'coordinateSystem', 'provenance')} if reference else None
            hit['referenceType'] = reference.get('type') if reference else None
            hit['referenceRecord'] = reference
            hit['coordinateStatus'] = 'reference_reported' if reference else 'reference_unavailable'
            for key in ('chrom', 'start', 'end', 'type'):
                hit[key] = reference.get(key) if reference else None
            hit['overlap'] = overlap_evidence(variant, reference)
            hit['typeMatch'] = variant.get('type') == reference.get('type') if reference and reference.get('type') != 'UNKNOWN' else None
            hit['matchInterpretation'] = 'Annotation overlap; does not establish equivalent alleles or clinical causality'
            hit['frequency'] = frequency(attributes.get('AF'), 'Reference record INFO/AF', reference.get('alleleIndex', 0) if reference else 0)
            resource_hits[resource] += 1
            resource_records[resource].add(record_id)
            resource_variants[resource].add(ordinal)
            resource_types[resource][variant.get('type', 'UNKNOWN')] += 1
            resource_variant_types[resource][variant.get('type', 'UNKNOWN')].add(ordinal)
            if resource.lower() in KNOWN_SV_RESOURCES:
                known_hits += 1
                known_records.add((resource, record_id))
                known_variants.add(ordinal)
    overview = payload.setdefault('overview', {})
    overview.update(annotationHitCount=sum(resource_hits.values()), annotatedVariantCount=sum(bool(v.get('annotations')) for v in variants),
                    knownSvCount=len(known_records), knownSvHitCount=known_hits, knownSvUniqueRecordCount=len(known_records),
                    knownSvOverlappingVariantCount=len(known_variants), alleleFrequencyStatusCounts=dict(af_status),
                    alleleFrequencyBins=dict(input_af_bins), resourceTypeCounts={k: dict(v) for k, v in resource_types.items()},
                    resourceVariantTypeCounts={name: {type_name: len(rows) for type_name, rows in types.items()}
                                               for name, types in resource_variant_types.items()},
                    resourceCoverage=[{'resource': name, 'hitCount': resource_hits[name], 'uniqueRecordCount': len(resource_records[name]),
                                       'overlappingVariantCount': len(resource_variants[name])} for name in sorted(resource_hits)])
    overview['countDefinitions'] = {'annotationHitCount': 'Annotation hit rows; repeated references are retained',
                                  'knownSvCount': 'Distinct (resource, record ID) references, not matched input variants',
                                  'annotatedVariantCount': 'Input records with one or more annotation hits',
                                  'resourceTypeCounts': 'Annotation hit rows grouped by input SV type',
                                  'resourceVariantTypeCounts': 'Distinct input record ordinals per resource and input SV type; each input counts once per resource'}
    resources = payload.setdefault('resources', [])
    present = {str(item.get('name', '')).lower() for item in resources}
    for name in sorted(resource_hits):
        if name.lower() not in present:
            resources.append({'name': name, 'version': None, 'path': None, 'sha256': None,
                              'provenanceStatus': 'source_metadata_unavailable'})
    for item in resources:
        item.setdefault('version', None)
        path = Path(item['path']) if item.get('path') else None
        if path and path.is_file() and not item.get('sha256'):
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            item['sha256'] = digest.hexdigest()
            item['provenanceStatus'] = 'local_file_verified'
    source_vcf = payload.get('manifest', {}).get('sourceVcf')
    if source_vcf:
        add_genotype_summary(variants, source_vcf)
    for variant in variants:
        summary = variant.get('genotypeSummary')
        if summary:
            variant['carrierCount'] = summary.get('carrierCount') if summary.get('sampleCount') and summary.get('calledAlleleCount') else None
        elif overview.get('sampleCount') == 0:
            variant['carrierCount'] = None
    overview['carrierBins'] = dict(collections.Counter('Not calculable' if variant.get('carrierCount') is None else str(variant['carrierCount']) for variant in variants))
    overview['countDefinitions']['carrierBins'] = 'Observed GT carriers; zero requires called alleles, absent GT is Not calculable'
    payload.setdefault('manifest', {})['evidenceSchemaVersion'] = 1
    return payload
