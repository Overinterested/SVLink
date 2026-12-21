"""Bounded coordinate-only tracks from retained task matches; no reference ECC scan."""
import json
from pathlib import Path
import sqlite3
import time
from contextlib import closing
from svlink_report_export.object_store import detail_record, reference_session
from svlink_report_export.point_annotations import is_point_resource, project


def match_payload(row, events):
    sub_event, bp, input_fraction, reference_fraction, reciprocal, status = row
    return dict(subEvent=sub_event, inputCoordinates=events.get(str(sub_event)),
                overlap=dict(bp=bp, inputFraction=input_fraction,
                             referenceFraction=reference_fraction, reciprocal=reciprocal, status=status))


def event_coordinates(variant):
    return {str(event['subEvent']): event for event in variant.get('subEvents') or []
            if event.get('subEvent') is not None}


def attach_matches(db, variant_key, variant, items):
    if not items:
        return
    by_key = {item['recordKey']: item for item in items}
    events = event_coordinates(variant)
    keys = ','.join('?' for _ in by_key)
    for item in items:
        item['matches'] = []
    for key, *match in db.execute('''SELECT record_key,sub_event,bp,input_fraction,reference_fraction,
        reciprocal_overlap,metric_status FROM hits WHERE variant_key=? AND retained=1
        AND record_key IN ('''+keys+') ORDER BY record_key,sub_event', (variant_key, *by_key)):
        by_key[key]['matches'].append(match_payload(match, events))


def reference_matches(database, variant_key, resource, page=1, page_size=100, include_attributes=False, repository=None):
    page, size = max(1,int(page)), max(1,min(100,int(page_size)))
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db, reference_session(repository) as reader:
        db.execute('PRAGMA cache_size=-4096')
        deadline=time.monotonic()+5
        db.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
        variant = db.execute('SELECT json FROM variants WHERE variant_key=?',(variant_key,)).fetchone()
        if variant is None:
            raise ValueError('Input SV not found')
        condition='h.variant_key=? AND h.retained=1 AND (r.resource_id=? OR r.resource=?)'
        args=(variant_key,resource,resource)
        registry = {'id': resource}
        if include_attributes:
            for rid, text in db.execute('SELECT resource_id,json FROM resources'):
                entry = json.loads(text)
                if resource in (rid, entry.get('label'), entry.get('name')):
                    registry = dict(entry, id=rid)
                    break
        total=db.execute('SELECT count(DISTINCT r.record_key) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE '+condition,args).fetchone()[0]
        items=[]
        for key,rid,label,record_id,text in db.execute('''SELECT r.record_key,r.resource_id,r.resource,r.record_id,r.json
            FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE '''+condition+'''
            GROUP BY r.record_key ORDER BY CAST(json_extract(r.json,'$.sourceEccRow') AS INTEGER),r.record_key LIMIT ? OFFSET ?''',(*args,size,(page-1)*size)):
            compact=json.loads(text)
            item = dict(recordKey=key,resourceId=rid,resource=label,recordId=record_id,
                referenceCoordinates=compact.get('referenceCoordinates'),referenceType=compact.get('referenceType'),
                sourceEccRow=compact.get('sourceEccRow'))
            if include_attributes:
                full = detail_record(Path(database).resolve().parent, compact, reader)
                full.update(recordKey=key, recordId=record_id)
                item.update(project(full, registry))
            items.append(item)
        attach_matches(db, variant_key, json.loads(variant[0]), items)
        return dict(items=items,total=total,page=page,pageSize=size,hasNext=page*size<total)


def reference_record(database, variant_key, resource, record_id, record_key=None, source_row=None, repository=None, sub_event=None):
    """Resolve one clicked record within its retained task/variant relationship."""
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as db, reference_session(repository) as reader:
        db.execute('PRAGMA cache_size=-4096')
        values=[variant_key,resource,resource,record_id]
        condition=''
        if record_key:
            condition+=' AND r.record_key=?';values.append(record_key)
        if source_row is not None:
            condition+=" AND json_extract(r.json,'$.sourceEccRow')=?";values.append(int(source_row))
        if sub_event is not None:
            condition += ' AND h.sub_event=?';values.append(str(sub_event))
        row=db.execute('''SELECT r.json,v.json,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status
            FROM hits h JOIN reference_records r ON r.record_key=h.record_key LEFT JOIN variants v ON v.variant_key=h.variant_key
            WHERE h.variant_key=? AND h.retained=1 AND (r.resource_id=? OR r.resource=?) AND r.record_id=?'''+condition+
            ' ORDER BY r.record_key,h.sub_event LIMIT 1',values).fetchone()
        if row is None:raise ValueError('Reference record is not a retained match for this input SV')
        record=detail_record(Path(database).resolve().parent,json.loads(row[0]),reader)
        record.update(match_payload(row[2:], event_coordinates(json.loads(row[1])) if row[1] else {}))
        return record


def genome_locus(database, variant_key, resource=None, page=1, page_size=100):
    page, size = max(1, int(page)), max(1, min(100, int(page_size)))
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
        db.execute('PRAGMA cache_size=-4096')
        db.execute('PRAGMA temp_store=FILE')
        deadline = time.monotonic()+5
        db.set_progress_handler(lambda: int(time.monotonic()>deadline), 10000)
        row = db.execute('SELECT json FROM variants WHERE variant_key=?', (variant_key,)).fetchone()
        if row is None:
            raise ValueError('Input SV not found')
        variant = json.loads(row[0])
        counts = dict(db.execute('''SELECT r.resource_id,count(DISTINCT r.record_key) FROM hits h
            JOIN reference_records r ON r.record_key=h.record_key
            WHERE h.variant_key=? AND h.retained=1
            AND json_type(r.json,'$.referenceCoordinates.start') IN ('integer','real')
            AND json_type(r.json,'$.referenceCoordinates.end') IN ('integer','real')
            GROUP BY r.resource_id''', (variant_key,)))
        tracks = []
        for rid, raw in db.execute('SELECT resource_id,json FROM resources ORDER BY resource_id'):
            entry = json.loads(raw)
            if is_point_resource(dict(entry,id=rid)) or entry.get('assembly') == 'Independent' or entry.get('category') in ('lookup','lookup_tsv','gene_mapping','transcript_mapping','gene_constraint','gene_disease'):
                continue
            tracks.append(dict(resourceId=rid, label=entry.get('label') or entry.get('name') or rid,
                               category=entry.get('category'), total=counts.get(rid, 0), status=entry.get('status')))
        ids = {t['resourceId'] for t in tracks}
        if resource and resource not in ids:
            raise ValueError('Interval resource not found')
        rid = resource or next((t['resourceId'] for t in tracks if t['total']), next(iter(ids), None))
        items = []
        if rid:
            for key, record_id, chrom, start, end, kind, feature, source_row in db.execute('''
                SELECT r.record_key,r.record_id,json_extract(r.json,'$.referenceCoordinates.chrom'),
                  json_extract(r.json,'$.referenceCoordinates.start'),json_extract(r.json,'$.referenceCoordinates.end'),
                  json_extract(r.json,'$.referenceType'),json_extract(r.json,'$.feature'),json_extract(r.json,'$.sourceEccRow')
                FROM hits h JOIN reference_records r ON r.record_key=h.record_key
                WHERE h.variant_key=? AND h.retained=1 AND r.resource_id=?
                  AND json_type(r.json,'$.referenceCoordinates.start') IN ('integer','real')
                  AND json_type(r.json,'$.referenceCoordinates.end') IN ('integer','real')
                GROUP BY r.record_key ORDER BY json_extract(r.json,'$.sourceEccRow'),r.record_key
                LIMIT ? OFFSET ?''', (variant_key, rid, size, (page-1)*size)):
                items.append(dict(recordKey=key,recordId=record_id,chrom=chrom,start=start,end=end,
                                  type=kind,feature=feature,resourceId=rid))
            attach_matches(db, variant_key, variant, items)
        total = counts.get(rid, 0)
        selected = {k:variant.get(k) for k in ('variantKey','id','chrom','start','end','type','length')}
        return dict(scope='task_retained_matches', coordinateSystem='1-based-inclusive', selectedSv=selected,
                    tracks=tracks, resourceId=rid, items=items, page=page, pageSize=size, total=total,
                    hasNext=page*size<total, truncated=total>len(items))
