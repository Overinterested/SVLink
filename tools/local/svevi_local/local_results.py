import json
import sqlite3
from pathlib import Path
from .common import contained, read_json

def read_result(root, parts):
    root=Path(root).resolve()
    if not root.is_dir() or not (root/'results.sqlite').is_file():raise ValueError('Local task not found')
    if not parts or parts[0] in {'manifest','lock'}:
        path=root/('analysis.lock' if parts and parts[0]=='lock' else 'export/data/manifest.json')
        return read_json(path) if path.is_file() else {}
    if parts[0]=='overview':
        return read_json(root/'export/data/overview.json')
    if parts[0]=='variants':
        page=max(1,int(parts[1]) if len(parts)>1 else 1);size=min(100,max(1,int(parts[2]) if len(parts)>2 else 25));offset=(page-1)*size
        with sqlite3.connect(f'file:{root/"results.sqlite"}?mode=ro',uri=True) as db:
            total=db.execute('SELECT count(*) FROM variants').fetchone()[0];rows=db.execute('SELECT json FROM variants ORDER BY ordinal LIMIT ? OFFSET ?',(size,offset)).fetchall()
        return {'page':page,'pageSize':size,'total':total,'hasNext':page*size<total,'items':[json.loads(r[0]) for r in rows]}
    if parts[0]=='variant' and len(parts)>1:
        with sqlite3.connect(f'file:{root/"results.sqlite"}?mode=ro',uri=True) as db:
            row=db.execute('SELECT json FROM variants WHERE variant_key=? OR id=? LIMIT 1',(parts[1],parts[1])).fetchone()
            if not row:raise ValueError('Variant not found')
            item=json.loads(row[0])
            total=db.execute('SELECT count(*) FROM hits WHERE variant_key=?',(item['variantKey'],)).fetchone()[0]
            hits=db.execute('''SELECT r.json,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status,h.type_match,h.retained,h.filter_reasons FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? ORDER BY r.resource,h.record_key LIMIT 100''',(item['variantKey'],)).fetchall()
        item['annotations']=[{**json.loads(row[0]),'overlap':{'bp':row[2],'inputFraction':row[3],'referenceFraction':row[4],'reciprocal':row[5],'status':row[6]},'typeMatch':row[7],'retained':row[8],'subEvent':row[1],'filterReasons':row[9]} for row in hits];item['annotationCount']=total;item['annotationsComplete']=total<=len(item['annotations']);item['annotationPageSize']=100;return item
    if parts[0]=='reference' and len(parts)>2:
        from .registry import Registry
        return Registry(root.parents[1]).detail(parts[1],parts[2])
    raise ValueError('Unknown local result route')
