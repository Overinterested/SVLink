"""Classify source records for SV-level gene evidence filters."""

import json
import re
from functools import lru_cache
from pathlib import Path

PROTEIN_CODING = 'protein_coding'
OPEN_TARGETS = 'open_targets_disease'
KINDS = (PROTEIN_CODING, OPEN_TARGETS)


@lru_cache(maxsize=1)
def load_index():
    path = Path(__file__).with_name('open-targets-genes.json')
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    for name, pattern in (('ensembl', r'ENSG[0-9]+'), ('hgnc', r'[0-9]+')):
        ids = data[name]
        if not ids or len(set(ids)) != len(ids) or any(not re.fullmatch(pattern, value) for value in ids):
            raise ValueError('Invalid Open Targets identifiers: ' + name)
        data[name] = frozenset(ids)
    aliases = data['hgncToEnsembl']
    if aliases.keys() != data['hgnc'] or not set(aliases.values()) <= data['ensembl']:
        raise ValueError('Invalid Open Targets HGNC mapping')
    if not data['snapshot']['release'] or data['snapshot']['policy'] != 'germline-eva-pathogenic-reviewed-or-panelapp-green-v1':
        raise ValueError('Invalid Open Targets snapshot metadata')
    return data


def evidence_types(resource):
    if resource.get('category') != 'gene':
        return ()
    return KINDS if load_index() else (PROTEIN_CODING,)


def classify_record(record, resource):
    kinds = evidence_types(resource)
    if not kinds:
        return ()
    attrs = record.get('parsedAttributes') or {}
    fields = record.get('fields') or {}
    if isinstance(fields, list):
        fields = {field['field']: field.get('value') for field in fields}

    def matches(key, value):
        return any(str(source.get(key)).strip() == value for source in (attrs, fields))

    result = []
    if any(matches(key, PROTEIN_CODING) for key in ('gene_type', 'gene_biotype')):
        result.append(PROTEIN_CODING)
    if OPEN_TARGETS in kinds and matches_open_targets(record, attrs, load_index()):
        result.append(OPEN_TARGETS)
    return tuple(result)


def matches_open_targets(record, attrs, index):
    return open_targets_id(record, attrs, index) is not None


def open_targets_id(record, attrs, index):
    target = resolve_target(record, attrs, index)
    return None if target == 'ambiguous' else target


def resolve_target(record, attrs, index):
    ensembl = {match[1] for value in (record.get('geneId'), attrs.get('gene_id'))
               if (match := re.fullmatch(r'(ENSG[0-9]+)(?:\.[0-9]+)?', str(value)))}
    hgnc = set(re.findall(r'(?:^|;)\s*db_xref(?:\s+"|=)(?:HGNC:)+([0-9]+)(?="|[,;\s]|$)',
                          record.get('rawAttributes') or ''))
    identifiers = [str(attrs.get('hgnc_id')), *str(attrs.get('db_xref', '')).split(',')]
    hgnc.update(match[1] for value in identifiers
                if (match := re.fullmatch(r'(?:HGNC:)+([0-9]+)', value.strip())))
    if len(hgnc) > 1 or len(ensembl) > 1:
        return 'ambiguous'
    mapped = index['hgncToEnsembl'].get(next(iter(hgnc), None))
    if ensembl:
        target = next(iter(ensembl))
        if mapped and mapped != target:
            return 'ambiguous'
        return target if target in index['ensembl'] else None
    return mapped


def target_fields(record, attrs, index):
    target = resolve_target(record, attrs, index)
    if target == 'ambiguous':
        return {'openTargetsGeneIdStatus': target}
    return {'openTargetsGeneId': target} if target else {}


def merge_target(gene, record):
    target = record.get('openTargetsGeneId')
    ambiguous = record.get('openTargetsGeneIdStatus') == 'ambiguous'
    if (not target and not ambiguous) or gene.get('openTargetsGeneIdStatus') == 'ambiguous':
        return
    if ambiguous or gene.get('openTargetsGeneId', target) != target:
        gene.pop('openTargetsGeneId', None)
        gene['openTargetsGeneIdStatus'] = 'ambiguous'
    else:
        gene['openTargetsGeneId'] = target


def empty_index(resources):
    return {kind: set() for resource in resources for kind in evidence_types(resource)
            if resource.get('status') in ('SUCCEEDED', 'SUCCEEDED_ZERO_HITS')}


def write_index(output, index, snapshot=None):
    path = output / 'assets' / 'gene-evidence.js'
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({kind: sorted(keys) for kind, keys in sorted(index.items())},
                         separators=(',', ':')).replace('</', '<\\/')
    script = 'window.__SVLINK_GENE_EVIDENCE__=' + payload + ';\n'
    if OPEN_TARGETS in index and snapshot:
        metadata = json.dumps(snapshot, separators=(',', ':')).replace('</', '<\\/')
        script += 'window.__SVLINK_OPEN_TARGETS_SNAPSHOT__=' + metadata + ';\n'
    path.write_text(script, encoding='utf-8')


def index_saved_report(output):
    """Recover evidence for the fixed example from its complete saved relation and detail shards."""
    resources = json.loads((output / 'data/resources.json').read_text(encoding='utf-8'))
    index = empty_index(resources)
    details = {}
    indexed_sources = set()
    entity_path = output / 'assets' / 'entities-data.js'
    prefix = 'window.__SVLINK_ENTITIES__='
    entity_text = entity_path.read_text(encoding='utf-8').strip()
    if not entity_text.startswith(prefix):
        raise ValueError('Invalid saved gene entity asset')
    entities = json.loads(entity_text[len(prefix):].removesuffix(';'))
    genes = {gene['id']: gene for gene in entities['genes']}
    snapshot = load_index()
    if snapshot:
        for gene in genes.values():
            gene.pop('openTargetsGeneId', None)
            gene.pop('openTargetsGeneIdStatus', None)
    for resource in resources:
        if not evidence_types(resource) or resource.get('status') != 'SUCCEEDED':
            continue
        indexed_sources.add(resource['id'])
        for path in (output / 'assets/annotation-details' / resource['id']).glob('*.js'):
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    if not line.startswith('window.__SVLINK_ANNOTATION_DETAILS__['):
                        continue
                    encoded = line.split(']=', 1)[1].strip().removesuffix(';')
                    record = json.loads(encoded)
                    attrs = record.get('parsedAttributes') or {}
                    gene_id = re.sub(r'\.\d+$', '', str(record.get('geneId') or attrs.get('gene_id') or attrs.get('gene') or ''))
                    details[record['recordKey']] = (gene_id, classify_record(record, resource))
                    if snapshot and gene_id in genes:
                        merge_target(genes[gene_id], target_fields(record, attrs, snapshot))
    for path in (output / 'assets/variants').glob('*.js'):
        chunk = json.loads(path.read_text(encoding='utf-8').split(']=', 1)[1].strip().removesuffix(';'))
        for variant_key, variant in chunk.items():
            for hit in variant['annotations']:
                if hit.get('retained') is not True:
                    continue
                if hit.get('resourceId') in indexed_sources and hit['detailKey'] not in details:
                    raise ValueError('Missing gene evidence detail: ' + hit['detailKey'])
                gene_id, kinds = details.get(hit['detailKey'], (None, ()))
                for kind in kinds:
                    if kind == OPEN_TARGETS and not genes.get(gene_id, {}).get('openTargetsGeneId'):
                        continue
                    index[kind].add(variant_key)
    write_index(output, index, snapshot['snapshot'] if snapshot else None)
    entity_path.write_text(prefix + json.dumps(entities, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/') + ';', encoding='utf-8')
    overview_path = output / 'data/overview.json'
    overview = json.loads(overview_path.read_text(encoding='utf-8'))
    overview['geneEvidenceAvailable'] = sorted(index)
    if OPEN_TARGETS in index:
        overview['openTargetsEvidence'] = load_index()['snapshot']
    else:
        overview.pop('openTargetsEvidence', None)
    overview_path.write_text(json.dumps(overview, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {kind: len(keys) for kind, keys in index.items()}
