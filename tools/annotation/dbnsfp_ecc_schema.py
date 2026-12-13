#!/usr/bin/env python3
"""Build a grouped dbNSFP schema and stream sort keys without loading the file."""
import argparse
from decimal import Decimal
import gzip
import json
import math
import re
import sys
from pathlib import Path

SCHEMA_VERSION = 'dbnsfp-grouped-v4'


def validate_numeric(value, kind):
    if kind not in ('int64', 'int32Array', 'int64Array', 'float16Array', 'float64Array'):
        return
    for token in value.split(';'):
        if token in ('', '.'):
            continue
        if kind.startswith('int'):
            number = Decimal(token)
            bits = 32 if kind == 'int32Array' else 64
            if not number.is_finite() or number != number.to_integral_value() or not -(2**(bits-1)) < number < 2**(bits-1):
                raise ValueError('Invalid integer or reserved sentinel: ' + token)
        else:
            number = float(token)
            if not math.isfinite(number) or kind == 'float16Array' and abs(number) > 65504:
                raise ValueError('Invalid numeric value or float16 overflow: ' + token)


def field_spec(name):
    lower = name.lower()
    if name in ('#chr', 'chr', 'pos(1-based)'):
        return 'Coordinate', 'int64' if name == 'pos(1-based)' else 'string'
    if lower.startswith(('hg19_', 'hg18_', 'hs1_')):
        assembly = lower.split('_')[0]
        return 'Coordinate_' + assembly, 'int64Array' if 'pos' in lower else 'string'
    if name in ('ref', 'alt', 'rs_dbSNP', 'Ancestral_allele'):
        return 'Allele', 'string'
    if name in ('genename', 'Ensembl_geneid'):
        return 'Gene', 'string'
    if name in ('aaref', 'aaalt', 'aapos', 'Ensembl_proteinid', 'Uniprot_acc', 'Uniprot_entry', 'Interpro_domain'):
        return 'Protein', 'int32Array' if name == 'aapos' else 'string'
    if name in ('cds_strand', 'refcodon', 'codonpos', 'codon_degeneracy'):
        return 'Coding', 'int32Array' if name in ('codonpos', 'codon_degeneracy') else 'string'
    if lower.startswith('clinvar_'):
        return 'Clinical', 'string'
    if name in ('AltaiNeandertal', 'Denisova', 'VindijiaNeandertal', 'ChagyrskayaNeandertal'):
        return 'AncientGenome', 'string'
    if name in ('Ensembl_transcriptid', 'APPRIS', 'GENCODE_basic', 'TSL', 'Ensembl_canonical', 'MANE') or lower.startswith('hgv'):
        return 'Transcript', 'string'
    populations = ('1000Gp3_', 'TOPMed_', 'AllofUs_', 'RegeneronME_', 'gnomAD2.1.1_', 'gnomAD4.1_', 'ALFA_', 'dbNSFP_POPMAX_')
    if name.startswith(populations):
        group = 'Population_' + name.split('_')[0].replace('.', '_')
        if re.search(r'_(AC|AN|nhomalt)$', name):
            # Actual dbNSFP count columns can be fractional; names alone do
            # not guarantee integer-valued data. Keep source precision.
            return group, 'float64Array'
        if name.endswith('_AF'):
            return group, 'float64Array'
        return group, 'string'
    if name.startswith(('GERP', 'phyloP', 'phastCons', 'bStatistic')):
        return 'Conservation', 'float16Array'
    if name.startswith('Aloft_'):
        # Probabilities can contain nested ';' and '|' values. A flat array
        # loses the grouping; retain the source representation for all Aloft.
        return 'Constraint_Aloft', 'string'
    if name == 'Reliability_index' or name.startswith('MutationTaster_trees_'):
        return 'Predictor_Meta' if name == 'Reliability_index' else 'Predictor_MutationTaster', 'int32Array'
    if lower.endswith(('_score', '_rankscore', '_converted_rankscore', '_pred', '_pred_lenient', '_pred_stringent')) or name.startswith(('CADD_', 'Eigen-', 'Eigen_PC', 'MutPred2_', 'MisFit_', 'MutationTaster_model')):
        model = name.split('_')[0].replace('-', '_')
        text = '_pred' in lower or name.endswith(('_mechanisms', '_model'))
        # Raw scores keep precision/range; compact predictors retain exact text
        # separately in records.tsv.gz, including very small values.
        raw = name in ('CADD_raw', 'Eigen-raw_coding', 'Eigen-PC-raw_coding')
        return 'Predictor_' + model, 'string' if text else 'float64Array' if raw else 'float16Array'
    return 'Other', 'string'


def stream(input_file, output, assembly='GRCh38'):
    if assembly not in ('GRCh37', 'GRCh38'):
        raise ValueError('Only GRCh37 and GRCh38 are supported')
    filename = Path(input_file).name.lower()
    if assembly == 'GRCh38' and any(tag in filename for tag in ('grch37', 'hg19', 'hg18', '_hs1', '_gene')):
        raise ValueError('This converter requires GRCh38 genomic dbNSFP, not GRCh37/hg19/hg18/hs1 or a gene file')
    output = Path(output)
    opener = gzip.open if str(input_file).endswith(('.gz', '.bgz')) else open
    counts = dict(inputRecords=0, outputRecords=0, missingPrimaryCoordinates=0, numericPreflightRows=0)
    with opener(str(input_file), 'rt', encoding='utf-8') as inp:
        header = inp.readline().rstrip('\r\n')
        names = header.split('\t')
        coordinate_columns = ('hg19_chr', 'hg19_pos(1-based)') if assembly == 'GRCh37' else ('#chr', 'pos(1-based)')
        required = coordinate_columns + ('ref', 'alt')
        if not all(n in names for n in required) or len(set(names)) != len(names):
            raise ValueError('Expected unique tab-separated dbNSFP #chr,pos(1-based),ref,alt columns')
        cols = [names.index(n) for n in required]
        schema = [dict(sourceColumn=n, sourceIndex=i, group=field_spec(n)[0],
                       field=n.lstrip('#'), type=field_spec(n)[1]) for i, n in enumerate(names)]
        (output / 'header.tsv').write_text(header + '\n')
        with (output / 'schema.tsv').open('w') as out:
            for f in schema:
                out.write('{}\t{}\t{}\t{}\n'.format(f['sourceIndex'], f['group'], f['field'], f['type']))
        (output / 'schema.json').write_text(json.dumps(dict(
            schemaVersion=SCHEMA_VERSION, assembly=assembly, fields=schema,
            coordinateColumns=list(coordinate_columns),
            computedFields=[dict(group='Index', field=n, type=t) for n, t in
                            [('contig', 'string'), ('contig_rank', 'int32'), ('start', 'int64'), ('end', 'int64')]] +
                           [dict(group='Identity', field='source_row', type='int64'),
                            dict(group='Identity', field='record_id', type='string')],
            missingInteger='Integer.MIN_VALUE or Long.MIN_VALUE according to field type',
            missingFloat='NaN', missingString='', multiValueDelimiter=';',
            populationNumericRule='AC/AN/nhomalt/AF use float64Array; fractional source values are not rounded',
            aloftRule='All Aloft fields are strings; preserve nested ; and |, missing positions and fraction denominators without flattening',
            numericPreflight='First 10000 source rows are checked before sorting; Java validates all output rows',
            multiValueRule='Preserve order and each missing element; never compute max/min during conversion',
            float16Rule='Lossy numeric projection; original values retained in records.tsv.gz',
            primaryCoordinate='Explicit {}: {}; no liftover'.format(assembly, ', '.join(coordinate_columns))
        ), indent=2) + '\n')
        allowed = {str(i) for i in range(1, 23)} | {'X', 'Y', 'M', 'MT'}
        for line_number, line in enumerate(inp, 2):
            line = line.rstrip('\r\n')
            fields = line.split('\t')
            if len(fields) != len(names):
                raise ValueError('Column count mismatch at source line {}: expected {}, got {}'.format(line_number, len(names), len(fields)))
            counts['inputRecords'] += 1
            if counts['inputRecords'] <= 10000:
                for spec, value in zip(schema, fields):
                    try:
                        validate_numeric(value, spec['type'])
                    except Exception as error:
                        raise ValueError('source_row={} field={} value={!r}: {}'.format(
                            line_number, spec['sourceColumn'], value, error))
                counts['numericPreflightRows'] += 1
            chrom, pos, ref, alt = [fields[i] for i in cols]
            if chrom == '.' or pos == '.':
                counts['missingPrimaryCoordinates'] += 1
                # No primary-coordinate rows can enter a genomic index; preserve
                # them for review instead of silently changing assemblies.
                with (output / 'unmapped.tsv').open('a') as unmapped:
                    unmapped.write(line + '\n')
                continue
            if not pos.isdigit() or int(pos) < 1 or not re.fullmatch('[ACGT]', ref) or not re.fullmatch('[ACGT]', alt) or ref == alt:
                raise ValueError('Invalid primary coordinate or SNV allele at line ' + str(line_number))
            canonical = chrom[3:] if chrom.startswith('chr') else chrom
            if canonical not in allowed:
                raise ValueError('Unrecognized dbNSFP contig at line {}: {}'.format(line_number, chrom))
            rank = int(canonical) if canonical.isdigit() else {'X': 23, 'Y': 24, 'M': 25, 'MT': 25}[canonical]
            print('{}\t{}\t{}\t{}\t{}\t{}\t{}'.format(rank, chrom, pos, ref, alt, line_number, line))
            counts['outputRecords'] += 1
            if counts['outputRecords'] % 1000000 == 0:
                print('[dbNSFP input] {} records'.format(counts['outputRecords']), file=sys.stderr, flush=True)
    if not counts['outputRecords']:
        raise ValueError('No indexable dbNSFP records')
    (output / 'normalization.json').write_text(json.dumps(counts, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--assembly', choices=('GRCh37', 'GRCh38'), default='GRCh38')
    args = parser.parse_args()
    stream(args.input, args.stage, args.assembly)
