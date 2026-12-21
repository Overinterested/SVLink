"""Small shared-reference projections for point-resource tables, never per-SV copies."""
import json
import re
from collections import OrderedDict
from pathlib import Path
from svlink_report_export.object_store import detail_record, record_prefix

GWAS_FIELDS = ['SNPS', 'DISEASE/TRAIT', 'P-VALUE', 'OR or BETA', 'MAPPED_GENE', 'STUDY ACCESSION']


def is_point_resource(resource):
    kind = str(resource.get('annotationKind') or resource.get('recordKind') or '').lower()
    if kind:
        return kind in ('point', 'snp', 'snv')
    return resource.get('category', '').lower() in ('gwas', 'snp', 'snv', 'point') or bool(re.search(
        r'gwas|dbnsfp|dbsnp', str(resource.get('id') or resource.get('resourceId') or resource.get('label') or ''), re.I))


def table_fields(resource):
    if re.search('gwas', str(resource.get('id', '')) + str(resource.get('category', '')), re.I):
        return GWAS_FIELDS
    return [key for key in resource.get('exportAttributes', [])
            if '@' not in key and key not in ('CHROM', 'START', 'END', 'ID', 'SVTYPE')][:6]


def project(record, resource):
    attrs = record.get('parsedAttributes') or {}
    result = {key: record[key] for key in ('recordKey', 'recordId', 'resourceId', 'referenceCoordinates', 'sourceEccRow') if key in record}
    result['parsedAttributes'] = {key: attrs.get(key) for key in table_fields(resource)}
    return result


def write_assets(connection, output, resources, object_root, reader=None):
    """One compact object per physical source record, grouped into hash-prefix files."""
    for resource in resources:
        if not is_point_resource(resource):
            continue
        resource['annotationKind'] = 'point'
        resource['pointTableFields'] = table_fields(resource)
        rid = resource['id']
        # Resource IDs come from the validated catalog, but keep paths local here too.
        if not re.fullmatch(r'[\w.-]+', rid) or rid in ('.', '..'):
            raise ValueError('Invalid point resource ID')
        directory = Path(output)/'assets/point-records'/rid
        directory.mkdir(parents=True, exist_ok=True)
        streams, written = OrderedDict(), set()
        try:
            for key, text in connection.execute('SELECT record_key,json FROM reference_records WHERE resource_id=? ORDER BY record_key', (rid,)):
                prefix = record_prefix(key)
                if prefix not in streams:
                    if len(streams) >= 16:
                        streams.popitem(last=False)[1].close()
                    streams[prefix] = (directory/(prefix+'.js')).open('a' if prefix in written else 'w', encoding='utf-8')
                    if prefix not in written:
                        streams[prefix].write('window.__SVLINK_POINT_RECORDS__=window.__SVLINK_POINT_RECORDS__||{};\n')
                        written.add(prefix)
                streams.move_to_end(prefix)
                record = detail_record(object_root, json.loads(text),reader)
                record['recordKey'] = key
                streams[prefix].write('window.__SVLINK_POINT_RECORDS__['+json.dumps(key)+']='+
                    json.dumps(project(record, resource), ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')+';\n')
        finally:
            for stream in streams.values():
                stream.close()
        resource['pointTableAvailable'] = True


def refresh(output):
    """Upgrade presentation of an existing full report without recalculating annotation."""
    import sqlite3
    from contextlib import closing
    from svlink_report_export.refresh_report_assets import refresh as refresh_report
    output = Path(output).resolve()
    path = output/'data/resources.json'
    resources = json.loads(path.read_text())
    database = output.parent/'results.sqlite'
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)) as connection:
        write_assets(connection, output, resources, output.parent)
    path.write_text(json.dumps(resources, ensure_ascii=False, indent=2)+'\n')
    refresh_report(output)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    refresh(parser.parse_args().output)
