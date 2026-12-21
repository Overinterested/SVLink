#!/usr/bin/env python3
"""Build private coordinate ECCs or a complete synthetic website resource demo.

Reuses the existing declarative resource schemas, Java builders, gene/RNA v2
converter and shared locus installer. No network or server is used.
"""
import argparse
import contextlib
import csv
from decimal import Decimal, InvalidOperation
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.local.svlink_local.convert import records as source_records, validate_schema
from tools.local.svlink_local.common import checked_name
from tools.result_export.gene_locus_store import install, LocusReader

MAIN = 'edu.sysu.pmglab.sdfa.command.'
ASSEMBLIES = ('GRCh37', 'GRCh38', 'T2T-CHM13v2.0')
# Only chr1 is declared: these examples are not full reference dictionaries.
DEMO_CHR1_LENGTHS = {'GRCh37': 249250621, 'GRCh38': 248956422, 'T2T-CHM13v2.0': 248387328}
CATEGORIES = ('gene', 'interval', 'known_sv', 'clinical', 'regulatory', 'point', 'conservation', 'dosage', 'other')


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False) + '\n')


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def records(source, schema):
    """Check decimal text before float conversion; use dot for missing ECC attributes."""
    decimals = {key for key, kind in schema.get('fields', {}).items()
                if kind == 'decimal' and schema['format'] == 'tsv'}
    conversion = dict(schema, fields={key: 'string' if key in decimals else kind
                                     for key, kind in schema.get('fields', {}).items()})
    for detail in source_records(source, conversion):
        attrs = detail['parsedAttributes']
        for field in decimals:
            value = attrs.get(field)
            if value is None:
                continue
            try:
                number = float(value)
                if not math.isfinite(number) or Decimal(str(number)) != Decimal(value):
                    raise ValueError('Lossy decimal conversion')
            except (ValueError, InvalidOperation, OverflowError) as error:
                raise ValueError(f'Decimal at source line {detail["sourceLine"]}, field {field}, '
                                 f'value {value!r} cannot be represented without loss; '
                                 'declare the field as string to preserve exact text') from error
            attrs[field] = number
        detail['parsedAttributes'] = {key: '.' if value is None else value for key, value in attrs.items()}
        detail['fields'] = [dict(field=key, value=value) for key, value in detail['parsedAttributes'].items()]
        yield detail


class Builder:
    def __init__(self, output, runtime=None, locus_store=None):
        self.output = Path(output).expanduser().resolve()
        self.locus_store = Path(locus_store).expanduser().resolve() if locus_store else self.output / 'gene-locus-store'
        # Exclusive mkdir preserves prior successful and failed generations alike.
        self.output.mkdir(parents=True, exist_ok=False, mode=0o700)
        self.commands = []
        for name in ('resources', 'sources', 'logs', 'tmp', 'classes'):
            (self.output / name).mkdir(mode=0o700)
        self.env = dict(os.environ, TMPDIR=str(self.output / 'tmp'), SQLITE_TMPDIR=str(self.output / 'tmp'))
        self.java_bin = os.environ.get('JAVA_BIN', 'java')
        self.javac_bin = os.environ.get('JAVAC_BIN', 'javac')
        self.runtime = Path(runtime).expanduser().resolve() if runtime else self.output / 'runtime'
        if not runtime:
            self.run(['bash', ROOT / 'tools/annotation/build_svlink_annotation_runtime.sh', self.runtime])
        for name in ('annotate-ecc-svlink.jar', 'SDFA5.0.jar', 'ecc-alpha-5.1.jar'):
            if not (self.runtime / name).is_file():
                raise ValueError('Missing runtime dependency: ' + str(self.runtime / name))
        self.cp = str(self.output / 'classes') + os.pathsep + str(self.runtime / '*')
        sources = [ROOT / 'tools/annotation' / name for name in
                   ('SortedIntervalEccBuilder.java', 'AddEccRangeOptions.java', 'VerifyResourceEcc.java',
                    'ConservationEccBuilder.java', 'ConservationEccQuery.java', 'ConservationEccBatch.java')]
        sources += [ROOT / 'tools/resource_manager/LookupEccBuilder.java', ROOT / 'env/LocalSiteGeneEccBuilder.java']
        self.run([self.javac_bin, '-cp', self.cp, '-d', self.output / 'classes', *sources])
        self.catalog = []

    def run(self, command, stdin=None):
        command = list(map(str, command))
        with contextlib.ExitStack() as stack:
            source = stack.enter_context(stdin.open()) if isinstance(stdin, Path) else None
            result = subprocess.run(command, input=None if source else stdin, stdin=source,
                                    capture_output=True, text=True, cwd=self.output, env=self.env, timeout=3600)
        number = len(self.commands) + 1
        log = self.output / 'logs' / f'{number:03d}.log'
        log.write_text(shlex.join(command) + '\n' + result.stdout + result.stderr)
        self.commands.append(dict(command=command, exitCode=result.returncode, log=str(log)))
        save(self.output / 'commands.json', self.commands)
        if result.returncode:
            raise ValueError(f'Command failed ({result.returncode}); see {log}\n{result.stderr[-3000:]}')
        return result.stdout

    def java(self, name, *args, stdin=None):
        return self.run([self.java_bin, '-Xmx512m', '-XX:ActiveProcessorCount=2',
                         '-cp', self.cp, name, *args], stdin)

    def build(self, source, schema, category):
        validate_private_schema(schema, category)
        source = Path(source).expanduser().resolve()
        source_hash = digest(source)
        folder = self.output / 'resources' / schema['id']
        folder.mkdir()
        save(folder / 'schema.json', schema)
        database = folder / 'sort.sqlite'
        count = 0
        with sqlite3.connect(database) as db:
            db.executescript('PRAGMA cache_size=-16384; PRAGMA temp_store=FILE; '
                             'CREATE TABLE features(rank INTEGER, chrom TEXT, start INTEGER, end INTEGER, ordinal INTEGER, payload TEXT);')
            ranks = {name: index + 1 for index, name in enumerate(schema['contigs'])}
            for detail in records(source, schema):
                coord = detail['referenceCoordinates']
                if category == 'point' and coord['start'] != coord['end']:
                    raise ValueError('Point resource must map end to start')
                if category == 'conservation':
                    score = float(detail['parsedAttributes']['score'])
                    if not math.isfinite(score):
                        raise ValueError('Conservation attribute must be finite')
                count += 1
                db.execute('INSERT INTO features VALUES(?,?,?,?,?,?)',
                           (ranks[coord['chrom']], coord['chrom'], coord['start'], coord['end'],
                            count, json.dumps(detail, ensure_ascii=True)))
                if count % 10000 == 0:
                    db.commit()
            if not count:
                raise ValueError('Empty resource')
            if digest(source) != source_hash:
                raise ValueError('Source changed while reading')
            if schema['model'] == 'gene_feature':
                check_gene_hierarchy(db)
            normalized = folder / 'normalized.tsv'
            with normalized.open('w') as stream:
                for rank, chrom, start, end, _, payload in db.execute('SELECT * FROM features ORDER BY rank,chrom,start,end,ordinal'):
                    detail = json.loads(payload)
                    if schema['model'] == 'gene_feature':
                        attrs = detail['parsedAttributes']
                        values = [chrom, rank, start, end, detail['feature'], attrs.get('source', 'private'),
                                  detail['recordId'], detail['geneSymbol'] or '', detail['geneId'],
                                  1 if detail['strand'] == '+' else -1, '', '.', detail['rawAttributes']]
                    else:
                        attrs = dict(detail['parsedAttributes'], sourceLine=detail['sourceLine'], originalRecord=detail['rawAttributes'])
                        if detail['referenceType']:
                            attrs['SVTYPE'] = detail['referenceType']
                        values = [rank, chrom, start, end, detail['recordId'], json.dumps(attrs, separators=(',', ':'), ensure_ascii=True)]
                    if any('\t' in str(value) or '\n' in str(value) or '\r' in str(value) for value in values):
                        raise ValueError('Embedded control character in normalized field')
                    stream.write('\t'.join(map(str, values)) + '\n')
        database.unlink()
        release = schema['coordinate'].split(':')[-1]
        ecc = folder / 'resource.ecc'
        if schema['model'] == 'gene_feature':
            flat = folder / 'source-features.ecc'
            self.java('LocalSiteGeneEccBuilder', flat, schema['id'], release, schema['assembly'], stdin=normalized)
            self.java(MAIN + 'GeneFeatureEcc', 'convert', flat, ecc)
            audit = self.java(MAIN + 'GeneFeatureEcc', 'verify', flat, ecc)
            save(folder / 'gene-verification.json', json.loads(audit.strip().splitlines()[-1]))
            actual_category = 'gene'
        else:
            plain = folder / 'unindexed.ecc'
            self.java('SortedIntervalEccBuilder', plain, schema['id'], release, schema['assembly'], stdin=normalized)
            self.java('AddEccRangeOptions', plain, ecc, '65536')
            self.java('VerifyResourceEcc', ecc, schema['assembly'], count)
            plain.unlink()
            actual_category = ('known_sv' if schema['model'] == 'sv_event' else
                               'other' if category in ('point', 'conservation') else category)
        entry = dict(id=schema['id'], label=schema.get('label', schema['id']), category=actual_category,
                     assembly=schema['assembly'], release=release,
                     path=str(ecc.relative_to(self.output / 'resources')), available=True,
                     defaultSelected=True, evidenceFamily=category, license=schema['license'])
        if schema['model'] == 'gene_feature':
            entry['geneModelSchema'] = 'svevi-gene-rna/v2'
            command = [self.java_bin, '-Xmx512m', '-XX:ActiveProcessorCount=2', '-cp', self.cp, MAIN + 'AnnotateEccProgram']
            locus, reference = install(ecc, entry, self.locus_store, command)
            entry['locusIndex'] = str(locus)
            save(folder / 'locus-reference.json', reference)
        save(folder / 'provenance.json', dict(source=str(source), sourceSha256=source_hash,
             sourceRecords=count, eccSha256=digest(ecc), assembly=schema['assembly'], category=actual_category,
             semanticStatus='user-declared', synthetic=schema.get('synthetic', False)))
        self.catalog.append(entry)
        save(self.output / 'catalog.json', self.catalog)
        return entry

    def deployment(self, **extra):
        value = dict(resourceRoot=str(self.output / 'resources'), catalog=str(self.output / 'catalog.json'),
                     geneLocusRoot=str(self.locus_store), runtime=str(self.runtime),
                     localRepository='', dbnsfpManifest='', **extra)
        save(self.output / 'deployment.json', value)
        return value


def validate_private_schema(schema, category):
    validate_schema(schema)
    if schema['assembly'] not in ASSEMBLIES:
        raise ValueError('Unsupported assembly; no automatic liftover is performed')
    if schema['format'] not in ('bed', 'tsv', 'vcf', 'gtf'):
        raise ValueError('Use audited BED/TSV/VCF/GTF sources; arbitrary ECC is not accepted here')
    parts = schema.get('coordinate', '').split(':')
    if len(parts) != 3:
        raise ValueError('coordinate must be namespace:name:version')
    for part in parts:
        checked_name(part)
    if (category == 'gene') != (schema['model'] == 'gene_feature'):
        raise ValueError('Gene resources require complete gene_feature GTF hierarchy')
    if category == 'known_sv' and schema['model'] != 'sv_event':
        raise ValueError('Known SV requires sv_event model and explicit event type')
    if schema['model'] == 'sv_event' and category not in ('known_sv', 'clinical'):
        raise ValueError('SV events require known_sv or clinical category so filters apply')


def check_gene_hierarchy(db):
    # The package importer uses these same containment/strand rules.
    parent = "json_extract(p.payload,'$.feature')=? AND json_extract(p.payload,'$.geneId')=json_extract(c.payload,'$.geneId') AND p.chrom=c.chrom AND p.start<=c.start AND p.end>=c.end AND json_extract(p.payload,'$.strand')=json_extract(c.payload,'$.strand')"
    missing_gene = db.execute("SELECT count(*) FROM features c WHERE json_extract(c.payload,'$.feature')!='gene' AND NOT EXISTS(SELECT 1 FROM features p WHERE " + parent + ')', ('gene',)).fetchone()[0]
    missing_transcript = db.execute("SELECT count(*) FROM features c WHERE json_extract(c.payload,'$.feature') NOT IN ('gene','transcript') AND NOT EXISTS(SELECT 1 FROM features p WHERE " + parent + " AND json_extract(p.payload,'$.transcriptId')=json_extract(c.payload,'$.transcriptId'))", ('transcript',)).fetchone()[0]
    if missing_gene or missing_transcript:
        raise ValueError('Incomplete or inconsistent gene/transcript hierarchy')


def read_hits(output, entry):
    folder = output / 'raw' / entry['id']
    with gzip.open(folder / 'records.jsonl.gz', 'rt') as stream:
        detail = {row['recordKey']: row for row in map(json.loads, stream)}
    with gzip.open(folder / 'hits.tsv.gz', 'rt') as stream:
        hits = list(csv.DictReader(stream, delimiter='\t'))
    return detail, hits


def demo(builder, assembly='GRCh38'):
    sources = builder.output / 'sources'
    contigs = {'chr1': DEMO_CHR1_LENGTHS[assembly]}
    aliases = {'1': 'chr1'}
    common = dict(assembly=assembly, contigs=contigs, aliases=aliases, referenceScope='chr1 subset only',
                  license={'redistribution': 'allowed', 'name': 'Synthetic fixture, generated locally; no biological claims'}, synthetic=True)
    specs = [
        ('gene', 'gtf', 'gene_feature', '1-based-inclusive',
         'chr1\tprivate\tgene\t100\t300\t.\t+\t.\tgene_id "PRIVATE_G1"; gene_name "PRIVATE_GENE";\n'
         'chr1\tprivate\ttranscript\t100\t300\t.\t+\t.\tgene_id "PRIVATE_G1"; transcript_id "PRIVATE_T1"; gene_name "PRIVATE_GENE";\n'
         'chr1\tprivate\texon\t100\t150\t.\t+\t.\tgene_id "PRIVATE_G1"; transcript_id "PRIVATE_T1"; exon_id "PRIVATE_E1";\n'
         'chr1\tprivate\tCDS\t120\t140\t.\t+\t0\tgene_id "PRIVATE_G1"; transcript_id "PRIVATE_T1";\n'
         'chr1\tprivate\texon\t250\t300\t.\t+\t.\tgene_id "PRIVATE_G1"; transcript_id "PRIVATE_T1"; exon_id "PRIVATE_E2";\n'),
        ('interval', 'bed', 'interval', '0-based-half-open', 'chr1\t99\t200\tPRIVATE_INTERVAL\n'),
        ('known_sv', 'vcf', 'sv_event', '1-based-inclusive',
         'chr1\t100\tPRIVATE_DEL\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200;AF=0.125\n'
         'chr1\t100\tPRIVATE_DUP\tN\t<DUP>\t.\tPASS\tSVTYPE=DUP;END=200;AF=0.25\n'),
        ('clinical', 'vcf', 'sv_event', '1-based-inclusive',
         'chr1\t100\tPRIVATE_CLINICAL\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200;CLNSIG=synthetic_uncertain;CLNDN=fictional_condition\n'),
        ('regulatory', 'tsv', 'interval', '1-based-inclusive',
         'contig\tstart\tend\tID\ttissue\ttarget\nchr1\t100\t200\tPRIVATE_ENHANCER\tsynthetic_tissue\tPRIVATE_G1\n'),
        ('point', 'tsv', 'interval', '1-based-inclusive',
         'contig\tstart\tID\tmeasurement\nchr1\t150\tPRIVATE_POINT\t1E-400\n'),
        ('conservation', 'tsv', 'interval', '1-based-inclusive',
         'contig\tstart\tend\tID\tscore\nchr1\t100\t150\tPRIVATE_SCORE_LOW\t0.2\nchr1\t151\t200\tPRIVATE_SCORE_HIGH\t0.8\n'),
    ]
    for category, fmt, model, coords, text in specs:
        source = sources / f'{category}.{fmt}'
        if fmt == 'vcf':
            text = '##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n' + text
        source.write_text(text)
        schema = dict(common, id='private_' + category, coordinate='local:private_' + category + ':v1',
                      label='Synthetic ' + category, model=model, format=fmt, coordinateSystem=coords)
        if fmt == 'tsv':
            schema['columns'] = dict(chrom='contig', start='start', end='start' if category == 'point' else 'end', id='ID')
        save(sources / f'{category}.schema.json', schema)
        builder.build(source, schema, category)
    vcf = sources / 'input.vcf'
    vcf.write_text(f'##fileformat=VCFv4.2\n##contig=<ID=chr1,length={contigs["chr1"]}>\n'
                   '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                   'chr1\t120\tPOSITIVE_DEL\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=180\n'
                   'chr1\t120\tTYPE_MISMATCH_DUP\tN\t<DUP>\t.\tPASS\tSVTYPE=DUP;END=180\n'
                   'chr1\t10000\tNEGATIVE_DEL\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=10060\n')
    bed = sources / 'input.bed'
    bed.write_text('chr1\t119\t180\tPOSITIVE_DEL\nchr1\t119\t180\tTYPE_MISMATCH_DUP\nchr1\t9999\t10060\tNEGATIVE_DEL\n')
    boundary = sources / 'boundary.bed'
    boundary.write_text('chr1\t149\t150\tPOINT_HIT\nchr1\t150\t151\tPOINT_MISS\n'
                        'chr1\t98\t99\tLEFT_MISS\nchr1\t99\t100\tLEFT_HIT\n'
                        'chr1\t199\t200\tRIGHT_HIT\nchr1\t200\t201\tRIGHT_MISS\n')
    header, *input_rows = vcf.read_text().split('#CHROM\t', 1)
    lines = input_rows[0].splitlines()
    header += '#CHROM\t' + lines[0] + '\n'
    positive = sources / 'positive.vcf'
    negative = sources / 'negative.vcf'
    positive.write_text(header + lines[1] + '\n')
    negative.write_text(header + lines[3] + '\n')
    (sources / 'positive.bed').write_text('chr1\t119\t180\tPOSITIVE_DEL\n')
    (sources / 'negative.bed').write_text('chr1\t9999\t10060\tNEGATIVE_DEL\n')
    expected = dict(assembly=assembly, referenceScope='chr1 subset only; not a full reference dictionary',
        assemblyMeaning='Independently generated synthetic coordinates in the declared assembly; no liftover or real biological claims.',
        coordinateSystem='1-based-inclusive', synthetic=True,
        inputIntervals=[[120, 180], [120, 180], [10000, 10060]], negativeVariantKey='v000000003',
        unfilteredHitsPerPositive=dict(private_gene=4, private_interval=1, private_known_sv=2,
            private_clinical=1, private_regulatory=1, private_point=1, private_conservation=2),
        filteredKnownSvRetained=[1, 1, 0], filteredClinicalRetained=[1, 0, 0],
        intervalBoundaryKeys=['v000000001', 'v000000002', 'v000000004', 'v000000005'],
        pointBoundaryKeys=['v000000001'], pointCoordinate=150,
        nativeScoreMean=30.2 / 61, nativeScoreCoveredBases=61,
        limitations=['Website conservation fixture exposes score attributes, not weighted score summaries.',
                     'Native lookup and conservation scoring are separately verified and absent from the website catalog.',
                     'No dbNSFP, GWAS analysis, sample genotypes, pathogenicity interpretation or liftover.'])
    save(builder.output / 'expected.json', expected)
    verify_demo(builder, vcf, bed, boundary, expected)
    return builder.deployment(inputVcf=str(vcf), inputBed=str(bed), boundaryBed=str(boundary),
                              positiveVcf=str(positive), negativeVcf=str(negative),
                              expected=str(builder.output / 'expected.json'), verification=str(builder.output / 'verification.json'))


def verify_demo(builder, vcf, bed, boundary, expected):
    root = builder.output
    selected = ','.join(entry['id'] for entry in builder.catalog)
    def annotate(name, source, filters=()):
        output = root / name
        builder.java(MAIN + 'AnnotateEccProgram', '--input', source, '--output', output,
                     '--resource-root', root / 'resources', '--catalog', root / 'catalog.json',
                     '--resources', selected, '--assembly', expected['assembly'], '--threads', '1', *filters)
        runs = json.loads((output / 'resource-runs.json').read_text())
        if any(run['status'] != 'SUCCEEDED' for run in runs):
            raise AssertionError(runs)
        return output, runs
    def signatures(output):
        result = {}
        for entry in builder.catalog:
            details, hits = read_hits(output, entry)
            result[entry['id']] = sorted((hit['variant_key'], details[hit['record_key']]['recordId'],
                                         int(hit['overlap_bp'])) for hit in hits)
        return result
    vcf_out, runs = annotate('verify-vcf', vcf)
    bed_out, _ = annotate('verify-bed', bed)
    if signatures(vcf_out) != signatures(bed_out):
        raise AssertionError('VCF and BED coordinate evidence differs')
    for entry in builder.catalog:
        details, hits = read_hits(vcf_out, entry)
        for key in ('v000000001', 'v000000002', 'v000000003'):
            actual = sum(hit['variant_key'] == key for hit in hits)
            count = expected['unfilteredHitsPerPositive'][entry['id']] if key != 'v000000003' else 0
            if actual != count:
                raise AssertionError((entry['id'], key, actual, count))
        if entry['id'] == 'private_point' and next(iter(details.values()))['parsedAttributes']['measurement'] != '1E-400':
            raise AssertionError('Point numeric text was lost')
        if entry['id'] == 'private_clinical' and next(iter(details.values()))['parsedAttributes']['CLNSIG'] != 'synthetic_uncertain':
            raise AssertionError('Clinical attributes were lost')
    filtered, _ = annotate('verify-filtered', vcf, ('--require-type-match', '--min-reciprocal-overlap', '0.5'))
    for resource, counts in [('private_known_sv', [1, 1, 0]), ('private_clinical', [1, 0, 0])]:
        entry = next(row for row in builder.catalog if row['id'] == resource)
        _, hits = read_hits(filtered, entry)
        actual = [sum(hit['variant_key'] == f'v{i:09d}' and hit['retained'] == 'true' for hit in hits) for i in (1, 2, 3)]
        if actual != counts:
            raise AssertionError((resource, actual, counts))
    fraction_out, _ = annotate('verify-reciprocal-filter', vcf, ('--min-reciprocal-overlap', '0.9'))
    for entry in builder.catalog:
        if entry['category'] == 'known_sv':
            _, hits = read_hits(fraction_out, entry)
            if any(hit['retained'] == 'true' for hit in hits):
                raise AssertionError('Reciprocal threshold should exclude partial reference overlap')
    boundary_out, _ = annotate('verify-boundary', boundary)
    for resource, keys in [('private_point', expected['pointBoundaryKeys']), ('private_interval', expected['intervalBoundaryKeys'])]:
        entry = next(row for row in builder.catalog if row['id'] == resource)
        _, hits = read_hits(boundary_out, entry)
        if sorted(hit['variant_key'] for hit in hits) != keys:
            raise AssertionError((resource, hits, keys))
    gene = root / 'resources/private_gene'
    reference = json.loads((gene / 'locus-reference.json').read_text())
    with LocusReader(builder.locus_store, reference) as reader:
        model = reader.get('PRIVATE_G1', 'chr1')
        save(root / 'gene-locus-example.json', model)
        if model is None or 'PRIVATE_T1' not in json.dumps(model) or '250' not in json.dumps(model):
            raise AssertionError('Complete nonoverlapping exon is absent from installed locus')
    auxiliary = root / 'standalone'
    auxiliary.mkdir()
    lookup = auxiliary / 'lookup.ecc'
    lookup_source = auxiliary / 'lookup-normalized.tsv'
    lookup_source.write_text('["PRIVATE_G1"]\t1\t{"gene_id":"PRIVATE_G1","evidence":"synthetic lookup only"}\n')
    builder.java('LookupEccBuilder', 'build', lookup, 'private_lookup', 'v1',
                 stdin=lookup_source)
    builder.java('LookupEccBuilder', 'verify', lookup, '1')
    score = auxiliary / 'conservation.ecc'
    score_source = auxiliary / 'conservation-normalized.tsv'
    score_source.write_text('1\tchr1\t100\t150\t0.2\n1\tchr1\t151\t200\t0.8\n')
    builder.java('ConservationEccBuilder', 'write', score, 'private_score', 'v1', expected['assembly'],
                 stdin=score_source)
    builder.java('VerifyResourceEcc', score, expected['assembly'], '2')
    native = json.loads(builder.java('ConservationEccQuery', score, 'chr1', '120', '180', expected['assembly']).strip().splitlines()[-1])
    if native['assembly'] != expected['assembly'] or native['coveredBases'] != 61 or not math.isclose(native['mean'], 30.2 / 61):
        raise AssertionError(native)
    queries = auxiliary / 'score-queries.tsv'
    queries.write_text('positive\tchr1\t120\t180\tparser_interval_inclusive\nnegative\tchr1\t10000\t10060\tparser_interval_inclusive\n')
    batch = auxiliary / 'score-results.tsv'
    builder.java('ConservationEccBatch', score, queries, batch, expected['assembly'])
    with batch.open() as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    if rows[0]['status'] != 'SCORED' or rows[1]['status'] != 'NO_COVERAGE' or not math.isclose(float(rows[0]['mean']), native['mean']):
        raise AssertionError(rows)
    save(root / 'verification.json', dict(status='PASSED', resources=runs, vcfBedEquivalent=True,
         knownSvFilters='PASSED', pointBoundary='PASSED', geneLocus='PASSED',
         lookupStorageOnly='PASSED', nativeConservation=native,
         scientificScope='Locally generated synthetic coordinate evidence; not real clinical data or browser acceptance.'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('demo', 'build'):
        command = sub.add_parser(action)
        command.add_argument('--output', type=Path, required=True, help='New directory; existing outputs are never overwritten')
        command.add_argument('--runtime', type=Path, help='Completed annotation runtime; omit to build a new local runtime')
        command.add_argument('--locus-store', type=Path,
                             help='Stable shared gene locus store reused by all generations; default: OUTPUT/gene-locus-store. '
                                  'Keep the website gene-locus-root unchanged so old task references remain readable')
        if action == 'demo':
            command.add_argument('--assembly', choices=ASSEMBLIES, default='GRCh38',
                                 help='Generate independent toy coordinates; never performs liftover')
        if action == 'build':
            command.add_argument('--source', type=Path, required=True)
            command.add_argument('--schema', type=Path, required=True)
            command.add_argument('--category', choices=CATEGORIES, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == 'build':
        schema = json.loads(args.schema.read_text())
        validate_private_schema(schema, args.category)
        if not args.source.is_file():
            raise ValueError('Source file does not exist')
    builder = Builder(args.output, args.runtime, args.locus_store)
    if args.action == 'demo':
        result = demo(builder, args.assembly)
    else:
        builder.build(args.source, schema, args.category)
        result = builder.deployment()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, AssertionError, subprocess.TimeoutExpired) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
