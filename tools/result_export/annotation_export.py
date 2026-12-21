"""Projection of complete reference matches into ordered, lossless TSV cells."""
import json
from collections import OrderedDict
from pathlib import Path

from .object_store import detail_record
from .reference_attributes import present

RECORD_FIELDS = ('ID', 'CHROM', 'START', 'END', 'SVTYPE')
SCORE_FIELDS = ('mean', 'min', 'max', 'coverage', 'coveredBases', 'status', 'start', 'end', 'rule')


def attributes(record):
    record = present(dict(record))
    fields = record.get('fields') or []
    result = dict(fields) if isinstance(fields, dict) else {f['field']: f.get('value') for f in fields}
    result.pop('attributes', None)
    result.update(record.get('parsedAttributes') or {})
    coords = record.get('referenceCoordinates') or {}
    result.update(ID=record.get('recordId'), CHROM=coords.get('chrom'), START=coords.get('start'),
                  END=coords.get('end'), SVTYPE=record.get('referenceType') or result.get('SVTYPE'))
    return result


def separator_value(request):
    separator = request.get('separator', ',')
    if not isinstance(separator, str) or not 1 <= len(separator) <= 8 or any(ord(c) < 32 or ord(c) == 127 or c == '\\' for c in separator):
        raise ValueError('Separator must contain 1–8 printable characters, excluding backslash')
    return separator


def list_token(value, separator):
    if value is None or value == '':
        return '.'
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':')) if isinstance(value, (dict, list, bool)) else str(value)
    # Escape within each source value before joining records. Allelic commas stay inside their record.
    return ''.join('\\t' if c == '\t' else '\\r' if c == '\r' else '\\n' if c == '\n'
                   else '\\' + c if c == '\\' or c in separator else c for c in text)


class Projection:
    def __init__(self, db, database, request, repository=None, score_source=None):
        from .export_results import hit_sql
        self.db, self.root, self.repository = db, Path(database).resolve().parent, repository
        self.hit_condition,self.hit_values=hit_sql(request.get('filters') or {})
        self.registry = None
        self.separator = separator_value(request)
        self.columns = request.get('annotationColumns', [])
        if not isinstance(self.columns, list) or len(self.columns) > 100:
            raise ValueError('Select at most 100 annotation attributes')
        resources = {rid: json.loads(text) for rid, text in db.execute('SELECT resource_id,json FROM resources')} if self.columns else {}
        self.score_ids = {r['id'] for r in score_source['resources']} if score_source else set()
        if score_source:
            db.execute('ATTACH DATABASE ? AS export_scores', (Path(score_source['path']).resolve().as_uri()+'?mode=ro',))
            resources.update({r['id']: r for r in score_source['resources']})
        self.headers, self.by_resource = [], OrderedDict()
        for item in self.columns:
            if not isinstance(item, dict) or set(item) != {'resourceId', 'attribute'}:
                raise ValueError('Each annotation column requires resourceId and attribute')
            rid, field = item['resourceId'], item['attribute']
            if not isinstance(rid, str) or rid not in resources:
                raise ValueError('Unknown annotation resource: ' + str(rid))
            if not isinstance(field, str) or not field.strip() or len(field) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in field):
                raise ValueError('Invalid annotation attribute')
            resource = resources[rid]
            label = resource.get('label') or resource.get('name') or rid
            header = label + '@' + field
            if any(ord(c) < 32 or ord(c) == 127 for c in header) or header in self.headers:
                raise ValueError('Duplicate or invalid annotation column: ' + header)
            self.headers.append(header)
            self.by_resource.setdefault(rid, []).append(field)
        self.cache, self.cache_bytes = OrderedDict(), 0
        self.detail_reader = None

    def detail(self, compact):
        if compact.get('sharedRef'):
            if self.registry is None:
                import sys
                local = Path(__file__).resolve().parents[1] / 'local'
                if str(local) not in sys.path:
                    sys.path.insert(0, str(local))
                from svlink_local.registry import Registry
                if not self.repository:
                    raise ValueError('Installed resource registry required for reference attributes')
                self.registry = Registry(self.repository)
            ref = compact['sharedRef']
            if self.detail_reader is None:
                self.detail_reader = self.registry.detail_session()
            return {**self.detail_reader.detail(ref['packageDigest'], ref['recordKey']), **compact}
        return detail_record(self.root, compact)

    def __enter__(self):return self

    def close(self):
        if self.detail_reader is not None:self.detail_reader.close()

    def __exit__(self,*args):self.close()

    def project(self, compact, fields):
        key = compact['recordKey']
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key][0]
        source = attributes(compact if all(f in RECORD_FIELDS for f in fields) else self.detail(compact))
        projected = {f: list_token(source.get(f), self.separator) for f in fields}
        size = len(json.dumps(projected).encode('utf-8')) + len(key) + 256
        while self.cache and self.cache_bytes + size > 16 * 1024 * 1024:
            _, (_, old_size) = self.cache.popitem(last=False)
            self.cache_bytes -= old_size
        if size <= 16 * 1024 * 1024:
            self.cache[key] = projected, size
            self.cache_bytes += size
        return projected

    def row(self, variant_key):
        cells = {}
        # Collapse repeat sub-event links to the same reference identity, never equal values.
        for rid, fields in self.by_resource.items():
            if rid in self.score_ids:
                row = self.db.execute('SELECT json FROM export_scores.scores WHERE variant_key=? AND track=?', (variant_key, rid)).fetchone()
                source = json.loads(row[0]) if row else {}
                for field in fields:
                    cells[rid, field] = list_token(source.get(field), self.separator)
                continue
            records = self.db.execute('''SELECT r.json FROM hits h
                JOIN reference_records r ON r.record_key=h.record_key
                WHERE h.variant_key=? AND ('''+self.hit_condition+''') AND r.resource_id=?
                GROUP BY r.record_key
                ORDER BY coalesce(json_extract(r.json,'$.sourceEccRow'),json_extract(r.json,'$.occurrence')) IS NULL,
                CAST(coalesce(json_extract(r.json,'$.sourceEccRow'),json_extract(r.json,'$.occurrence'),0) AS INTEGER),r.record_key''', (variant_key, *self.hit_values, rid))
            values = {field: [] for field in fields}
            for text, in records:
                projected = self.project(json.loads(text), fields)
                for field in fields:
                    values[field].append(projected[field])
            for field in fields:
                cells[rid, field] = self.separator.join(values[field]) if values[field] else '.'
        return [cells[c['resourceId'], c['attribute']] for c in self.columns]


def export_fields(database, repository=None, score_source=None):
    from .export_results import connect, license_preflight
    license_preflight(database, 'detail', repository)
    result = []
    with connect(database) as db, Projection(db, database, {}, repository) as projection:
        for rid, text in db.execute('SELECT resource_id,json FROM resources ORDER BY resource_id'):
            resource = json.loads(text)
            names = set(RECORD_FIELDS) | set(resource.get('exportAttributes') or [])
            complete = 'exportAttributes' in resource
            if not complete:
                for value, in db.execute('SELECT json FROM reference_records WHERE resource_id=? LIMIT 16', (rid,)):
                    names.update(attributes(projection.detail(json.loads(value))))
            names.discard('attributes'); names.discard('')
            result.append(dict(resourceId=rid, label=resource.get('label') or resource.get('name') or rid,
                attributes=sorted(names), complete=complete))
    if score_source:
        result.extend(dict(resourceId=r['id'],label=r['label'],attributes=list(SCORE_FIELDS),complete=True)
                      for r in score_source['resources'])
    return result
