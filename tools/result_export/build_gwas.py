#!/usr/bin/env python3
"""Create a reproducible population-SV filtering report without pretending to run a GWAS engine."""
import argparse
import concurrent.futures
import gzip
import json
import math
import multiprocessing
import shutil
import re
import time
from pathlib import Path
from .build_report import build_payload, write_report


def number(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_info(text):
    values = {}
    for token in text.split(';'):
        if '=' in token:
            key, value = token.split('=', 1)
            values[key] = value
    return values


def filter_vcf(source, target, args):
    total = retained = 0
    reasons = {}
    opener = gzip.open if source.name.endswith(('.gz', '.bgz')) else open
    with opener(source, 'rt', encoding='utf-8', errors='replace') as reader, target.open('w', encoding='utf-8') as writer:
        for line in reader:
            if line.startswith('#'):
                writer.write(line)
                continue
            fields = line.rstrip('\n').split('\t')
            if len(fields) < 8:
                continue
            total += 1
            info = parse_info(fields[7])
            start = number(fields[1], 0)
            end = number(info.get('END'), start)
            length = max(1, end - start + 1)
            reasons_for_variant = []
            if args.min_sv_length is not None and length < args.min_sv_length:
                reasons_for_variant.append('below_min_sv_length')
            if args.max_sv_length is not None and length > args.max_sv_length:
                reasons_for_variant.append('above_max_sv_length')
            if args.min_af is not None:
                af = number(info.get('AF'))
                if af is not None and af < args.min_af:
                    reasons_for_variant.append('below_min_af')
            if args.max_af is not None:
                af = number(info.get('AF'))
                if af is not None and af > args.max_af:
                    reasons_for_variant.append('above_max_af')
            if args.min_qual is not None:
                qual = number(fields[5])
                if qual is not None and qual < args.min_qual:
                    reasons_for_variant.append('below_min_qual')
            if args.pass_only and fields[6] not in ('PASS', '.'):
                reasons_for_variant.append('caller_filter_not_pass')
            if args.sv_types and info.get('SVTYPE', '').upper() not in args.sv_types:
                reasons_for_variant.append('sv_type_not_selected')
            if args.contigs and fields[0] not in args.contigs:
                reasons_for_variant.append('contig_not_selected')
            format_keys = fields[8].split(':') if len(fields) > 8 else []
            gq_index = format_keys.index('GQ') if 'GQ' in format_keys else -1
            dp_index = format_keys.index('DP') if 'DP' in format_keys else -1
            ad_index = format_keys.index('AD') if 'AD' in format_keys else -1
            genotype_values = []
            for sample in fields[9:]:
                values = sample.split(':')
                gt = values[0] if values else './.'
                item = {'gt': gt, 'missing': gt in ('./.', '.|.', '.', ''), 'gq': number(values[gq_index]) if gq_index >= 0 and len(values) > gq_index else None, 'dp': number(values[dp_index]) if dp_index >= 0 and len(values) > dp_index else None, 'balance': None}
                if ad_index >= 0 and len(values) > ad_index and ',' in values[ad_index]:
                    depths = [number(x) for x in values[ad_index].split(',')]
                    total_depth = sum(x for x in depths if x is not None)
                    if len(depths) >= 2 and total_depth > 0:
                        item['balance'] = depths[1] / total_depth
                genotype_values.append(item)
            if genotype_values:
                missing_rate = sum(1 for item in genotype_values if item['missing']) / len(genotype_values)
                if args.max_missing_rate is not None and missing_rate > args.max_missing_rate:
                    reasons_for_variant.append('missing_genotype_rate_above_limit')
                gq_values = [item['gq'] for item in genotype_values if item['gq'] is not None]
                minimum_gq = max(value for value in (args.min_gq, args.min_genotype_quality) if value is not None) if any(value is not None for value in (args.min_gq, args.min_genotype_quality)) else None
                if minimum_gq is not None and gq_values and min(gq_values) < minimum_gq:
                    reasons_for_variant.append('genotype_gq_below_limit')
                dp_values = [item['dp'] for item in genotype_values if item['dp'] is not None]
                if args.min_dp is not None and dp_values and min(dp_values) < args.min_dp:
                    reasons_for_variant.append('genotype_dp_below_limit')
                balance_values = [item['balance'] for item in genotype_values if item['balance'] is not None and not item['missing'] and ('1' in item['gt'] or '2' in item['gt'])]
                if args.min_allele_balance is not None and balance_values and min(balance_values) < args.min_allele_balance:
                    reasons_for_variant.append('allele_balance_below_limit')
                if args.max_allele_balance_deviation is not None and balance_values and max(abs(balance - 0.5) for balance in balance_values) > args.max_allele_balance_deviation:
                    reasons_for_variant.append('allele_balance_deviation_above_limit')
                carriers = sum(1 for sample in fields[9:] if '1' in sample.split(':', 1)[0] or '2' in sample.split(':', 1)[0])
                if args.require_alt_allele and carriers == 0:
                    reasons_for_variant.append('no_alternate_allele_carrier')
                if args.min_carriers is not None and carriers < args.min_carriers:
                    reasons_for_variant.append('carrier_count_below_limit')
                if args.max_carriers is not None and carriers > args.max_carriers:
                    reasons_for_variant.append('carrier_count_above_limit')
            if reasons_for_variant:
                for reason in reasons_for_variant:
                    reasons[reason] = reasons.get(reason, 0) + 1
            else:
                retained += 1
                writer.write(line)
    return total, retained, reasons


def find_denovo_candidates(vcf_path, pedigree_path):
    if not pedigree_path:
        return []
    pedigree = []
    with Path(pedigree_path).open('r', encoding='utf-8', errors='replace') as stream:
        for line in stream:
            if line.strip() and not line.startswith('#'):
                fields = re.split(r'\s+', line.strip())
                if len(fields) >= 4:
                    pedigree.append({'iid': fields[1], 'father': fields[2], 'mother': fields[3]})
    if not pedigree:
        return []
    samples = []
    candidates = []
    opener = gzip.open if str(vcf_path).endswith(('.gz', '.bgz')) else open
    with opener(vcf_path, 'rt', encoding='utf-8', errors='replace') as stream:
        for line in stream:
            if line.startswith('#CHROM'):
                samples = line.rstrip('\n').split('\t')[9:]
                break
        for line in stream:
            if not line.strip() or line.startswith('#'):
                continue
            fields = line.rstrip('\n').split('\t')
            if len(fields) < 10:
                continue
            sample_values = {samples[index]: fields[9 + index].split(':', 1)[0] for index in range(min(len(samples), len(fields) - 9))}
            for family in pedigree:
                child_gt = sample_values.get(family['iid'], './.')
                father_gt = sample_values.get(family['father'], './.')
                mother_gt = sample_values.get(family['mother'], './.')
                child_alt = '1' in child_gt or '2' in child_gt
                parents_ref = father_gt in ('0/0', '0|0', '.') and mother_gt in ('0/0', '0|0', '.')
                if child_alt and parents_ref:
                    candidates.append({'id': fields[2], 'chrom': fields[0], 'start': int(float(fields[1])), 'child': family['iid'], 'father': family['father'], 'mother': family['mother'], 'evidence': 'child alternate; both parents reference'})
    return candidates


def parse_pedigree(path, phenotype_column, phenotype_type):
    if not path:
        raise ValueError('Association scan requires a PED/FAM file.')
    if phenotype_column < 1:
        raise ValueError('Phenotype column is 1-based and must be at least 1.')
    phenotypes = {}
    families = []
    with Path(path).open('r', encoding='utf-8', errors='replace') as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            fields = re.split(r'\s+', line.strip())
            if len(fields) < max(4, phenotype_column):
                raise ValueError(f'PED line {line_number} has no phenotype column {phenotype_column}.')
            iid = fields[1] if len(fields) > 1 else fields[0]
            raw = fields[phenotype_column - 1]
            if raw in ('', '.', 'NA', 'na', '-9'):
                continue
            if phenotype_type == 'quantitative':
                try:
                    phenotypes[iid] = float(raw)
                except ValueError as error:
                    raise ValueError(f'Phenotype value {raw!r} on PED line {line_number} is not numeric.') from error
            else:
                phenotypes[iid] = str(raw)
            if len(fields) >= 4:
                families.append({'iid': iid, 'father': fields[2], 'mother': fields[3]})
    if len(phenotypes) < 2:
        raise ValueError('At least two non-missing phenotype records are required for association scan.')
    if phenotype_type == 'binary' and len(set(phenotypes.values())) != 2:
        raise ValueError('Binary phenotype must contain exactly two observed classes.')
    if phenotype_type == 'multiclass' and len(set(phenotypes.values())) < 2:
        raise ValueError('Multiclass phenotype must contain at least two observed classes.')
    return phenotypes, families


def gammaincc(a, x):
    """Regularized upper incomplete gamma, sufficient for chi-square tails."""
    if x <= 0:
        return 1.0
    if x < a + 1.0:
        term = 1.0 / a
        total = term
        for index in range(1, 200):
            term *= x / (a + index)
            total += term
            if abs(term) < abs(total) * 1e-12:
                break
        return max(0.0, min(1.0, 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a))))
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / max(b, tiny)
    h = d
    for index in range(1, 200):
        an = -index * (index - a)
        b += 2.0
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return max(0.0, min(1.0, math.exp(-x + a * math.log(x) - math.lgamma(a)) * h))


def association_statistic(genotypes, phenotype_values, phenotype_type):
    pairs = [(int(gt), value) for gt, value in zip(genotypes, phenotype_values) if value is not None]
    if len(pairs) < 2:
        return None
    groups = [gt for gt, _ in pairs]
    values = [value for _, value in pairs]
    if phenotype_type == 'quantitative':
        numeric = [float(value) for value in values]
        mean_x = sum(groups) / len(groups)
        mean_y = sum(numeric) / len(numeric)
        covariance = sum((x - mean_x) * (y - mean_y) for x, y in zip(groups, numeric))
        ss_x = sum((x - mean_x) ** 2 for x in groups)
        ss_y = sum((y - mean_y) ** 2 for y in numeric)
        if ss_x <= 0 or ss_y <= 0:
            return None
        r = max(-0.999999999, min(0.999999999, covariance / math.sqrt(ss_x * ss_y)))
        statistic = (r * r) * max(1, len(pairs) - 2) / (1.0 - r * r)
        p_value = math.erfc(math.sqrt(max(0.0, statistic) / 2.0))
        return {'statistic': statistic, 'pValue': p_value, 'effect': r, 'n': len(pairs)}

    classes = sorted(set(values), key=str)
    observed = [[0 for _ in range(2)] for _ in classes]
    for gt, value in pairs:
        observed[classes.index(value)][1 if gt else 0] += 1
    row_totals = [sum(row) for row in observed]
    col_totals = [sum(observed[row][col] for row in range(len(classes))) for col in range(2)]
    total = sum(row_totals)
    chi_square = 0.0
    for row in range(len(classes)):
        for col in range(2):
            expected = row_totals[row] * col_totals[col] / total if total else 0
            if expected > 0:
                chi_square += (observed[row][col] - expected) ** 2 / expected
    degrees = max(1, (len(classes) - 1))
    return {'statistic': chi_square, 'pValue': gammaincc(degrees / 2.0, chi_square / 2.0), 'effect': None, 'n': total}


def association_chunk_worker(payload):
    records, phenotype_type = payload
    output = []
    for record in records:
        statistic = association_statistic(record[3], record[4], phenotype_type)
        if statistic:
            output.append({'id': record[0], 'chrom': record[1], 'start': record[2], **statistic})
    return output


def association_scan(vcf_path, phenotype_map, phenotype_type, threads):
    samples = []
    records = []
    opener = gzip.open if vcf_path.name.endswith(('.gz', '.bgz')) else open
    with opener(vcf_path, 'rt', encoding='utf-8', errors='replace') as stream:
        for line in stream:
            if line.startswith('#CHROM'):
                samples = line.rstrip('\n').split('\t')[9:]
                continue
            if not line.strip() or line.startswith('#'):
                continue
            fields = line.rstrip('\n').split('\t')
            if len(fields) < 10:
                continue
            phenotype_indices = [(index, phenotype_map.get(sample)) for index, sample in enumerate(samples)]
            genotype = [1 if '1' in fields[9 + index].split(':', 1)[0] or '2' in fields[9 + index].split(':', 1)[0] else 0 for index, value in phenotype_indices if value is not None]
            values = [value for _, value in phenotype_indices if value is not None]
            if not values or not any(genotype):
                continue
            records.append((fields[2], fields[0], int(float(fields[1])), genotype, values))

    chunks = [records[index:index + 512] for index in range(0, len(records), 512)]
    results = []
    if threads > 1 and len(chunks) > 1:
        try:
            context = multiprocessing.get_context('fork')
            with concurrent.futures.ProcessPoolExecutor(max_workers=threads, mp_context=context) as executor:
                for chunk_result in executor.map(association_chunk_worker, ((chunk, phenotype_type) for chunk in chunks), chunksize=1):
                    results.extend(chunk_result)
        except (ValueError, RuntimeError):
            with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as executor:
                for chunk_result in executor.map(association_chunk_worker, ((chunk, phenotype_type) for chunk in chunks), chunksize=1):
                    results.extend(chunk_result)
    else:
        results = association_chunk_worker((records, phenotype_type))
    results.sort(key=lambda item: item['pValue'])
    m = len(results)
    previous = 1.0
    for index in range(m - 1, -1, -1):
        q_value = min(previous, results[index]['pValue'] * m / max(1, index + 1))
        results[index]['fdr'] = q_value
        previous = q_value
    significant = [item for item in results if item['pValue'] <= 5e-8]
    qq = []
    for index, item in enumerate(results[:5000], 1):
        expected = -math.log10((index - 0.5) / max(1, len(results)))
        observed = -math.log10(max(item['pValue'], 1e-300))
        qq.append({'expected': expected, 'observed': observed})
    return {'testedVariants': len(results), 'significantVariants': significant[:500], 'qq': qq, 'results': results[:5000]}


def main():
    started_at = time.perf_counter()
    parser = argparse.ArgumentParser()
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--vcf', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--pedigree')
    parser.add_argument('--association', action='store_true')
    parser.add_argument('--phenotype-column', type=int)
    parser.add_argument('--phenotype-type', choices=('binary', 'multiclass', 'quantitative'))
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--min-sv-length', type=int)
    parser.add_argument('--max-sv-length', type=int)
    parser.add_argument('--min-gq', type=float)
    parser.add_argument('--min-genotype-quality', type=float)
    parser.add_argument('--min-dp', type=float)
    parser.add_argument('--min-af', type=float)
    parser.add_argument('--max-af', type=float)
    parser.add_argument('--min-qual', type=float)
    parser.add_argument('--min-carriers', type=int)
    parser.add_argument('--max-carriers', type=int)
    parser.add_argument('--max-missing-rate', type=float)
    parser.add_argument('--min-allele-balance', type=float)
    parser.add_argument('--max-allele-balance-deviation', type=float)
    parser.add_argument('--require-alt-allele', action='store_true')
    parser.add_argument('--pass-only', action='store_true')
    parser.add_argument('--sv-types', nargs='*', default=[])
    parser.add_argument('--contigs', nargs='*', default=[])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    filtered = args.output.parent / 'filtered.vcf'
    total, retained, reasons = filter_vcf(args.vcf, filtered, args)
    payload = build_payload(args.task_id, filtered, None)
    payload['overview']['datasetType'] = 'GWAS_FILTERED_SV'
    payload['overview']['filtering'] = {
        'inputVariants': total, 'retainedVariants': retained,
        'removedVariants': total - retained, 'reasons': reasons,
        'parameters': {key: value for key, value in vars(args).items() if key.startswith(('min_', 'max_')) and value is not None}
            | {key: value for key, value in vars(args).items() if key in ('pass_only', 'require_alt_allele') and value},
    }
    association = None
    if args.association:
        if not args.pedigree or args.phenotype_column is None or not args.phenotype_type:
            raise ValueError('Association scan requires --pedigree, --phenotype-column and --phenotype-type.')
        phenotype_map, _ = parse_pedigree(args.pedigree, args.phenotype_column, args.phenotype_type)
        association = association_scan(filtered, phenotype_map, args.phenotype_type, args.threads)
    denovo = find_denovo_candidates(filtered, args.pedigree) if args.pedigree else []
    payload['gwas'] = {
        'status': 'ASSOCIATION_READY' if association else 'FILTERED_DATASET_READY',
        'associationEngine': 'SVLINK-Web standard-library association scan' if association else 'Not configured',
        'message': 'Association statistics were calculated with a lightweight genotype-level scan.' if association else 'The filtered population SV dataset is ready. Configure an association runner to calculate p-values.',
        'pedigreeProvided': bool(args.pedigree),
        'associationRequested': bool(args.association),
        'phenotypeColumn': args.phenotype_column,
        'phenotypeType': args.phenotype_type,
        'threads': max(1, args.threads),
        'deNovoStatus': 'CANDIDATES_AVAILABLE' if denovo else ('NO_CANDIDATES' if args.pedigree else 'PEDIGREE_REQUIRED'),
        'deNovoCandidates': denovo,
        'testedVariants': association['testedVariants'] if association else 0,
        'qq': association['qq'] if association else [],
        'significantVariants': association['significantVariants'] if association else [],
    }
    payload['gwas']['performance'] = {
        'runtimeSeconds': round(time.perf_counter() - started_at, 3),
        'workers': max(1, args.threads),
        'parallelBackend': 'ProcessPoolExecutor' if args.association and args.threads > 1 else 'single-process',
    }
    write_report(payload, args.output)
    (args.output / 'data' / 'gwas.json').write_text(json.dumps(payload['gwas'], indent=2), encoding='utf-8')
    (args.output / 'data' / 'filtering.json').write_text(json.dumps(payload['overview']['filtering'], indent=2), encoding='utf-8')
    final_filtered = args.output.parent / 'filtered.vcf'
    if filtered != final_filtered:
        shutil.copyfile(filtered, final_filtered)


if __name__ == '__main__':
    main()
