"""Shared indexed/scan SV annotation core for private and public profiles."""
import collections
import contextlib
import json
import os
import re
import sqlite3
import time
import math
import uuid
from pathlib import Path
from .common import VERSION, atomic_json, canonical, checked_name, digest_value, sha256, text_lines
from .convert import SV_TYPES, contig_name, info_map


def input_events(path,assembly):
    path=Path(path)
    if not re.search(r'\.(vcf(?:\.gz|\.bgz)?|bed(?:\.gz)?)$',path.name,re.I): raise ValueError('Only sites-only VCF/BED; no FAM/PED')
    bed=bool(re.search(r'\.bed(?:\.gz)?$',path.name,re.I));header=False;ordinal=0
    with text_lines(path) as lines:
        for line in lines:
            if not line or line.startswith(('track ','browser ')): continue
            if line.startswith('#'):
                if not bed and re.match(r'##(?:FORMAT|SAMPLE|PEDIGREE|INDIVIDUAL)=',line,re.I): raise ValueError('Sites-only input required')
                if line.startswith('#CHROM'):
                    if line!='#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO': raise ValueError('Eight-column VCF required')
                    header=True
                continue
            f=line.split('\t');ordinal+=1
            if bed:
                if len(f)<3: raise ValueError('BED requires three columns')
                chrom=f[0];start=int(f[1])+1;end=int(f[2]);identifier=f[3] if len(f)>3 else '.'
                typ='UNKNOWN';info={};filt='PASS';af=None
            else:
                if not header or len(f)!=8: raise ValueError('VCF requires header and eight fields')
                if ',' in f[4] or '[' in f[4] or ']' in f[4]: raise ValueError('Multi-ALT/BND input requires validated profile; excluded in local-v1')
                chrom=f[0];start=int(f[1]);identifier=f[2];info=info_map(f[7]);typ=str(info.get('SVTYPE',f[4].strip('<>'))).upper();filt=f[6]
                if typ not in SV_TYPES: raise ValueError('Unsupported SV type: '+typ)
                if typ=='INS':end=start
                elif 'END' in info:end=int(info['END'])
                elif 'SVLEN' in info:end=start+abs(int(info['SVLEN']))-1
                else:raise ValueError('Interval SV requires END/SVLEN')
                try:af=float(info['AF'])
                except (KeyError,ValueError,TypeError):af=None
                if af is not None and not (0<=af<=1):raise ValueError('Invalid INFO/AF')
            if typ=='INS':end=start
            if start<1 or end<start or end>2147483647: raise ValueError('Invalid input coordinates')
            yield dict(variantKey=f'v{ordinal:09d}',id=identifier if identifier!='.' else f'input-{ordinal}',ordinal=ordinal,row=ordinal,
                       chrom=chrom,start=start,end=end,type=typ,length=end-start+1,af=af,carrierCount=None,filter=filt,assembly=assembly,
                       genotypeSummary={'status':'GT_unavailable','sampleCount':0},subEvents=[dict(subEvent='1',chrom=chrom,start=start,end=end,type=typ)])
    if ordinal==0: raise ValueError('Empty input')


def metric(event,record,settings,known):
    a,b=event['start'],event['end'];coord=record['referenceCoordinates'];c,d=coord['start'],coord['end']
    bp=max(0,min(b,d)-max(a,c)+1);point=event['type']=='INS' or record.get('referenceType')=='INS'
    inp=bp/(b-a+1) if not point else None;ref=bp/(d-c+1) if not point else None;rec=min(inp,ref) if not point else None
    typ=record.get('referenceType');match=None if not typ else typ==event['type'];reasons=[]
    if known:
        if settings.get('require_type_match') and match is not True:reasons.append('type_mismatch_or_missing')
        for name,value in [('min_overlap_bp',bp),('min_input_fraction',inp),('min_reference_fraction',ref),('min_reciprocal_overlap',rec)]:
            if settings.get(name) is not None and value is not None and value<settings[name]: reasons.append(name)
    return bp,inp,ref,rec,'interval_metric_not_applicable' if point else 'interval_overlap',match,not reasons,','.join(reasons)


def _annotate(registry,input_path,output,refs,assembly='GRCh38',profile='local_custom',plan='auto',filters=None,owner=None,max_records=None,pin_owner=None):
    if profile not in {'local_custom','web_public_grch38'} or profile=='web_public_grch38' and assembly!='GRCh38':raise ValueError('Unsupported engine/assembly profile')
    settings=filters or {}
    for key,value in settings.items():
        if key not in {'require_type_match','min_overlap_bp','min_input_fraction','min_reference_fraction','min_reciprocal_overlap'}:raise ValueError('Unknown matching parameter')
        if key=='require_type_match':
            if not isinstance(value,bool):raise ValueError('Type-match must be boolean')
        elif not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value) or value<0 or key!='min_overlap_bp' and value>1:raise ValueError('Invalid matching bound')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    if (output/'results.sqlite').exists():raise ValueError('Existing result cannot be overwritten')
    owner=owner or 'task-'+uuid.uuid4().hex;checked_name(owner)
    if not refs:raise ValueError('Select installed resources')
    if len(set(refs))!=len(refs):raise ValueError('Duplicate resources')
    digests=registry.pin(pin_owner or owner,refs)
    manifests=[]
    for d in digests:
        _,folder,m=registry.resolve(d)
        if m.get('coverage')=='observed_records_only':raise ValueError('Observed snapshots cannot be used for annotation')
        if m['assembly']!=assembly:
            raise ValueError('Resource assembly mismatch')
        # Startup/activation verification is cached for immutable managed payloads.
        manifests.append((d,folder,m))
    input_digest=sha256(input_path)
    lock=dict(schema='svevi-analysis-lock/v1',engine=VERSION,engineDigest=digest_value({name:sha256(Path(__file__).parent/name) for name in ('engine.py','convert.py','registry.py','common.py')}),resultSchemaVersion=4,parserVersion=1,renderSchemaVersion=2,maxRecords=max_records,queryPlan=plan,engineProfile=profile,assembly=assembly,inputSha256=input_digest,
              resources=[dict(id=m['id'],packageDigest=d,dataDigest=m['dataDigest'],schemaDigest=m['schemaDigest'],indexDigest=m['indexDigest']) for d,_,m in manifests],filters=settings)
    atomic_json(output/'analysis.lock',lock)
    if len({m['referenceContigsDigest'] for _,_,m in manifests})!=1:raise ValueError('Selected resources have different reference contig dictionaries')
    source_schema=json.loads((manifests[0][1]/'schema.json').read_text())
    temp=output/'results.sqlite.building';db=sqlite3.connect(temp)
    import sys
    from svlink_report_export.build_full_report import schema,finish_indexes,offline_summary_assets
    from svlink_report_export.refresh_report_assets import refresh
    schema(db);started=time.monotonic();counts=collections.Counter();n=0;truncated=False
    try:
        db.executescript('CREATE VIRTUAL TABLE input_intervals USING rtree_i32(row,contigMin,contigMax,start,end); CREATE TABLE input_contigs(id INTEGER PRIMARY KEY,chrom TEXT UNIQUE);')
        input_contigs={}
        for event in input_events(input_path,assembly):
            if max_records is not None and n>=max_records:truncated=True;break
            n+=1;counts[event['type']]+=1
            # Canonical contigs are validated against the first pinned assembly dictionary.
            canonical_chrom=contig_name(event['chrom'],source_schema)
            if event['end']>source_schema['contigs'][canonical_chrom]:raise ValueError('Input outside reference contig')
            event['chrom']=canonical_chrom
            for event_part in event['subEvents']:event_part['chrom']=canonical_chrom
            if canonical_chrom not in input_contigs:
                c=len(input_contigs)+1;input_contigs[canonical_chrom]=c
                db.execute('INSERT INTO input_contigs VALUES(?,?)',(c,canonical_chrom))
            c=input_contigs[canonical_chrom];db.execute('INSERT INTO input_intervals VALUES(?,?,?,?,?)',(n,c,c,event['start'],event['end']))
            db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(event['variantKey'],n,n,event['id'],event['chrom'],event['start'],event['end'],event['type'],event['length'],event['af'],None,canonical(event).decode()))
        if sha256(input_path)!=input_digest:raise ValueError('Input changed during annotation')
        db.commit()
        if len({m['id'] for _,_,m in manifests})!=len(manifests):raise ValueError('Cannot select two versions of the same resource ID')
        resources=[];runs=[];loci={}
        for digest,folder,m in manifests:
            # Coverage-aware plan: merged query spans / reference bases, not raw SV count.
            spans=list(db.execute('SELECT chrom,start,end FROM variants ORDER BY chrom,start'))
            covered=0;last_chrom=None;left=right=0
            for chrom,start,end in spans:
                if chrom!=last_chrom or start>right+1:
                    covered+=max(0,right-left+1);left=start;right=end;last_chrom=chrom
                else:right=max(right,end)
            covered+=max(0,right-left+1)
            resource_schema=json.loads((folder/'schema.json').read_text())
            selected_plan=('scan' if covered/max(1,sum(resource_schema['contigs'].values()))>.15 else 'indexed') if plan=='auto' else plan
            if selected_plan not in {'scan','indexed'}:raise ValueError('Invalid query plan')
            hits=0;reference_count=0;unknown=set();gene_ids=set()
            def pairs():
                if selected_plan=='scan':
                    # One sequential reference pass, input R-tree candidates; no Q full scans.
                    with contextlib.closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as source:
                        for chrom,start,end,text in source.execute('SELECT chrom,start,end,compact FROM records ORDER BY row'):
                            c=input_contigs.get(chrom)
                            if c is None:continue
                            record=json.loads(text)
                            for key,value in db.execute('SELECT v.variant_key,v.json FROM input_intervals i JOIN variants v ON v.ordinal=i.row WHERE i.contigMin<=? AND i.contigMax>=? AND i.start<=? AND i.end>=?',(c,c,end,start)):
                                yield key,json.loads(value),record.copy()
                else:
                    for key,text in db.execute('SELECT variant_key,json FROM variants ORDER BY chrom,start'):
                        event=json.loads(text)
                        try:
                            for record in registry.query(digest,event['chrom'],event['start'],event['end']):yield key,event,record
                        except ValueError as error:
                            if str(error).startswith('Unknown reference contig:'):unknown.add(event['chrom'])
                            else:raise
            for key,event,record in pairs():
                record.update(resourceId=m['id'],resource=m['label'],resourceLabel=m['label'],release=m['release'],assembly=assembly,
                              sharedRef=dict(packageDigest=digest,recordKey=record['recordKey']))
                record.pop('objectRef',None)
                changed=db.execute('INSERT OR IGNORE INTO reference_records VALUES(?,?,?,?,?)',(record['recordKey'],m['id'],m['label'],record['recordId'],canonical(record).decode())).rowcount
                reference_count+=changed
                values=metric(event,record,settings,m['recordModel']=='sv_event')
                db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',(key,record['recordKey'],'1',*values));hits+=1
                if record.get('geneId'):gene_ids.add(record['geneId'])
                if hits%10000==0:
                    db.commit()
                    if __import__('shutil').disk_usage(output).free<128*1024**2:raise ValueError('Insufficient result disk headroom')
            run=dict(id=m['id'],resourceId=m['id'],label=m['label'],release=m['release'],assembly=assembly,status='SUCCEEDED' if hits else 'SUCCEEDED_ZERO_HITS',
                     rawHitCount=hits,matchedRecordCount=reference_count,packageDigest=digest,sourceRecordCount=m['recordCount'],recordsScanned=None,queryPlan=selected_plan,unknownContigs=sorted(unknown))
            resources.append({**m,**run,'available':True,'path':'package:'+digest});runs.append(run)
            db.execute('INSERT INTO resources VALUES(?,?)',(m['id'],canonical(resources[-1]).decode()))
            if gene_ids:
                with contextlib.closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as gene_db:
                    dest=output/'locus-inputs'/(m['id']+'.gtf');dest.parent.mkdir(exist_ok=True)
                    with dest.open('w') as stream:
                        for gid in sorted(gene_ids):
                            for row in gene_db.execute('SELECT key FROM records WHERE gene_id=? ORDER BY row',(gid,)):
                                detail=registry.detail(digest,row[0]);coord=detail['referenceCoordinates'];attrs=detail['parsedAttributes']
                                raw=detail['rawAttributes']
                                if '\t' not in raw and 'gene_id' not in raw:
                                    raw='; '.join(k+' "'+str(v).replace('"','')+'"' for k,v in attrs.items() if k in {'gene_id','transcript_id','gene_name'})+';'
                                stream.write('\t'.join(map(str,(coord['chrom'],m['label'],detail['feature'] or 'gene',coord['start'],coord['end'],'.',detail['strand'],'.',raw)))+'\n')
                run['locusInputFile']=str(dest.relative_to(output));loci[m['label']]=dest
        overview=dict(taskId=owner,genomeBuild=assembly,variantCount=n,sampleCount=0,datasetType='ANNOTATED_SV',svTypeCounts=dict(counts),
                      chromosomeCounts=dict(db.execute('SELECT chrom,count(*) FROM variants GROUP BY chrom')),lengthBins={},filterCounts={},alleleFrequencyBins={},carrierBins={},alleleFrequencyStatusCounts={'missing':n})
        genes=finish_indexes(db,overview,resources)
        export=output/'export';(export/'data').mkdir(parents=True,exist_ok=True);(export/'assets').mkdir(exist_ok=True)
        manifest=dict(taskId=owner,assembly={'value':assembly},engine=VERSION,engineProfile=profile,analysisLock=lock,resourceSnapshots=resources,resourceRuns=runs,reportSchemaVersion=2,storageSchemaVersion=4,
                      detailStorage='shared_package',offlineScope='summary_only',offlineExplorerAvailable=False,offlineVariantIndexAvailable=True,genotypesIncluded=False,
                      analysisScope=dict(status='first_n_records' if truncated else 'full',description=f'{n} sites; shared reference details resolved by package digest'),knownSvFilters=settings,
                      countDefinitions=overview['countDefinitions'],durationSeconds=time.monotonic()-started)
        for name,value in [('overview',overview),('resources',resources),('manifest',manifest),('resource-runs',runs),('genes',genes),('figures',{})]:
            db.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)',(name,canonical(value).decode()));atomic_json(export/'data'/(name+'.json'),value)
        # Compact offline index only; never materialize shared raw details by default.
        offline_summary_assets(db,export)
        if loci:
            from svlink_report_export.build_report import write_locus_assets
            from svlink_report_export.locus import build_indexes
            write_locus_assets({'genes':genes,'manifest':manifest},export,build_indexes(loci,{str(g.get(k,'')) for g in genes for k in ('id','symbol')}))
        atomic_json(output/'resource-runs.json',runs);atomic_json(output/'engine-manifest.json',manifest)
        db.commit();db.close();os.replace(temp,output/'results.sqlite');refresh(export)
        return manifest
    except Exception:
        db.close();temp.unlink(missing_ok=True);raise


def annotate(registry,input_path,output,refs,assembly='GRCh38',profile='local_custom',plan='auto',filters=None,owner=None,max_records=None):
    owner=owner or 'task-'+uuid.uuid4().hex
    work_owner='work-'+uuid.uuid4().hex
    try:
        result=_annotate(registry,input_path,output,refs,assembly,profile,plan,filters,owner,max_records,work_owner)
        registry.pin(owner,[item['packageDigest'] for item in result['analysisLock']['resources']])
        return result
    finally:registry.release(work_owner)
