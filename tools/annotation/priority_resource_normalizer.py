#!/usr/bin/env python3
"""Strict adapters for ClinGen, ClinVar and explicitly configured enhancers."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import re

from normalize_annotation_resource import info_map


def emit(out, chrom, start, end, record_id, attrs):
    if start < 1 or end < start or not chrom:
        raise ValueError('Invalid normalized coordinate')
    out.write('{}\t{}\t{}\t{}\t{}\n'.format(chrom, start, end, record_id,
              json.dumps(attrs, ensure_ascii=True, separators=(',', ':'))))


def normalize_clingen(source, output):
    header = None
    count = skipped = 0
    with Path(source).open() as inp, Path(output).open('w') as out, Path(str(output) + '.unmapped.tsv').open('w') as unmapped:
        for line_number, line in enumerate(inp, 1):
            if line.startswith('#'):
                candidate = line.lstrip('#').rstrip('\r\n').split('\t')
                if 'Genomic Location' in candidate:
                    header = candidate
                continue
            if not line.strip():
                continue
            if header is None:
                raise ValueError('ClinGen Genomic Location header absent')
            fields = line.rstrip('\r\n').split('\t')
            if len(fields) != len(header):
                raise ValueError('ClinGen row does not match its header at line {}: expected {} columns, got {}'.format(line_number,len(header),len(fields)))
            attrs = dict(zip(header, fields))
            match = re.fullmatch(r'(chr[^:]+):(\d+)-(\d+)', attrs['Genomic Location'])
            if not match:
                unmapped.write(line)
                skipped += 1
                continue
            identifier = attrs.get('ISCA ID') or attrs.get('Gene ID') or attrs.get('Gene Symbol')
            if not identifier:
                raise ValueError('ClinGen identifier missing')
            chrom, start, end = match.groups()
            attrs.update(source='ClinGen', assembly='GRCh38', coordinateSystem='1-based-inclusive')
            emit(out, chrom, int(start), int(end), identifier, attrs)
            count += 1
    print('[ClinGen] records={} unmapped={}'.format(count, skipped), flush=True)
    if not count:
        raise ValueError('No coordinate-bearing ClinGen rows')


def normalize_clinvar(source, output, source_name='ClinVar'):
    count = skipped = 0
    opener = gzip.open if str(source).endswith('.gz') else open
    with opener(str(source), 'rt') as inp, Path(output).open('w') as out:
        for line_number, line in enumerate(inp, 1):
            if line.startswith('#') or not line.strip():
                continue
            fields = line.rstrip('\r\n').split('\t')
            if len(fields) < 8:
                raise ValueError('Malformed VCF line ' + str(line_number))
            chrom, position, identifier, ref, alts, qual, filt, info = fields[:8]
            pos = int(position)
            attrs = info_map(info)
            for allele_index, alt in enumerate(alts.split(','), 1):
                if alt in ('.', '*', '<NON_REF>', '<*>'):
                    skipped += 1
                    continue
                symbolic = alt.startswith('<') or '[' in alt or ']' in alt
                def allele_value(key):
                    values = attrs.get(key, '').split(',')
                    return values[allele_index - 1] if len(values) > 1 else values[0]
                try:
                    length = abs(int(allele_value('SVLEN')))
                except ValueError:
                    length = abs(len(ref) - len(alt)) if not symbolic else None
                explicit_end = allele_value('END')
                if not symbolic and (length is None or length < 50):
                    skipped += 1
                    continue
                kind = allele_value('SVTYPE') or (alt.strip('<>').split(':')[0] if symbolic else 'DEL' if len(ref) > len(alt) else 'INS')
                kind = kind.upper().split(':')[0]
                if '[' in alt or ']' in alt:
                    kind = 'BND'
                if kind in ('INS', 'BND', 'TRA'):
                    end = pos
                elif explicit_end.isdigit():
                    end = int(explicit_end)
                elif not symbolic:
                    end = pos + len(ref) - 1
                elif length:
                    end = pos + length - 1
                else:
                    raise ValueError('No reference span for symbolic allele ' + identifier)
                rid = (identifier if identifier != '.' else 'line_' + str(line_number)) + ':ALT' + str(allele_index)
                evidence = dict(attrs, source=source_name, SVTYPE=kind, REF=ref, ALT=alt,
                                QUAL=qual, FILTER=filt, originalRecord='\t'.join(fields[:8]), altIndex=allele_index,
                                queryRule='reference-anchor' if kind in ('INS', 'BND', 'TRA') else 'reference-interval')
                emit(out, chrom, pos, end, rid, evidence)
                count += 1
    print('[{}] structural alleles={} excluded small alleles={}'.format(source_name, count, skipped), flush=True)
    if not count:
        raise ValueError('No structural alleles; refusing empty ECC')


def normalize_bed(source, output):
    count = 0
    opener = gzip.open if str(source).endswith('.gz') else open
    with opener(str(source), 'rt') as inp, Path(output).open('w') as out:
        for line_number, line in enumerate(inp, 1):
            if not line.strip() or line.startswith(('#', 'track', 'browser')):
                continue
            fields = line.rstrip('\r\n').split('\t')
            if len(fields) < 3:
                raise ValueError('Malformed BED row ' + str(line_number))
            record_id = fields[3] if len(fields) > 3 and fields[3] != '.' else 'line_' + str(line_number)
            emit(out, fields[0], int(fields[1]) + 1, int(fields[2]), record_id,
                 dict(originalRecord=line.rstrip('\r\n'), sourceCoordinateSystem='0-based-half-open'))
            count += 1
    if not count:
        raise ValueError('Empty BED; refusing empty ECC')
    print('[BED] records={}'.format(count), flush=True)


def enhancer_bed(source, output, coordinate_system):
    count = 0
    with Path(source).open() as inp, Path(output).open('w') as out, Path(str(output) + '.attributes.jsonl').open('w') as evidence:
        reader = csv.DictReader(inp, delimiter='\t')
        if not {'chrom', 'start', 'end', 'eid', 'tissue'} <= set(reader.fieldnames or []):
            raise ValueError('EnhancerDB columns are absent')
        for row in reader:
            count += 1
            start, end = int(row['start']), int(row['end'])
            if coordinate_system == 'inclusive1':
                start -= 1
            if start < 0 or end <= start:
                raise ValueError('Invalid enhancer source interval')
            key = 'enhancer_row_' + str(count)
            out.write('{}\t{}\t{}\t{}\n'.format(row['chrom'], start, end, key))
            evidence.write(json.dumps(dict(row, key=key, sourceAssembly='hg19',
                                          sourceCoordinateSystem=coordinate_system)) + '\n')
    if not count:
        raise ValueError('Empty enhancer resource')


def enhancer_lifted(source_bed, lifted_bed, output):
    attrs = {}
    with Path(str(source_bed) + '.attributes.jsonl').open() as stream:
        for line in stream:
            row = json.loads(line)
            attrs[row['key']] = row
    count = 0
    with Path(lifted_bed).open() as inp, Path(output).open('w') as out:
        for line in inp:
            chrom, start, end, key = line.rstrip('\n').split('\t')[:4]
            original = attrs[key]
            original.update(targetAssembly='GRCh38', projection='UCSC_liftOver',
                            targetCoordinateSystem='1-based-inclusive')
            emit(out, chrom, int(start) + 1, int(end), original['eid'] + ':' + key, original)
            count += 1
    if not count:
        raise ValueError('No enhancers mapped to GRCh38')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=['clingen', 'clinvar', 'vcf', 'bed', 'enhancer-bed', 'enhancer-lifted'])
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--coordinate-system', choices=['bed0', 'inclusive1'])
    parser.add_argument('--source-bed', type=Path)
    parser.add_argument('--source', default='ClinVar')
    args = parser.parse_args()
    if args.kind == 'clingen':
        normalize_clingen(args.input, args.output)
    elif args.kind in ('clinvar', 'vcf'):
        normalize_clinvar(args.input, args.output, args.source)
    elif args.kind == 'bed':
        normalize_bed(args.input, args.output)
    elif args.kind == 'enhancer-bed':
        if not args.coordinate_system:
            parser.error('Explicit --coordinate-system is required for hg19 source')
        enhancer_bed(args.input, args.output, args.coordinate_system)
    else:
        if not args.source_bed:
            parser.error('--source-bed is required')
        enhancer_lifted(args.source_bed, args.input, args.output)


if __name__ == '__main__':
    main()
