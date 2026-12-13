"""Display source attributes without rewriting immutable reference payloads."""
import json
from urllib.parse import unquote

INTERNAL = {'attributes', 'raw', 'contig', 'contig_rank', 'start', 'end', 'source_record_id'}
# UCSC kent/src/hg/lib/genomicSuperDups.as; optional leading bin is a storage index.
SUPER_DUPS = 'chrom chromStart chromEnd name score strand otherChrom otherStart otherEnd otherSize uid posBasesHit testResult verdict chits ccov alignfile alignL indelN indelS alignB matchB mismatchB transitionsB transversionsB fracMatch fracMatchIndel jcK k2K'.split()


def attribute_object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return None
    return value if isinstance(value, dict) else None


def source_attributes(values):
    """Unwrap the known LiftOver envelope; keep other source objects intact."""
    top = dict(values)
    source = attribute_object(top.get('sourceAttributes'))
    result = source_attributes(source) if source is not None else {}
    if source is not None:
        top.pop('sourceAttributes')
    provenance = attribute_object(top.get('liftover'))
    if provenance is not None:
        top.pop('liftover')
        top = {**{'liftover.'+key: value for key, value in provenance.items()}, **top}
    result.update(top)
    return result


def super_dups_columns(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = value.replace('\\t', '\t').split()
    if not isinstance(value, list):
        return None
    columns = [str(item) for item in value]
    if len(columns) == len(SUPER_DUPS)+1:
        if not columns[0].isdigit():
            return None
        columns = columns[1:]
    if (len(columns) != len(SUPER_DUPS) or not columns[0] or not columns[6]
            or columns[5] not in ('+', '-', '.')
            or not all(columns[i].isdigit() for i in (1, 2, 7, 8))):
        return None
    return columns


def embedded_super_dups_columns(raw):
    if not isinstance(raw, str):
        return None
    prefix = raw.split('\t', 4)
    if len(prefix) != 5 or not prefix[1].isdigit() or not prefix[2].isdigit():
        return None
    columns = super_dups_columns(prefix[4])
    # Legacy typed ECC stores bed1 coordinates + ID before the original UCSC bed0 row.
    if (columns is None or prefix[0] != columns[0] or prefix[3] != columns[3]
            or int(prefix[1]) != int(columns[1])+1 or int(prefix[2]) != int(columns[2])):
        return None
    return columns


def present(record):
    original = record.get('parsedAttributes') or {}
    attrs = source_attributes(original)
    hidden = set(INTERNAL)
    fields = record.get('fields', [])
    field_values = fields if isinstance(fields, dict) else {f.get('field'): f.get('value') for f in fields}
    hidden.update(key for key in ('sourceAttributes', 'liftover') if key not in attrs and
                  (key in original or attribute_object(field_values.get(key)) is not None))
    identity = (record.get('resourceId', '') + ' ' + record.get('resource', '')).lower()
    if (record.get('attributePresentationVersion') != 1 or 'DESC' not in original) and ('dbvar' in identity or 'nstd' in identity) and isinstance(attrs.get('DESC'), str):
        try:
            attrs['DESC'] = unquote(attrs['DESC'], errors='strict')
        except UnicodeDecodeError:
            pass
    if 'segdup' in identity or 'genomicsuperdups' in identity:
        columns = super_dups_columns(attrs.get('sourceColumns'))
        if columns is None:
            columns = super_dups_columns(attrs.get('originalRecord'))
        if columns is None:
            columns = embedded_super_dups_columns(record.get('rawAttributes'))
        if columns is not None:
            for key, value in zip(SUPER_DUPS, columns):
                attrs.setdefault(key, value)
            attrs.pop('originalRecord', None)
        if all(key in attrs for key in SUPER_DUPS):
            attrs.pop('sourceColumns', None)
            hidden.update(('originalRecord', 'sourceColumns'))
    record['parsedAttributes'] = {k: v for k, v in attrs.items() if k not in INTERNAL}
    record['fields'] = ({k: v for k, v in fields.items() if k not in hidden} if isinstance(fields, dict)
                        else [f for f in fields if f.get('field') not in hidden])
    record['attributePresentationVersion'] = 1
    return record
