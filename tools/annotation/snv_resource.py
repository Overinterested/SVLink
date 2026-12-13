#!/usr/bin/env python3
"""Exact-allele lookup in shared BGZF/Tabix SNV resources (including dbNSFP)."""
import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


class SnvResource:
    def __init__(self, manifest):
        self.manifest_path = Path(manifest).resolve()
        self.metadata = json.loads(self.manifest_path.read_text())
        for key in ('assembly', 'release', 'sourceUrl', 'licenseStatus', 'file', 'columns'):
            if not self.metadata.get(key):
                raise ValueError('SNV resource manifest missing ' + key)
        self.file = (self.manifest_path.parent / self.metadata['file']).resolve()
        try:
            inside = os.path.commonpath((str(self.file), str(self.manifest_path.parent))) == str(self.manifest_path.parent)
        except ValueError:
            inside = False
        if not inside or not self.file.is_file():
            raise ValueError('SNV resource file is missing or outside its directory')
        if not any(Path(str(self.file) + suffix).is_file() for suffix in ('.csi', '.tbi')):
            raise ValueError('SNV resource requires a Tabix index')
        self.tabix = shutil.which('tabix')
        if not self.tabix:
            raise ValueError('Tabix is unavailable; install HTSlib, not a distributed framework')
        columns = self.metadata['columns']
        if columns[:4] != ['chrom', 'pos', 'ref', 'alt']:
            raise ValueError('SNV index columns must begin with chrom,pos,ref,alt')

    @property
    def contigs(self):
        if not hasattr(self, '_contig_cache'):
            self._contig_cache = set(subprocess.run(
                [self.tabix, '-l', str(self.file)], check=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True, timeout=30).stdout.splitlines())
        return self._contig_cache

    def query(self, assembly, chrom, pos, ref, alt):
        if assembly != self.metadata['assembly']:
            raise ValueError('SNV resource assembly does not match query')
        ref, alt = ref.upper(), alt.upper()
        if not re.fullmatch('[ACGT]', ref) or not re.fullmatch('[ACGT]', alt) or ref == alt:
            raise ValueError('This adapter requires a single SNV allele, not an SV or indel')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', chrom) or isinstance(pos, bool) or not isinstance(pos, int) or pos < 1:
            raise ValueError('Invalid SNV coordinates')
        options = [chrom, chrom[3:] if chrom.startswith('chr') else 'chr' + chrom]
        selected = next((c for c in options if c in self.contigs), None)
        if selected is None:
            return {'status': 'CONTIG_NOT_INDEXED', 'records': [], 'resource': self.metadata}
        result = subprocess.run([self.tabix, str(self.file), selected + ':' + str(pos) + '-' + str(pos)],
                                check=True, capture_output=True, text=True, timeout=30)
        rows = []
        for fields in csv.reader(result.stdout.splitlines(), delimiter='\t'):
            if len(fields) >= 4 and int(fields[1]) == pos and fields[2].upper() == ref and fields[3].upper() == alt:
                rows.append(dict(zip(self.metadata['columns'], fields)))
        return {'status': 'MATCHED' if rows else 'NO_EXACT_ALLELE_MATCH', 'records': rows,
                'matchRule': 'assembly+contig+1-based-position+REF+ALT', 'resource': self.metadata}


def normalize(args):
    counts = {'retained': 0, 'missingAssemblyPosition': 0, 'notSnv': 0}
    opener = gzip.open if str(args.input).endswith(('.gz', '.bgz')) else open
    with opener(args.input, 'rt', encoding='utf-8') as source:
        rows = csv.DictReader(source, delimiter='\t')
        if not rows.fieldnames:
            raise ValueError('Source header is absent')
        # dbNSFP commonly prefixes its first column with '#'. Resolve the
        # operator-selected logical names to the exact DictReader names while
        # preserving every other annotation column.
        by_logical = {name.lstrip('#'): name for name in rows.fieldnames}
        requested = [args.chrom_column, args.pos_column, args.ref_column, args.alt_column]
        actual = []
        for name in requested:
            resolved = by_logical.get(name.lstrip('#'))
            if resolved is None:
                raise ValueError('Configured assembly/allele columns are absent from the source header: ' + name)
            actual.append(resolved)
        chrom_column, pos_column, ref_column, alt_column = actual
        output_fields = [c for c in rows.fieldnames if c not in actual]
        writer = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
        writer.writerow(['#chrom', 'pos', 'ref', 'alt', *output_fields])
        for row in rows:
            position, chrom = row[pos_column], row[chrom_column]
            if not position.isdigit() or not chrom or chrom == '.':
                counts['missingAssemblyPosition'] += 1
                continue
            ref, alt = row[ref_column].upper(), row[alt_column].upper()
            if not re.fullmatch('[ACGT]', ref) or not re.fullmatch('[ACGT]', alt) or ref == alt:
                counts['notSnv'] += 1
                continue
            if int(position) < 1 or not re.fullmatch(r'[A-Za-z0-9_.-]+', chrom):
                raise ValueError('Invalid configured chromosome/position')
            writer.writerow([chrom, position, ref, alt, *(row[c] for c in output_fields)])
            counts['retained'] += 1
    print(json.dumps({'assembly': args.assembly, 'positionColumn': args.pos_column, **counts}), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command')
    n = commands.add_parser('normalize')
    n.add_argument('--input', required=True, type=Path)
    n.add_argument('--assembly', required=True)
    n.add_argument('--chrom-column', required=True)
    n.add_argument('--pos-column', required=True)
    n.add_argument('--ref-column', default='ref')
    n.add_argument('--alt-column', default='alt')
    q = commands.add_parser('query')
    q.add_argument('--manifest', required=True, type=Path)
    q.add_argument('--assembly', required=True)
    q.add_argument('--chrom', required=True)
    q.add_argument('--pos', required=True, type=int)
    q.add_argument('--ref', required=True)
    q.add_argument('--alt', required=True)
    args = parser.parse_args()
    if not args.command:
        parser.error('a command is required: normalize or query')
    if args.command == 'normalize':
        normalize(args)
    else:
        print(json.dumps(SnvResource(args.manifest).query(args.assembly, args.chrom, args.pos, args.ref, args.alt)))


if __name__ == '__main__':
    main()
