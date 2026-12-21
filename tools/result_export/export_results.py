#!/usr/bin/env python3
"""Bounded, server-side exports of immutable task indexes. No genotype data."""
import argparse
from contextlib import closing, contextmanager
import csv
import gzip
import hashlib
import json
import math
import os
import shutil
import sqlite3
import zipfile
from pathlib import Path

BASE_COLUMNS = {'variantKey': 'Input record key', 'id': 'SV ID', 'chrom': 'Contig',
                'start': 'Start', 'end': 'End', 'type': 'SV type', 'length': 'Length (bp)',
                'af': 'Input AF', 'carrierCount': 'Carriers', 'genes': 'Reference genes'}
FILTERS = {'chrom', 'svType', 'minLength', 'maxLength', 'minAf', 'maxAf', 'afMissing',
           'gene', 'resource', 'resourceQuery', 'annotatedOnly', 'query', 'requireTypeMatch',
           'minOverlapBp', 'minInputFraction', 'minReferenceFraction', 'minReciprocalOverlap',
           'geneEvidence'}


def like(value):
    return '%' + str(value).lower().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def hit_sql(filters, include_filtered=False):
    """The current UI relationship predicate; explicit all-candidate exports bypass it."""
    if include_filtered:
        return '1=1', []
    overrides=any(filters.get(k) is not None for k in ('requireTypeMatch','minOverlapBp','minInputFraction','minReferenceFraction','minReciprocalOverlap'))
    clauses, values = ([] if overrides else ['h.retained=1']), []
    if filters.get('resource'):
        clauses.append('(lower(r.resource_id)=lower(?) OR lower(r.resource)=lower(?))')
        values.extend([filters['resource']] * 2)
    if filters.get('resourceQuery'):
        clauses.append("(lower(r.record_id) LIKE ? ESCAPE '\\' OR lower(r.json) LIKE ? ESCAPE '\\')")
        values.extend([like(filters['resourceQuery'])] * 2)
    metrics=[]
    if filters.get('requireTypeMatch'):
        metrics.append('h.type_match=1')
    for name,column in [('minOverlapBp','h.bp'),('minInputFraction','h.input_fraction'),
                        ('minReferenceFraction','h.reference_fraction'),('minReciprocalOverlap','h.reciprocal_overlap')]:
        if filters.get(name) is not None:
            metrics.append(column+'>=?' if name=='minOverlapBp' else '('+column+' IS NULL OR '+column+'>=?)')
            values.append(filters[name])
    if metrics:
        clauses.append("(r.resource_id NOT IN (SELECT resource_id FROM resources WHERE json_extract(json,'$.category')='known_sv') OR ("+' AND '.join(metrics)+'))')
    return ' AND '.join(clauses) or '1=1', values


def filter_sql(filters):
    if set(filters) - FILTERS:
        raise ValueError('Unsupported filters: ' + ', '.join(sorted(set(filters) - FILTERS)))
    clauses, values = [], []
    for name in ('minLength', 'maxLength', 'minAf', 'maxAf', 'minOverlapBp',
                 'minInputFraction', 'minReferenceFraction', 'minReciprocalOverlap'):
        value = filters.get(name)
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError('Invalid filter: ' + name)
            if name not in ('minLength', 'maxLength', 'minOverlapBp') and value > 1:
                raise ValueError(name + ' must be in [0,1]')
    for name in ('afMissing', 'annotatedOnly', 'requireTypeMatch'):
        if filters.get(name) is not None and not isinstance(filters[name], bool):
            raise ValueError(name + ' must be boolean')
    for lower, upper in [('minLength', 'maxLength'), ('minAf', 'maxAf')]:
        if filters.get(lower) is not None and filters.get(upper) is not None and filters[lower] > filters[upper]:
            raise ValueError(lower + ' exceeds ' + upper)
    for name, column in [('chrom', 'v.chrom'), ('svType', 'v.type')]:
        if filters.get(name):
            clauses.append('lower(' + column + ')=lower(?)')
            values.append(str(filters[name]))
    for name, column, comparison in [('minLength', 'v.length', '>='), ('maxLength', 'v.length', '<='),
                                      ('minAf', 'v.af', '>='), ('maxAf', 'v.af', '<=')]:
        if filters.get(name) is not None:
            clauses.append(column + comparison + '?')
            values.append(filters[name])
    if filters.get('afMissing'):
        clauses.append('v.af IS NULL')
    if filters.get('gene'):
        clauses.append("EXISTS(SELECT 1 FROM variant_genes g JOIN genes e ON e.gene_id=g.gene_id WHERE g.variant_key=v.variant_key AND (lower(g.gene_id) LIKE ? ESCAPE '\\' OR lower(json_extract(e.json,'$.symbol')) LIKE ? ESCAPE '\\'))")
        values.extend([like(filters['gene'])] * 2)
    evidence = filters.get('geneEvidence')
    if evidence is not None:
        if evidence not in ('protein_coding', 'open_targets_disease'):
            raise ValueError('Unsupported gene evidence filter')
        clauses.append('EXISTS(SELECT 1 FROM variant_gene_evidence ge WHERE ge.variant_key=v.variant_key AND ge.evidence=?)')
        values.append(evidence)
    if filters.get('query'):
        clauses.append("(lower(v.id) LIKE ? ESCAPE '\\' OR lower(v.chrom||':'||v.start||'-'||v.end) LIKE ? ESCAPE '\\' OR EXISTS(SELECT 1 FROM variant_genes g JOIN genes e ON e.gene_id=g.gene_id WHERE g.variant_key=v.variant_key AND lower(e.json) LIKE ? ESCAPE '\\'))")
        values.extend([like(filters['query'])] * 3)
    if filters.get('annotatedOnly') or any(filters.get(name) is not None for name in ('resource', 'resourceQuery', 'requireTypeMatch', 'minOverlapBp', 'minInputFraction', 'minReferenceFraction', 'minReciprocalOverlap')):
        hit_condition, hit_values = hit_sql(filters)
        clauses.append('v.variant_key IN (SELECT h.variant_key FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE ' + hit_condition + ')')
        values.extend(hit_values)
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), values


def validate_columns(columns):
    columns = columns or ['variantKey', 'id', 'chrom', 'start', 'end', 'type', 'length', 'af', 'genes']
    for column in columns:
        if column not in BASE_COLUMNS and not column.startswith(('resource:', 'resource-')):
            raise ValueError('Unsupported export column: ' + column)
    return list(dict.fromkeys(columns))


@contextmanager
def connect(database):
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)) as db,db:
        yield db


def select_variant_keys(db, condition, request):
    evidence = (request.get('filters') or {}).get('geneEvidence')
    if evidence is not None:
        overview = db.execute("SELECT json FROM metadata WHERE key='overview'").fetchone()
        if not overview or evidence not in json.loads(overview[0]).get('geneEvidenceAvailable', []):
            raise ValueError('Gene evidence is unavailable for this task')
    keys=request.get('variantKeys')
    if keys is None:return condition
    if not isinstance(keys,list) or len(keys)>50000 or any(not isinstance(k,str) or not k or len(k)>256 for k in keys):
        raise ValueError('variantKeys must contain at most 50000 input record keys')
    db.execute('CREATE TEMP TABLE export_keys(key TEXT PRIMARY KEY)')
    db.executemany('INSERT OR IGNORE INTO export_keys VALUES(?)',((key,) for key in keys))
    if db.execute('SELECT 1 FROM export_keys k WHERE NOT EXISTS(SELECT 1 FROM variants v WHERE v.variant_key=k.key) LIMIT 1').fetchone():
        raise ValueError('Selected input record keys do not belong to this task')
    return condition+(' AND ' if condition else ' WHERE ')+'v.variant_key IN (SELECT key FROM export_keys)'


def spreadsheet_cell(value):
    text = str(value if value is not None else '').replace('\t', ' ').replace('\r', ' ').replace('\n', ' ')
    return "'" + text if text.startswith(('=', '+', '@')) else text


def license_preflight(database, scope, repository=None):
    """Shared results require installed policy; legacy task-local exports retain their earlier contract."""
    with connect(database) as db:
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        has_shared='reference_records' in tables and db.execute("SELECT 1 FROM reference_records WHERE json_extract(json,'$.sharedRef') IS NOT NULL LIMIT 1").fetchone() is not None
        if 'metadata' not in tables:
            if has_shared:raise ValueError('Shared result manifest is missing')
            return
        row=db.execute("SELECT json FROM metadata WHERE key='manifest'").fetchone()
        manifest=json.loads(row[0]) if row else {}
        if manifest.get('storageSchemaVersion') not in (4,5):
            if has_shared:raise ValueError('Shared result manifest is missing or incompatible')
            return
        resources=[json.loads(row[0]) for row in db.execute('SELECT json FROM resources')]
    import sys
    local=Path(__file__).resolve().parents[1]/'local'
    if str(local) not in sys.path:sys.path.insert(0,str(local))
    from svlink_local.registry import Registry
    from svlink_local.replay import redistribution_gate
    registry=Registry(repository) if repository else None
    redistribution_gate(registry,resources,scope)
    if scope=='portable':
        redistribution_gate(registry,resources,'detail');redistribution_gate(registry,resources,'locus')


RELATION_COLUMNS=('variantKey','resourceId','recordKey','recordId','subEvent','bp','inputFraction','referenceFraction','reciprocalOverlap','metricStatus','typeMatch','retained','filterReasons')


def export_associations(database,output,fmt,request,repository=None):
    """One row per relationship occurrence, retaining repeated sub-events and source identities."""
    from .annotation_export import Projection
    if fmt not in ('tsv','tsv.gz','jsonl'):raise ValueError('Unsupported association format')
    if not isinstance(request.get('includeFiltered',False),bool) or not isinstance(request.get('includeAttributes',False),bool):raise ValueError('Association flags must be boolean')
    license_preflight(database,'detail' if request.get('includeAttributes') or request.get('annotationColumns') else 'summary',repository)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    target=output/('variants.'+fmt);temporary=output/(fmt+'.partial')
    condition,values=filter_sql(request.get('filters') or {})
    hit_condition,hit_values=hit_sql(request.get('filters') or {},request.get('includeFiltered',False))
    opener=gzip.open if fmt=='tsv.gz' else open;count=0
    with connect(database) as db,Projection(db,database,request,repository) as projection,opener(temporary,'wt',encoding='utf-8',newline='') as stream:
        condition=select_variant_keys(db,condition,request)
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        headers=list(RELATION_COLUMNS)+projection.headers+(['referenceAttributes'] if request.get('includeAttributes') else [])
        if len(headers)!=len(set(headers)):raise ValueError('Duplicate association columns')
        if fmt!='jsonl':writer.writerow(headers)
        for key, in db.execute('SELECT v.variant_key FROM variants v'+condition+' ORDER BY v.ordinal',values):
            sql="SELECT r.resource_id,r.record_key,r.record_id,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status,h.type_match,h.retained,h.filter_reasons,r.json FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND ("+hit_condition+') ORDER BY r.resource_id,r.record_key,h.sub_event'
            for row in db.execute(sql,(key,*hit_values)):
                record=dict(zip(RELATION_COLUMNS,(key,*row[:-1])));compact=json.loads(row[-1]);rid=row[0]
                projected=projection.project(compact,projection.by_resource[rid]) if rid in projection.by_resource else {}
                for column,header in zip(projection.columns,projection.headers):record[header]=projected.get(column['attribute']) if column['resourceId']==rid else None
                if request.get('includeAttributes'):
                    full=projection.detail(compact).copy()
                    for field in ('objectRef','sharedRef','detailAsset'):full.pop(field,None)
                    record['referenceAttributes']=full
                if fmt=='jsonl':stream.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n')
                else:writer.writerow([spreadsheet_cell(json.dumps(record[h],ensure_ascii=False,separators=(',',':')) if isinstance(record.get(h),(dict,list)) else record.get(h)) for h in headers])
                count+=1
    os.replace(temporary,target)
    (output/'manifest.json').write_text(json.dumps(dict(format=fmt,scope='relationship_occurrences',relationshipCount=count,request=request),indent=2))
    return target


def export_table(database, output, fmt, request, repository=None, score_source=None):
    if request.get('mode')=='associations':return export_associations(database,output,fmt,request,repository)
    license_preflight(database,'detail' if request.get('annotationColumns') else 'summary',repository)
    if fmt not in ('tsv', 'tsv.gz', 'jsonl'):
        raise ValueError('Unsupported table format')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    columns = validate_columns(request.get('columns'))
    condition, values = filter_sql(request.get('filters') or {})
    temporary, target = output / (fmt + '.partial'), output / ('variants.' + fmt)
    from .annotation_export import Projection
    opener = gzip.open if fmt == 'tsv.gz' else open
    with connect(database) as db, opener(temporary, 'wt', encoding='utf-8', newline='') as stream, Projection(db, database, request, repository, score_source) as projection:
        condition=select_variant_keys(db,condition,request)
        total = db.execute('SELECT count(*) FROM variants v' + condition, values).fetchone()[0]
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        if fmt in ('tsv', 'tsv.gz'):
            headers = [BASE_COLUMNS.get(c, c.split(':', 1)[-1] if c.startswith('resource:') else c[9:]) for c in columns] + projection.headers
            if len(headers) != len(set(headers)):
                raise ValueError('Duplicate output column names')
            writer.writerow(headers)
        cursor = db.execute('SELECT v.variant_key,v.json FROM variants v' + condition + ' ORDER BY v.ordinal', values)
        count = 0
        for key, text in cursor:
            variant = json.loads(text)
            record = {column: variant.get(column) for column in columns if column in BASE_COLUMNS}
            if 'genes' in columns:
                record['genes'] = '; '.join(row[0] for row in db.execute("SELECT DISTINCT coalesce(json_extract(g.json,'$.symbol'),vg.gene_id) FROM variant_genes vg LEFT JOIN genes g ON g.gene_id=vg.gene_id WHERE vg.variant_key=?", (key,)))
            selected_resources = [column for column in columns if column.startswith(('resource:', 'resource-'))]
            for column in selected_resources:
                name = column[9:]
                record[column] = '; '.join(row[0] for row in db.execute('SELECT DISTINCT r.record_id FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND ('+projection.hit_condition+') AND (r.resource=? OR r.resource_id=?) ORDER BY r.record_id', (key, *projection.hit_values, name, name)))
            annotation_values = projection.row(key)
            if fmt in ('tsv', 'tsv.gz'):
                writer.writerow([spreadsheet_cell(value) for value in [*[record.get(column) for column in columns], *annotation_values]])
            else:
                record.update(zip(projection.headers, annotation_values))
                stream.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n')
            count += 1
        if count != total:
            raise RuntimeError('Export record count mismatch')
    os.replace(temporary, target)
    (output / 'manifest.json').write_text(json.dumps({'format': fmt, 'inputRecordCount': total, 'request': request, 'scope': 'filtered_variants', 'genotypesIncluded': False,
        'annotationOrder': 'sourceEccRow (or source occurrence) ascending, recordKey tie-break; unique reference identity',
        'missingValue': '.', 'separator': projection.separator, 'listEscaping': 'Backslash escapes backslash, each separator character, tab (\\t), CR (\\r), LF (\\n). Repeated values are preserved.',
        'supplementalScores': str(score_source['path']) if score_source else None}, indent=2))
    return target


def export_html(database, output, request, repository=None):
    license_preflight(database,'portable',repository)
    from .build_full_report import schema, finish_indexes, offline_assets
    from .refresh_report_assets import refresh
    database, output = Path(database).resolve(), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    selected = output / 'selected.sqlite.partial'
    if selected.exists():
        raise ValueError('Unfinished HTML export already exists; use a new export directory')
    condition, values = filter_sql(request.get('filters') or {})
    hit_condition, hit_values = hit_sql(request.get('filters') or {})
    with connect(database) as source:
        selection=select_variant_keys(source,condition,request)
        count = source.execute('SELECT count(*) FROM variants v' + selection, values).fetchone()[0]
        if count > int(os.environ.get('SVLINK_HTML_MAX_VARIANTS', '20000')):
            raise ValueError('HTML export has too many input records; narrow the filters or use streamed TSV/JSONL')
    db = sqlite3.connect(selected)
    try:
        schema(db)
        db.execute('ATTACH DATABASE ? AS source', (str(database),))
        db.execute('INSERT INTO resources SELECT * FROM source.resources')
        db.execute('CREATE TEMP TABLE export_selection(variant_key TEXT PRIMARY KEY)')
        with connect(database) as source:
            selection=select_variant_keys(source,condition,request)
            db.executemany('INSERT INTO export_selection VALUES(?)', source.execute('SELECT v.variant_key FROM variants v' + selection, values))
        db.execute('INSERT INTO variants SELECT v.* FROM source.variants v JOIN export_selection s ON s.variant_key=v.variant_key')
        db.execute('INSERT INTO hits SELECT h.* FROM source.hits h JOIN variants v ON v.variant_key=h.variant_key JOIN source.reference_records r ON r.record_key=h.record_key WHERE '+hit_condition,hit_values)
        hit_count = db.execute('SELECT count(*) FROM hits').fetchone()[0]
        if hit_count > int(os.environ.get('SVLINK_HTML_MAX_HITS', '500000')):
            raise ValueError('HTML export has too many annotation relations; narrow the filters')
        db.execute('INSERT INTO reference_records SELECT r.* FROM source.reference_records r WHERE EXISTS(SELECT 1 FROM hits h WHERE h.record_key=r.record_key)')
        detail_bytes = db.execute("SELECT coalesce(sum(json_extract(json,'$.objectRef.size')),0) FROM reference_records").fetchone()[0]
        if detail_bytes > int(os.environ.get('SVLINK_HTML_MAX_DETAIL_BYTES', str(512 * 1024 * 1024))):
            raise ValueError('HTML reference details exceed the configured byte budget; narrow the filters')
        resources = [json.loads(row[0]) for row in db.execute('SELECT json FROM source.resources')]
        source_manifest_row = db.execute("SELECT json FROM source.metadata WHERE key='manifest'").fetchone()
        source_manifest = json.loads(source_manifest_row[0]) if source_manifest_row else {}
        from .build_full_report import normalized_overview
        overview = normalized_overview(db, source_manifest.get('taskId', 'export'),
                                       source_manifest.get('assembly', {}).get('value', 'Not configured'))
        genes = finish_indexes(db, overview, resources, include_filtered=True)
        source_overview_row = db.execute("SELECT json FROM source.metadata WHERE key='overview'").fetchone()
        source_overview = json.loads(source_overview_row[0]) if source_overview_row else {}
        overview['geneEvidenceAvailable'] = [
            kind for kind in source_overview.get('geneEvidenceAvailable', [])
            if kind in ('protein_coding', 'open_targets_disease')
        ]
        overview.pop('openTargetsEvidence', None)
        if 'open_targets_disease' in overview['geneEvidenceAvailable']:
            overview['openTargetsEvidence'] = source_overview['openTargetsEvidence']
        if overview['geneEvidenceAvailable']:
            db.execute('INSERT OR IGNORE INTO variant_gene_evidence '
                       'SELECT e.* FROM source.variant_gene_evidence e JOIN variants v USING(variant_key)')
        report = output / 'report'
        (report / 'data').mkdir(parents=True, exist_ok=True)
        from .object_store import reference_session
        with reference_session(repository) as reader:
            # Shared members are charged to the same portable-export detail budget.
            if reader is not None:
                shared_bytes=0
                for text, in db.execute('SELECT json FROM reference_records'):
                    ref=json.loads(text).get('sharedRef')
                    if ref:
                        shared_bytes+=reader.compressed_size(ref['packageDigest'],ref['recordKey'])
                if detail_bytes+shared_bytes>int(os.environ.get('SVLINK_HTML_MAX_DETAIL_BYTES',str(512*1024*1024))):raise ValueError('HTML reference details exceed the configured byte budget; narrow the filters')
            offline_assets(db, report, genes, resources, database.parent, reader, include_filtered=True, overview=overview)
        manifest = {**source_manifest, 'analysisScope': {'status': 'filtered', 'description': str(count) + ' input records matching the recorded export filters; not a full-input report.'},
                    'exportRequest': request, 'offlineExplorerAvailable': True, 'offlineScope': 'filtered',
                    'genotypesIncluded': False, 'reportSchemaVersion': 2}
        for name, value in [('overview', overview), ('resources', resources), ('manifest', manifest), ('figures', {})]:
            (report / 'data' / (name + '.json')).write_text(json.dumps(value, ensure_ascii=False, indent=2))
        # Materialize only the selected genes when building a portable report.
        task_export = database.parent / 'export'
        locus_index_file = task_export / 'data/loci-index.json'
        locus_index = json.loads(locus_index_file.read_text()) if locus_index_file.is_file() else {}
        locus_index = locus_index.get('paths', locus_index)
        aliases = {str(g.get(k, '')) for g in genes for k in ('id', 'symbol')}
        chosen = {key: path for key, path in locus_index.items() if key.split('|', 1)[-1] in aliases}
        asset_index = {}
        if source_manifest.get('sharedGeneLoci'):
            from .gene_locus_store import materialize
            from .build_report import write_locus_assets
            models = materialize(os.environ.get('SVLINK_GENE_LOCUS_ROOT'), source_manifest['sharedGeneLoci'], genes, db)
            write_locus_assets({'genes': genes, 'manifest': manifest}, report, models)
            (report / 'data/manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
            selected_index = json.loads((report / 'data/loci-index.json').read_text())['paths']
            asset_index.update({key: 'assets/' + str(Path(value).with_suffix('.js')) for key, value in selected_index.items()})
        for key, relative in chosen.items():
            if isinstance(relative, dict):
                continue
            path = (task_export / 'data' / relative).resolve()
            if not path.is_relative_to((task_export / 'data').resolve()):
                continue
            shared=source_manifest.get('sharedLoci',{}).get(Path(relative).parts[1]) if len(Path(relative).parts)==3 else None
            if not path.is_file() and not shared:
                continue
            asset = 'assets/' + str(Path(relative).with_suffix('.js'))
            original = task_export / asset
            if original.is_file():
                (report / asset).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original, report / asset)
                asset_index[key] = asset
            else:
                # Server reports retain the exact source model once, as JSON.
                # Materialize the browser wrapper only for the requested export.
                (report / asset).parent.mkdir(parents=True, exist_ok=True)
                if path.is_file():text=path.read_text(encoding='utf-8')
                else:
                    from .object_store import reference_session
                    with reference_session(repository) as reader:text=json.dumps(reader.locus(shared,path.stem),separators=(',',':'))
                text=text.replace('</', '<\\/')
                (report / asset).write_text('window.__SVLINK_LOCI__=window.__SVLINK_LOCI__||{};window.__SVLINK_LOCI__[' + json.dumps(asset) + ']=' + text + ';window.__SVLINK_LOCUS__=' + text + ';', encoding='utf-8')
                asset_index[key] = asset
        (report / 'assets/loci-index.js').write_text('window.__SVLINK_LOCUS_INDEX__=' + json.dumps(asset_index) + ';window.__SVLINK_LOCUS_STATUS__={};')
        refresh(report)
        path = output / 'report.zip'
        partial = output / 'report.zip.partial'
        with zipfile.ZipFile(partial, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
            for file in report.rglob('*'):
                if file.is_file():
                    archive.write(file, file.relative_to(report))
        os.replace(partial, path)
        return path
    finally:
        db.close()
        selected.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--format', required=True, choices=['tsv', 'tsv.gz', 'jsonl', 'html'])
    parser.add_argument('--request-json', required=True)
    parser.add_argument('--repository', type=Path)
    args = parser.parse_args()
    request = json.loads(args.request_json)
    path = export_html(args.database, args.output, request, args.repository) if args.format == 'html' else export_table(args.database, args.output, args.format, request, args.repository)
    print(json.dumps({'path': str(path), 'size': path.stat().st_size}))


if __name__ == '__main__':
    main()
