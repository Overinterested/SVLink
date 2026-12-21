"""Signed saved-result replay protocol. No uploaded SQLite, paths, offsets or JavaScript."""
import contextlib
import csv
import gzip
import json
import math
import re
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from pathlib import Path
from .common import atomic_json,canonical,checked_digest,checked_name,digest_value,read_json,sha256,text_lines,VERSION
from .signing import sign,verify

FILES={'manifest.json','variants.jsonl','references.jsonl','hits.tsv','resources.json','genes.jsonl','loci.jsonl'}
MAX_BYTES=1024**3
MAX_HITS=10000000
MAX_VARIANTS=200000


def redistribution_gate(registry,resources,scope):
    """Apply installed immutable policy, never trust a policy supplied by a result archive."""
    if registry is None:
        if resources:raise ValueError('Installed resource registry required for licensed export')
        return
    for resource in resources:
        digest=resource.get('packageDigest')
        if not digest:raise ValueError('Resource export lacks immutable license identity')
        _,_,manifest=registry.resolve(checked_digest(digest))
        policy=manifest.get('license',{})
        if policy.get('redistribution')!='allowed' or policy.get('scopes',{}).get(scope,True) is not True:
            raise ValueError('Resource license forbids '+scope+': '+manifest['id'])


def validate_lock(lock):
    if (lock.get('schema')!='svevi-analysis-lock/v1' or lock.get('resultSchemaVersion')!=4
        or lock.get('parserVersion')!=1 or lock.get('renderSchemaVersion')!=2):
        raise ValueError('Unsupported saved parser/result/render semantics')
    if lock.get('engine') not in {VERSION,'svlink-local-java/2'}:raise ValueError('Unsupported saved engine semantics')
    checked_digest(lock['engineDigest']);checked_digest(lock['inputSha256'])
    if not lock.get('resources') or len({r['packageDigest'] for r in lock['resources']})!=len(lock['resources']):
        raise ValueError('Invalid locked resources')
    if len({r['id'] for r in lock['resources']})!=len(lock['resources']):raise ValueError('Duplicate locked resource IDs')


def validate_hit(values,event,record,lock=None,resource=None):
    # Relation occurrence is preserved; no UNIQUE or content deduplication here.
    sub=next((s for s in event.get('subEvents',[]) if str(s['subEvent'])==values[2]),None)
    if sub is None:raise ValueError('Saved relation sub-event unavailable')
    coord=record['referenceCoordinates']
    if sub['chrom']!=coord['chrom'] or sub['end']<coord['start'] or coord['end']<sub['start']:
        raise ValueError('Saved relation has no geometric overlap')
    if values[9] not in {0,1} or values[8] not in {None,0,1}:raise ValueError('Invalid relation boolean')
    if bool(values[10])==(values[9]==1):raise ValueError('Retained status/reasons inconsistent')
    if values[3] is not None and (values[3]<0 or values[3]>min(sub['end']-sub['start']+1,coord['end']-coord['start']+1)):
        raise ValueError('Invalid saved overlap bp')
    for value in values[4:7]:
        if value is not None and (not math.isfinite(value) or not 0<=value<=1):raise ValueError('Invalid saved fraction')
    point=sub['type']=='INS' or record.get('referenceType')=='INS'
    if point:
        if any(v is not None for v in values[4:7]) or values[7] not in {'point_event_not_applicable','interval_metric_not_applicable'}:
            raise ValueError('Point-event fraction is not applicable')
    elif any(v is None for v in values[3:7]) or values[7] not in {'calculated','interval_overlap'}:
        raise ValueError('Invalid interval metric status')
    else:
        bp=min(sub['end'],coord['end'])-max(sub['start'],coord['start'])+1
        fractions=[bp/(sub['end']-sub['start']+1),bp/(coord['end']-coord['start']+1)]
        if values[3]!=bp or any(abs(x-y)>1e-12 for x,y in zip(values[4:7],[*fractions,min(fractions)])):
            raise ValueError('Saved interval metrics differ from saved coordinates')
    unknown=not record.get('referenceType') or lock and lock['engine']=='svlink-local-java/2' and record['referenceType']=='UNKNOWN'
    expected=None if unknown else int(record['referenceType']==sub['type'])
    if values[8]!=expected:raise ValueError('Saved type match differs from saved types')
    if lock is not None:
        java=lock['engine']=='svlink-local-java/2'
        if point and java and values[3] is not None:raise ValueError('Saved Java point bp is not applicable')
        reasons=[];filters=lock.get('filters',{})
        if resource and resource.get('recordModel')=='sv_event':
            if filters.get('require_type_match') and expected!=1:
                reasons.append(('type_unknown' if expected is None else 'type_mismatch') if java else 'type_mismatch_or_missing')
            for name,val in zip(('min_overlap_bp','min_input_fraction','min_reference_fraction','min_reciprocal_overlap'),values[3:7]):
                if filters.get(name) is not None and val is not None and val<filters[name]:reasons.append(name)
        if values[10]!=','.join(reasons) or values[9]!=int(not reasons):raise ValueError('Saved filter decision differs from locked filters')


def verify_locked_packages(registry,lock):
    validate_lock(lock);versions={}
    for item in lock['resources']:
        digest=checked_digest(item['packageDigest']);registry.verify(digest)
        _,_,m=registry.resolve(digest)
        if m['assembly']!=lock['assembly'] or any(item.get(k)!=m.get(k) for k in ('id','dataDigest','schemaDigest','indexDigest')):
            raise ValueError('Locked resource identity differs from installed package')
        versions[digest]=m
    return versions


def expected_loci(registry,versions,db,stage):
    """Rebuild data models from complete pinned feature hierarchies, independently of uploaded locus JSON."""
    from svlink_report_export.locus import load_gtf,locus_payload
    result={}
    for digest,m in versions.items():
        if m['recordModel']!='gene_feature':continue
        ids={row[0] for row in db.execute("SELECT DISTINCT json_extract(json,'$.geneId') FROM reference_records WHERE resource_id=?",(m['id'],)) if row[0]}
        if not ids:continue
        _,folder,_=registry.resolve(digest);gtf=stage/(m['id']+'.gtf')
        with contextlib.closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as resource,gtf.open('w') as stream:
            for gid in sorted(ids):
                for row in resource.execute('SELECT key FROM records WHERE gene_id=? ORDER BY row',(gid,)):
                    d=registry._detail(digest,row[0]);c=d['referenceCoordinates'];attrs=d['parsedAttributes']
                    attributes='; '.join(k+' "'+str(v).replace('"','')+'"' for k,v in attrs.items() if k in {'gene_id','transcript_id','gene_name','exon_number','transcript_name'})+';'
                    if not attrs.get('gene_id'):
                        attributes='gene_id "'+d['geneId']+'"; '+('transcript_id "'+d['transcriptId']+'"; ' if d.get('transcriptId') else '')
                    stream.write('\t'.join(map(str,(c['chrom'],'SVLINK',d['feature'],c['start'],c['end'],'.',d['strand'],'.',attributes)))+'\n')
        source=m['label'];source_key=re.sub(r'[^a-z0-9_.-]+','_',source.lower())
        index=load_gtf(gtf,source)
        for gid,gene in index.items():
            if not any(t.get('segments') for t in gene['transcripts']):continue
            value=locus_payload({source:index},gid,source)
            result[(source_key,gid)]=value
    return result


def table_export(database,target,kind='summary',filters=None,registry=None):
    import sys
    from svlink_report_export.export_results import filter_sql,spreadsheet_cell
    condition,params=filter_sql(filters or {})
    target=Path(target);target.parent.mkdir(parents=True,exist_ok=True);count=0
    with contextlib.closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)) as db,gzip.open(target,'wt',encoding='utf-8',newline='') as stream:
        resources=[json.loads(r[0]) for r in db.execute('SELECT json FROM resources')]
        redistribution_gate(registry,resources,kind)
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        if kind=='summary':
            writer.writerow(['variant_key','id','chrom','start','end','type','length','input_af','retained_hits'])
            query='SELECT v.variant_key,v.id,v.chrom,v.start,v.end,v.type,v.length,v.af,(SELECT count(*) FROM hits h WHERE h.variant_key=v.variant_key AND h.retained=1) FROM variants v'+condition+' ORDER BY v.ordinal'
            rows=db.execute(query,params)
        elif kind=='evidence':
            writer.writerow(['variant_key','input_id','resource','record_key','record_id','sub_event','overlap_bp','input_fraction','reference_fraction','reciprocal_overlap','metric_status','type_match','retained','filter_reasons','release','assembly'])
            query="SELECT h.variant_key,v.id,r.resource,h.record_key,r.record_id,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status,h.type_match,h.retained,h.filter_reasons,json_extract(r.json,'$.release'),json_extract(r.json,'$.assembly') FROM variants v JOIN hits h ON h.variant_key=v.variant_key JOIN reference_records r ON r.record_key=h.record_key"+condition+' ORDER BY v.ordinal,r.resource,h.record_key'
            rows=db.execute(query,params)
        else:raise ValueError('Unsupported table scope')
        for row in rows:
            writer.writerow([spreadsheet_cell(v) for v in row]);count+=1
            if count>MAX_HITS or target.stat().st_size>MAX_BYTES:raise ValueError('Export byte/row budget exceeded; narrow filters')
    atomic_json(target.with_suffix(target.suffix+'.manifest.json'),dict(schema='svevi-export/v1',kind=kind,rows=count,filters=filters or {},sha256=sha256(target),candidateRelations=kind=='evidence',genotypesIncluded=False))
    return target


def export_replay(registry,task_root,target,private,key_id):
    task=Path(task_root).resolve();target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    if not task.is_dir() or not (task/'results.sqlite').is_file():raise ValueError('Task result directory is not valid')
    if not Path(private).is_file():raise ValueError('Operator signing key is unavailable')
    manifest=read_json(task/'export/data/manifest.json');lock=manifest['analysisLock']
    if manifest.get('storageSchemaVersion')!=4:raise ValueError('Replay requires shared-package result schema v4')
    verify_locked_packages(registry,lock)
    redistribution_gate(registry,lock['resources'],'replay')
    redistribution_gate(registry,lock['resources'],'locus')
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
        stage=Path(temporary)
        with contextlib.closing(sqlite3.connect((task/'results.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute('SELECT count(*) FROM variants').fetchone()[0]>MAX_VARIANTS:raise ValueError('Replay input budget exceeded')
            if db.execute('SELECT count(*) FROM hits').fetchone()[0]>MAX_HITS:raise ValueError('Replay relation budget exceeded')
            for table,filename in [('variants','variants.jsonl'),('reference_records','references.jsonl'),('genes','genes.jsonl')]:
                with (stage/filename).open('w') as stream:
                    for row in db.execute('SELECT json FROM '+table):
                        value=json.loads(row[0]);value.pop('objectRef',None)
                        stream.write(canonical(value).decode()+'\n')
            with (stage/'hits.tsv').open('w',newline='') as stream:
                writer=csv.writer(stream,delimiter='\t',lineterminator='\n');writer.writerow([r[1] for r in db.execute('PRAGMA table_info(hits)')]);writer.writerows(db.execute('SELECT * FROM hits'))
            resources=[json.loads(row[0]) for row in db.execute('SELECT json FROM resources')]
            for resource in resources:resource.pop('path',None)
            atomic_json(stage/'resources.json',resources)
        # Complete locus models are JSON data only, not executable renderer assets.
        with (stage/'loci.jsonl').open('w') as stream:
            for path in sorted((task/'export/data/loci').glob('*/*.json')):
                value=read_json(path);value.pop('selectedSv',None)
                stream.write(canonical(dict(source=path.parent.name,key=path.stem,model=value)).decode()+'\n')
        clean={k:manifest[k] for k in ('assembly','analysisScope','engine','engineProfile','analysisLock','countDefinitions','resourceRuns','knownSvFilters','reportSchemaVersion','storageSchemaVersion') if k in manifest}
        clean['schema']='svevi-saved-result/v1';clean['scope']='saved_candidate_relations';atomic_json(stage/'manifest.json',clean)
        size=sum(p.stat().st_size for p in stage.iterdir())
        if size>MAX_BYTES:raise ValueError('Replay byte budget exceeded')
        payload=dict(schema='svevi-replay-signature/v1',files={name:dict(sha256=sha256(stage/name),bytes=(stage/name).stat().st_size) for name in sorted(FILES)},scope='saved_candidate_relations')
        atomic_json(stage/'signature.json',sign(payload,private,key_id))
        partial=target.with_suffix(target.suffix+'.partial')
        with zipfile.ZipFile(partial,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
            for path in stage.iterdir():archive.write(path,path.name)
        os.replace(partial,target)
    return target


def import_replay(registry,source,public,key_id,output,owner=None):
    """Publish only a fully validated new private result; failed imports leave no partial result."""
    output=Path(output).resolve();owner=checked_name(owner or 'replay-'+uuid.uuid4().hex)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError('Import requires an empty new private result directory')
    output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with registry.db() as check:
        if check.execute('SELECT 1 FROM pins WHERE owner=?',(owner,)).fetchone():raise ValueError('Replay owner already in use')
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        stage=Path(temporary)/'result'
        result=_import_replay(registry,source,public,key_id,stage,owner)
        try:
            if output.exists():output.rmdir()
            os.replace(stage,output)
        except Exception:
            registry.release(owner);raise
        return result


def _import_replay(registry,source,public,key_id,output,owner=None):
    source=Path(source).resolve();output=Path(output).resolve();owner=checked_name(owner or 'replay-'+uuid.uuid4().hex);work='work-'+uuid.uuid4().hex
    if not source.is_file() or source.stat().st_size>MAX_BYTES:raise ValueError('Replay archive is unavailable or too large')
    if output.exists() and any(output.iterdir()):raise ValueError('Import requires an empty new private result directory')
    output.mkdir(parents=True,exist_ok=True,mode=0o700)
    try:
        with tempfile.TemporaryDirectory(dir=registry.root/'staging') as temporary:
            stage=Path(temporary)
            with zipfile.ZipFile(source) as archive:
                if set(archive.namelist())!=FILES|{'signature.json'} or len(archive.namelist())!=len(FILES)+1:raise ValueError('Unsupported replay payload members')
                total=0
                for member in archive.infolist():
                    total+=member.file_size
                    if member.is_dir() or member.file_size>MAX_BYTES or total>MAX_BYTES or member.file_size>max(1,member.compress_size)*200 or (member.external_attr>>16)&0o170000==0o120000:raise ValueError('Replay archive budget/link violation')
                    with archive.open(member) as src,(stage/member.filename).open('wb') as dest:shutil.copyfileobj(src,dest,1024*1024)
            payload=verify(read_json(stage/'signature.json'),public,key_id)
            if payload['schema']!='svevi-replay-signature/v1' or set(payload['files'])!=FILES:raise ValueError('Unsupported replay signature schema')
            for name,meta in payload['files'].items():
                if sha256(stage/name)!=meta['sha256'] or (stage/name).stat().st_size!=meta['bytes']:raise ValueError('Replay checksum mismatch')
            manifest=read_json(stage/'manifest.json');lock=manifest['analysisLock'];resources=read_json(stage/'resources.json')
            if manifest['schema']!='svevi-saved-result/v1' or lock.get('schema')!='svevi-analysis-lock/v1' or manifest['storageSchemaVersion']!=4 or manifest['reportSchemaVersion']!=2:raise ValueError('Unsupported saved-result semantics')
            digests=[checked_digest(item['packageDigest']) for item in lock['resources']]
            registry.pin(work,digests)
            versions=verify_locked_packages(registry,lock)
            redistribution_gate(registry,lock['resources'],'replay')
            redistribution_gate(registry,lock['resources'],'locus')
            if len({r['id'] for r in resources})!=len(resources) or {r['packageDigest'] for r in resources}!=set(digests):raise ValueError('Resource list inconsistent with lock')
            reference_schema=read_json(registry.resolve(digests[0])[1]/'schema.json')
            if len({m['referenceContigsDigest'] for m in versions.values()})!=1:raise ValueError('Saved resource dictionaries differ')
            from .convert import contig_name
            import sys
            from svlink_report_export.build_full_report import schema,finish_indexes,offline_summary_assets,normalized_overview
            from svlink_report_export.refresh_report_assets import refresh
            partial=output/'results.sqlite.building';db=sqlite3.connect(partial);schema(db)
            try:
                n=0
                with text_lines(stage/'variants.jsonl',MAX_BYTES) as lines:
                    for line in lines:
                        v=json.loads(line);n+=1
                        if n>MAX_VARIANTS or v['ordinal']!=n or v['start']<1 or v['end']<v['start'] or v['assembly']!=lock['assembly']:raise ValueError('Invalid saved input coordinate/ordinal')
                        parts=v.get('subEvents',[])
                        if contig_name(v['chrom'],reference_schema)!=v['chrom'] or v['end']>reference_schema['contigs'][v['chrom']]:raise ValueError('Saved parent outside reference dictionary')
                        if not parts or len({str(s['subEvent']) for s in parts})!=len(parts):raise ValueError('Invalid saved sub-event closure')
                        for part in parts:
                            if not isinstance(part['start'],int) or not isinstance(part['end'],int) or part['start']<1 or part['end']<part['start']:
                                raise ValueError('Invalid saved sub-event coordinates')
                            if (part['type'] not in {'DEL','DUP','TDUP','INV','CNV','INS','UNKNOWN'} or contig_name(part['chrom'],reference_schema)!=part['chrom']
                                or part['end']>reference_schema['contigs'][part['chrom']] or part['type']=='INS' and part['start']!=part['end']):raise ValueError('Unsupported saved sub-event profile')
                        if v.get('af') is not None and (not math.isfinite(v['af']) or not 0<=v['af']<=1):raise ValueError('Invalid saved allele frequency')
                        db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(v['variantKey'],n,v['row'],v['id'],v['chrom'],v['start'],v['end'],v['type'],v['length'],v.get('af'),None,canonical(v).decode()))
                with text_lines(stage/'references.jsonl',MAX_BYTES) as lines:
                    for line in lines:
                        r=json.loads(line);ref=r['sharedRef'];d=checked_digest(ref['packageDigest']);m=versions.get(d)
                        if (not m or set(ref)!={'packageDigest','recordKey'} or ref['recordKey']!=r['recordKey']
                            or r['resourceId']!=m['id'] or r.get('assembly')!=m['assembly'] or 'objectRef' in r):raise ValueError('Invalid logical resource relation')
                        _,folder,_=registry.resolve(d)
                        with contextlib.closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as check:
                            row=check.execute('SELECT compact FROM records WHERE key=?',(r['recordKey'],)).fetchone()
                        if not row:raise ValueError('Reference occurrence unavailable')
                        compact=json.loads(row[0])
                        if any(compact.get(k)!=r.get(k) for k in ('recordId','referenceCoordinates','referenceType','feature','geneId','transcriptId','strand','occurrence','sourceLine')):
                            raise ValueError('Reference occurrence or semantics unavailable')
                        db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(r['recordKey'],m['id'],m['label'],r['recordId'],canonical(r).decode()))
                fields=['variant_key','record_key','sub_event','bp','input_fraction','reference_fraction','reciprocal_overlap','metric_status','type_match','retained','filter_reasons']
                with (stage/'hits.tsv').open() as stream:
                    reader=csv.DictReader(stream,delimiter='\t')
                    if reader.fieldnames!=fields:raise ValueError('Invalid relation schema')
                    count=0
                    for hit in reader:
                        count+=1
                        if count>MAX_HITS or not db.execute('SELECT 1 FROM variants WHERE variant_key=?',(hit['variant_key'],)).fetchone() or not db.execute('SELECT 1 FROM reference_records WHERE record_key=?',(hit['record_key'],)).fetchone():raise ValueError('Dangling saved relation')
                        values=[]
                        for name in fields:
                            val=hit[name]
                            if name in {'bp','type_match','retained'}:val=int(val) if val else None
                            elif name in {'input_fraction','reference_fraction','reciprocal_overlap'}:val=float(val) if val else None
                            values.append(val)
                        event=json.loads(db.execute('SELECT json FROM variants WHERE variant_key=?',(values[0],)).fetchone()[0])
                        record=json.loads(db.execute('SELECT json FROM reference_records WHERE record_key=?',(values[1],)).fetchone()[0])
                        validate_hit(values,event,record,lock,versions[record['sharedRef']['packageDigest']])
                        db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',values)
                for resource in resources:db.execute('INSERT INTO resources VALUES(?,?)',(resource['id'],canonical(resource).decode()))
                for resource in resources:
                    actual=db.execute('''SELECT count(*),coalesce(sum(h.retained),0),count(DISTINCT h.record_key),count(DISTINCT h.variant_key),count(DISTINCT CASE WHEN h.retained=1 THEN h.variant_key END)
                         FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE r.resource_id=?''',(resource['id'],)).fetchone()
                    for key,value in zip(('rawHitCount','retainedHitCount','matchedRecordCount','overlappingVariantCount','retainedVariantCount'),actual):
                        if key in resource and resource[key]!=value:raise ValueError('Saved resource counter differs: '+key)
                    run=next((r for r in manifest.get('resourceRuns',[]) if r.get('resourceId',r.get('id'))==resource['id']),None)
                    if run is None:raise ValueError('Saved resource run missing')
                    for key,value in zip(('rawHitCount','retainedHitCount','matchedRecordCount','overlappingVariantCount','retainedVariantCount'),actual):
                        if key in run and run[key]!=value:raise ValueError('Saved run counter differs: '+key)
                    if run['status']!=('SUCCEEDED' if actual[0] else 'SUCCEEDED_ZERO_HITS'):raise ValueError('Saved run status differs')
                overview=normalized_overview(db,owner,lock['assembly'])
                genes=finish_indexes(db,overview,resources)
                with text_lines(stage/'genes.jsonl',MAX_BYTES) as lines:
                    saved_genes=[json.loads(line) for line in lines]
                if sorted(saved_genes,key=lambda g:g['id'])!=sorted(genes,key=lambda g:g['id']):
                    raise ValueError('Saved gene relationships differ from saved evidence')
                manifest.update(taskId=owner,replayStatus='exact_saved_result_replay',relationRecovery='relation_exact',renderRecovery='render_rebuilt',detailStorage='shared_package',offlineScope='summary_only',offlineExplorerAvailable=False,offlineVariantIndexAvailable=True,genotypesIncluded=False)
                export=output/'export';(export/'data').mkdir(parents=True);(export/'assets').mkdir()
                expected=expected_loci(registry,versions,db,stage);locus_keys=set();seen_loci=set()
                with text_lines(stage/'loci.jsonl',MAX_BYTES) as lines:
                    for line in lines:
                        item=json.loads(line);src=checked_name(item['source']);key=checked_name(item['key']);model=item['model']
                        identity=(src,model.get('geneId'));model_expected=expected.get(identity)
                        if not model_expected or canonical(model)!=canonical(model_expected) or (src,key) in seen_loci:
                            raise ValueError('Saved complete locus differs from pinned resource hierarchy')
                        aliases={re.sub(r'[^A-Za-z0-9_.-]+','_',str(model.get(k,''))) for k in ('geneId','symbol')}
                        if key not in aliases:raise ValueError('Saved locus key differs from gene aliases')
                        locus_keys.add(identity);seen_loci.add((src,key));atomic_json(export/'data/loci'/src/(key+'.json'),model)
                if locus_keys!=set(expected):raise ValueError('Saved complete locus model missing')
                if expected:
                    from svlink_report_export.build_report import write_locus_assets
                    models={}
                    for (source,gid),model in expected.items():models.setdefault(model['source'],{})[gid]=model
                    write_locus_assets({'genes':genes,'manifest':manifest},export,models)
                for name,value in [('overview',overview),('resources',resources),('manifest',manifest),('resource-runs',manifest.get('resourceRuns',[])),('genes',genes),('figures',{})]:
                    atomic_json(export/'data'/(name+'.json'),value);db.execute('INSERT INTO metadata VALUES(?,?)',(name,canonical(value).decode()))
                offline_summary_assets(db,export);db.commit();db.close();os.replace(partial,output/'results.sqlite');refresh(export)
                atomic_json(output/'analysis.lock',lock);atomic_json(output/'resource-runs.json',manifest.get('resourceRuns',[]));atomic_json(output/'engine-manifest.json',manifest)
                registry.pin(owner,digests)
                return {'taskId':owner,'status':'exact_saved_result_replay','inputRecords':n,'candidateRelations':count}
            except Exception:db.close();partial.unlink(missing_ok=True);raise
    finally:registry.release(work)


def portable(registry,task_root,target):
    """Materialize only task-matched public detail and complete locus into bounded offline HTML."""
    task=Path(task_root);target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    import sys
    from svlink_report_export.export_results import export_html
    from svlink_report_export.object_store import ObjectWriter,compact_record
    with contextlib.closing(sqlite3.connect((task/'results.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        resources=[json.loads(r[0]) for r in db.execute('SELECT json FROM resources')]
    for scope in ('portable','locus','detail'):redistribution_gate(registry,resources,scope)
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
        stage=Path(temporary);shutil.copyfile(task/'results.sqlite',stage/'results.sqlite');shutil.copytree(task/'export',stage/'export')
        with sqlite3.connect(stage/'results.sqlite') as db,ObjectWriter(stage) as writer:
            values=db.execute('SELECT record_key,json FROM reference_records').fetchall()
            for key,text in values:
                record=json.loads(text);ref=record.get('sharedRef')
                if ref:
                    _,_,manifest=registry.resolve(ref['packageDigest'])
                    if manifest['license']['redistribution']!='allowed':raise ValueError('Resource license forbids portable evidence')
                    detail=registry.detail(ref['packageDigest'],ref['recordKey']);detail.update({k:v for k,v in record.items() if k not in {'sharedRef'}})
                    locator=writer.put(detail);compact=compact_record(detail,locator);db.execute('UPDATE reference_records SET json=? WHERE record_key=?',(canonical(compact).decode(),key))
        file=export_html(stage/'results.sqlite',stage/'output',{'format':'html','filters':{}},registry.root);shutil.copyfile(file,target)
    return target
