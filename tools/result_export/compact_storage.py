"""Integer physical relations with the existing lossless SQL result interface.

Only call on an unpublished index. Published task databases remain immutable.
"""
import json
import hashlib
from collections import OrderedDict

INDEX_SCHEMA = 'svevi-integer-relations/v2'


def _require_integrity(db):
    result = db.execute('PRAGMA integrity_check').fetchone()
    if result is None or result[0] != 'ok':
        raise ValueError('SQLite integrity check failed: ' + str(result[0] if result else 'no result'))


def compact_index(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='_hits'").fetchone():
        raise ValueError('Index is already compact')
    if db.execute('''SELECT 1 FROM hits h LEFT JOIN variants v ON v.variant_key=h.variant_key
        LEFT JOIN reference_records r ON r.record_key=h.record_key
        WHERE v.variant_key IS NULL OR r.record_key IS NULL LIMIT 1''').fetchone():
        raise ValueError('Relation closure violation')
    db.commit()
    db.execute('SAVEPOINT compact')
    try:
        db.execute('CREATE TABLE _variant_keys(id INTEGER PRIMARY KEY,variant_key TEXT UNIQUE NOT NULL)')
        db.execute('INSERT INTO _variant_keys SELECT rowid,variant_key FROM variants')
        db.execute('CREATE TABLE _resource_slots(id INTEGER PRIMARY KEY,resource_id TEXT UNIQUE NOT NULL,resource TEXT,defaults TEXT,digest TEXT)')
        db.execute('CREATE TABLE _record_payloads(id INTEGER PRIMARY KEY,sha256 TEXT UNIQUE NOT NULL,json TEXT NOT NULL)')
        db.execute('CREATE TABLE _reference_records(id INTEGER PRIMARY KEY,record_key TEXT UNIQUE NOT NULL,resource_slot INTEGER NOT NULL,record_id TEXT,payload_id INTEGER NOT NULL)')
        payload_ids = OrderedDict()

        def payload_id(text):
            digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
            known = payload_ids.get(digest)
            if known is not None:
                payload_ids.move_to_end(digest)
                return known
            row = db.execute('SELECT id,json FROM _record_payloads WHERE sha256=?', (digest,)).fetchone()
            if row is not None:
                if row[1] != text:
                    raise ValueError('Payload digest collision')
                payload_ids[digest] = row[0]
                if len(payload_ids) > 8192:
                    payload_ids.popitem(last=False)
                return row[0]
            cursor = db.execute('INSERT INTO _record_payloads(sha256,json) VALUES(?,?)', (digest, text))
            identifier = cursor.lastrowid
            payload_ids[digest] = identifier
            if len(payload_ids) > 8192:
                payload_ids.popitem(last=False)
            return identifier
        for slot,(rid,raw) in enumerate(db.execute('SELECT resource_id,json FROM resources ORDER BY resource_id').fetchall(),1):
            first=db.execute('SELECT resource,json FROM reference_records WHERE resource_id=? LIMIT 1',(rid,)).fetchone()
            resource=json.loads(raw);label=first[0] if first else resource.get('label',rid)
            defaults=dict(resourceId=rid,resource=label)
            # Hoist only values that are present and identical in every record.
            for key in ('release','assembly','resourceLabel'):
                value=json.loads(first[1]).get(key) if first else None
                if value is not None and not db.execute('SELECT 1 FROM reference_records WHERE resource_id=? AND (json_type(json,?) IS NULL OR json_extract(json,?) IS NOT ?) LIMIT 1',(rid,'$.'+key,'$.'+key,value)).fetchone():
                    defaults[key]=value
            shared=json.loads(first[1]).get('sharedRef') if first else None
            digest=shared.get('packageDigest') if shared else None
            db.execute('INSERT INTO _resource_slots VALUES(?,?,?,?,?)',(slot,rid,label,json.dumps(defaults,separators=(',',':')),digest))
            batch=[]
            for rowid,key,record_id,text in db.execute('SELECT rowid,record_key,record_id,json FROM reference_records WHERE resource_id=?',(rid,)):
                meta=json.loads(text)
                for name,value in defaults.items():
                    if meta.get(name)!=value:raise ValueError('Inconsistent reference metadata')
                    del meta[name]
                if meta.pop('recordKey')!=key or meta.pop('recordId')!=record_id:raise ValueError('Inconsistent reference identity')
                if digest:
                    if meta.pop('sharedRef',None)!=dict(packageDigest=digest,recordKey=key):raise ValueError('Inconsistent shared version')
                payload = json.dumps(meta,ensure_ascii=False,separators=(',',':'))
                batch.append((rowid,key,slot,record_id,payload_id(payload)))
                if len(batch)==2000:
                    db.executemany('INSERT INTO _reference_records VALUES(?,?,?,?,?)',batch);batch.clear()
            db.executemany('INSERT INTO _reference_records VALUES(?,?,?,?,?)',batch)
        db.execute('CREATE TABLE _hit_codes(id INTEGER PRIMARY KEY,metric_status TEXT,filter_reasons TEXT)')
        db.execute('INSERT INTO _hit_codes(metric_status,filter_reasons) SELECT DISTINCT metric_status,filter_reasons FROM hits')
        db.execute('CREATE TABLE _hits(variant_id INTEGER NOT NULL,record_id INTEGER NOT NULL,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,code_id INTEGER NOT NULL,type_match INTEGER,retained INTEGER)')
        db.execute('''INSERT INTO _hits SELECT v.id,r.id,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,c.id,h.type_match,h.retained
            FROM hits h JOIN _variant_keys v ON v.variant_key=h.variant_key
            JOIN _reference_records r ON r.record_key=h.record_key
            JOIN _hit_codes c ON c.metric_status IS h.metric_status AND c.filter_reasons IS h.filter_reasons ORDER BY h.rowid''')
        if db.execute('SELECT count(*) FROM hits').fetchone()!=db.execute('SELECT count(*) FROM _hits').fetchone():
            raise ValueError('Compact relation count mismatch')
        db.execute('DROP TABLE hits');db.execute('DROP TABLE reference_records')
        db.execute('CREATE INDEX hits_variant ON _hits(variant_id,retained)')
        db.execute('CREATE INDEX hits_record ON _hits(record_id,retained)')
        db.execute('CREATE INDEX records_resource ON _reference_records(resource_slot,record_id)')
        db.execute('''CREATE VIEW reference_records AS SELECT r.record_key,s.resource_id,s.resource,r.record_id,
            CASE WHEN s.digest IS NULL THEN json_set(json_patch(p.json,s.defaults),'$.recordKey',r.record_key,'$.recordId',r.record_id)
            ELSE json_set(json_patch(p.json,s.defaults),'$.recordKey',r.record_key,'$.recordId',r.record_id,
                '$.sharedRef',json_object('packageDigest',s.digest,'recordKey',r.record_key)) END AS json
            FROM _reference_records r JOIN _resource_slots s ON s.id=r.resource_slot JOIN _record_payloads p ON p.id=r.payload_id''')
        db.execute('''CREATE VIEW hits AS SELECT v.variant_key,r.record_key,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,c.metric_status,h.type_match,h.retained,c.filter_reasons
            FROM _hits h JOIN _variant_keys v ON v.id=h.variant_id
            JOIN _reference_records r ON r.id=h.record_id JOIN _hit_codes c ON c.id=h.code_id''')
        db.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)',('indexSchema',json.dumps(INDEX_SCHEMA)))
        _require_integrity(db)
        db.execute('RELEASE compact');db.commit()
    except BaseException:
        db.execute('ROLLBACK TO compact');db.execute('RELEASE compact');raise
