"""Build a compact membership index from a complete, pinned Open Targets snapshot."""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree

RELEASE = '26.09'
BASE = 'https://open-targets-public-data-releases.s3.amazonaws.com/'
SOURCES = ('eva', 'genomics_england')
POLICY = 'germline-eva-pathogenic-reviewed-or-panelapp-green-v1'


def build(cache, output):
    import pyarrow.parquet as parquet

    files = {}
    for table in (*(f'evidence_{source}' for source in SOURCES), 'target'):
        prefix = f'platform/{RELEASE}/output/{table}/'
        with urlopen(BASE + '?list-type=2&prefix=' + prefix, timeout=60) as response:
            listing = ElementTree.fromstring(response.read())
        if listing.findtext('{*}IsTruncated') != 'false':
            raise ValueError('Incomplete release listing: ' + table)
        entries = [entry for entry in listing.findall('{*}Contents')
                   if entry.findtext('{*}Key').endswith('.parquet')]

        def fetch(entry):
            key = entry.findtext('{*}Key')
            destination = cache / table / Path(key).name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                part = destination.with_suffix('.partial')
                for attempt in range(3):
                    try:
                        with urlopen(BASE + key, timeout=240) as response, part.open('wb') as stream:
                            while block := response.read(1024 * 1024):
                                stream.write(block)
                        break
                    except Exception:
                        part.unlink(missing_ok=True)
                        if attempt == 2:
                            raise
                part.replace(destination)
            digest = hashlib.sha256()
            size = 0
            with destination.open('rb') as stream:
                while block := stream.read(1024 * 1024):
                    size += len(block)
                    digest.update(block)
            etag = entry.findtext('{*}ETag').strip('"')
            if size != int(entry.findtext('{*}Size')):
                raise ValueError('Release object failed integrity check: ' + key)
            if '-' not in etag:
                md5 = hashlib.md5(usedforsecurity=False)
                with destination.open('rb') as stream:
                    while block := stream.read(1024 * 1024):
                        md5.update(block)
                if md5.hexdigest() != etag:
                    raise ValueError('Release object failed ETag check: ' + key)
            return destination, {'key': key, 'sha256': digest.hexdigest(), 'bytes': size}

        with ThreadPoolExecutor(max_workers=6) as workers:
            files[table] = dict(workers.map(fetch, entries))
        if not files[table]:
            raise ValueError('Missing release table: ' + table)

    supported = set()
    counts = {}
    for source in SOURCES:
        pairs = set()
        for path in files[f'evidence_{source}']:
            columns = ['targetId', 'diseaseId', 'datasourceId', 'confidence']
            if source == 'eva':
                columns.append('clinicalSignificances')
            for row in parquet.read_table(path, columns=columns).to_pylist():
                gene, disease = row['targetId'], row['diseaseId']
                if row['datasourceId'] != source or not gene or not disease:
                    raise ValueError('Invalid evidence row in ' + source)
                confidence = (row['confidence'] or '').lower()
                if source == 'eva':
                    significance = {value.lower() for value in row['clinicalSignificances'] or []}
                    accepted = (
                        bool(significance & {'pathogenic', 'likely pathogenic'})
                        and confidence in {
                            'criteria provided, single submitter',
                            'criteria provided, multiple submitters, no conflicts',
                            'reviewed by expert panel',
                            'practice guideline',
                        }
                    )
                else:
                    accepted = confidence == 'green'
                if accepted:
                    pairs.add(gene)
        counts[source] = len(pairs)
        supported.update(pairs)
    genes = supported
    all_targets = set()
    hgnc_targets = defaultdict(set)
    for path in files['target']:
        for row in parquet.read_table(path, columns=['id', 'dbXrefs']).to_pylist():
            all_targets.add(row['id'])
            for ref in row['dbXrefs'] or []:
                if ref['source'] == 'HGNC' and re.fullmatch(r'(?:HGNC:)?[0-9]+', ref['id'] or ''):
                    hgnc_targets[ref['id'].removeprefix('HGNC:')].add(row['id'])
    if not genes or any(not re.fullmatch(r'ENSG[0-9]+', gene) or gene not in all_targets for gene in genes):
        raise ValueError('Evidence targets differ from the same-release Ensembl dictionary')
    aliases = {key: next(iter(ids)) for key, ids in hgnc_targets.items() if len(ids) == 1 and ids <= genes}
    snapshot = {'release': RELEASE, 'policy': POLICY, 'license': 'CC0-1.0',
                'geneCountBySource': counts,
                'includedEvidence': {
                    'eva': 'germline EVA records with pathogenic/likely pathogenic significance and criteria-provided or higher review confidence',
                    'genomics_england': 'PanelApp green rating',
                },
                'excludedSources': ['clingen', 'gene2phenotype', 'eva_somatic', 'gwas_credible_sets'],
                'sources': [item for table in files.values() for item in table.values()]}
    output.write_text(json.dumps({'snapshot': snapshot, 'ensembl': sorted(genes), 'hgnc': sorted(aliases),
                                  'hgncToEnsembl': dict(sorted(aliases.items()))},
                                 indent=2) + '\n', encoding='utf-8')
    print(f'{len(genes)} Ensembl IDs, {len(aliases)} HGNC aliases; included by source: {counts}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.cache, args.output)
