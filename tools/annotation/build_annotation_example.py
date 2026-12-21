#!/usr/bin/env python3
"""Build a fixed, reproducible sites-only GRCh38 example from a cohort VCF."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import random
import re


INFO = {
    'SVTYPE': ('1', 'String', 'Structural variant type'),
    'SVLEN': ('.', 'Integer', 'Structural variant length'),
    'END': ('1', 'Integer', 'End position'),
    'CHR2': ('1', 'String', 'Second chromosome'),
    'CIPOS': ('2', 'Integer', 'Confidence interval around POS'),
    'CIEND': ('2', 'Integer', 'Confidence interval around END'),
    'STRANDS': ('.', 'String', 'Breakpoint orientations'),
}


def build(source, output, count=2000, seed=20261108):
    if count < 1:
        raise ValueError('count must be positive')
    rng = random.Random(seed)
    selected, contigs, total = [], {}, 0
    opener = gzip.open if source.suffix == '.gz' else open
    with opener(source, 'rt') as stream:
        for line in stream:
            if line.startswith('##contig='):
                match = re.search(r'ID=([^,>]+),length=(\d+)', line)
                if match:
                    contigs[match[1]] = int(match[2])
            if line.startswith('#') or not line.strip():
                continue
            row = line.rstrip('\r\n').split('\t', 8)[:8]
            if len(row) != 8 or int(row[1]) < 1:
                raise ValueError('Invalid VCF record {}'.format(total + 1))
            # Only coordinate/type evidence: remove cohort AF, support vectors and genotypes.
            row[7] = ';'.join(item for item in row[7].split(';') if item.split('=', 1)[0] in INFO) or '.'
            total += 1
            item = (total, row)
            if len(selected) < count:
                selected.append(item)
            else:
                position = rng.randrange(total)
                if position < count:
                    selected[position] = item
    if total < count:
        raise ValueError('Source contains fewer than {} records'.format(count))
    if contigs.get('1', contigs.get('chr1')) != 248956422:
        raise ValueError('Expected GRCh38 chromosome 1 length in source header')
    selected.sort(key=lambda item: item[0])
    used = {row[0] for _, row in selected}
    if used - contigs.keys():
        raise ValueError('Selected contigs missing from source dictionary')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('w', newline='\n') as stream:
        stream.write('##fileformat=VCFv4.2\n##reference=GRCh38\n##source=SVLink-fixed-CN405-example\n')
        for contig, length in contigs.items():
            if contig in used:
                stream.write('##contig=<ID={},length={}>\n'.format(contig, length))
        for key, (number, kind, description) in INFO.items():
            stream.write('##INFO=<ID={},Number={},Type={},Description="{}">\n'.format(key, number, kind, description))
        for alt in sorted({row[4][1:-1] for _, row in selected if row[4].startswith('<') and row[4].endswith('>')}):
            stream.write('##ALT=<ID={},Description="Structural variant">\n'.format(alt))
        stream.write('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n')
        for _, row in selected:
            stream.write('\t'.join(row) + '\n')
    types = Counter(dict(item.split('=', 1) for item in row[7].split(';') if '=' in item).get('SVTYPE', 'UNKNOWN') for _, row in selected)
    return dict(assembly='GRCh38', source='CN405', sourceRecords=total, records=count,
                seed=seed, method='uniform reservoir sampling without replacement; original source order',
                genotypeColumnsIncluded=False, retainedInfoFields=list(INFO),
                svTypes=dict(sorted(types.items())), contigs=len(used),
                sha256=hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--count', type=int, default=2000)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--manifest', type=Path)
    args = parser.parse_args()
    result = build(args.input, args.output, args.count, args.seed)
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
