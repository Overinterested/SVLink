#!/usr/bin/env python3
"""Serial fresh audits and conditional ECC repairs; originals are immutable."""
import argparse
import csv
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import uuid

from resource_inventory import scan, atomic, now, hashes, read_json
from resource_guidance import fingerprint

HERE = Path(__file__).resolve().parent
SORT_ISSUES = {'POSITION_ORDER', 'CONTIG_REAPPEARED', 'CONTIG_RANK_ORDER'}
REPAIRABLE = SORT_ISSUES | {'MISSING_RANGE_OPTION', 'RANGE_OPTION_MISMATCH', 'RECORD_COUNT_OPTION'}


def repair_mode(audit):
    if audit.get('status') == 'PASSED': return 'PASSED'
    issues = set(audit.get('issues', {}))
    if not audit.get('scanComplete') or not audit.get('recordsRead') or not issues or not issues <= REPAIRABLE:
        return 'NEEDS_REBUILD'
    return 'sort' if issues & SORT_ISSUES else 'options'


def failed_files(snapshot, only=None):
    files = {}
    for row in snapshot['resources']:
        if row['resourceId'] == 'dbnsfp' or only and row['resourceId'] not in only: continue
        for f in row['files']:
            if f['kind']=='ecc' and not f.get('partial') and f.get('streamAudit', {}).get('status')=='FAILED':
                files.setdefault(f['path'], (f, row['resourceId'], row['assembly']))
    for f in snapshot.get('unassigned', []):
        if not only and f['kind']=='ecc' and not f.get('partial') and f.get('streamAudit', {}).get('status')=='FAILED':
            files.setdefault(f['path'], (f,'unassigned','Independent'))
    return list(files.values())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path('/srv/svlink/resources'))
    p.add_argument('--jar',type=Path)
    p.add_argument('--java',default=os.environ.get('JAVA_BIN',shutil.which('java17') or 'java'))
    p.add_argument('--javac',default=os.environ.get('JAVAC_BIN','javac'))
    p.add_argument('--heap',default='60g',help='Sorter JVM maximum heap; native memory requires additional headroom')
    p.add_argument('--threads',type=int,default=4)
    p.add_argument('--only',help='Optional comma-separated resource IDs')
    p.add_argument('--run',action='store_true')
    args=p.parse_args();root=args.root.resolve()
    if not root.is_dir() or args.threads<1:p.error('Existing root and positive threads required')
    audit_root=root/'management/ecc-audits';audit_root.mkdir(parents=True,exist_ok=True)
    with (audit_root/'.lock').open('w') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:p.error('Another ECC audit/repair is running for this root')
        snapshot=scan([root],HERE/'resource-plan.tsv',root/'management/report')
        selected=failed_files(snapshot,set(args.only.split(',')) if args.only else None)
        for f,rid,build in selected:print('[PLAN] {} {} {}'.format(rid,build,f['path']),flush=True)
        print('[SELECTED] {} failed files; dbNSFP excluded'.format(len(selected)),flush=True)
        if not args.run:return
        jar=(args.jar or root/'runtime/ecc-alpha-5.1.jar').resolve()
        if not jar.is_file():p.error('Missing ECC jar; specify --jar')
        run_id=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
        run=audit_root/run_id;classes=run/'classes';classes.mkdir(parents=True)
        subprocess.run([args.javac,'-cp',str(jar),'-d',str(classes),str(HERE/'AuditResourceEcc.java'),str(HERE/'RepairResourceEcc.java')],check=True)
        cp=str(classes)+os.pathsep+str(jar)
        batch=root/'repairs'/('audit-sort-'+run_id);batch.mkdir(parents=True)
        summary=dict(schema='sdfa-ecc-audit-run/v1',runId=run_id,startedAt=now(),status='RUNNING',files=[],
            java=args.java,sortHeap=args.heap,threads=args.threads,excludedResourceIds=['dbnsfp'],
            eccRuntime=hashes(jar,{},'all'))
        outcomes=[]
        def save():
            atomic(run/'summary.json',json.dumps(summary,ensure_ascii=False,indent=2))
            atomic(audit_root/'latest.json',json.dumps(dict(manifest=str(run/'summary.json'))))
            with (batch/'status.tsv').open('w',newline='') as stream:
                writer=csv.writer(stream,delimiter='\t');writer.writerow(['resource','assembly','status','source','output','reason'])
                writer.writerows(outcomes)
        def measured(rid,build,kind,stage,inputs,outputs,command,heap,checksum=False):
            cmd=[sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(stage/'operations'),
                '--resource-id',rid,'--assembly',build,'--kind',kind,'--java',args.java,'--heap',heap,
                '--threads',str(args.threads),'--script',str(HERE/'RepairResourceEcc.java')]
            for path in inputs:cmd+=['--input',str(path)]
            for path in outputs:cmd+=['--output',str(path)]
            if checksum:cmd+=['--hash']
            return subprocess.run(cmd+['--']+command).returncode
        def audit(source,rid,build,number):
            report=run/('{:04d}.json'.format(number));before=fingerprint(source)
            operations=run/('{:04d}-metrics'.format(number))
            code=measured(rid,build,'verify',operations,[source],[report],
                [args.java,'-Xmx512m','-cp',cp,'AuditResourceEcc',str(source),str(report)],'512m')
            value=read_json(report) if report.is_file() else dict(schema='sdfa-ecc-stream-audit/v1',status='FAILED',
                scanComplete=False,issues={'PROCESS_FAILED':1})
            value.update(path=str(source),fingerprint=before,resourceId=rid,assemblyBinding=build,
                checkedAt=now(),host=socket.gethostname(),reportPath=str(report),operations=str(operations/'operations'))
            if code and value.get('status')=='PASSED':value.update(status='FAILED',scanComplete=False)
            if fingerprint(source)!=before:
                value.update(status='FAILED',scanComplete=False);value.setdefault('issues',{})['FILE_CHANGED_DURING_AUDIT']=1
            atomic(report,json.dumps(value,ensure_ascii=False,indent=2));summary['files'].append(dict(path=str(source),report=str(report)));save()
            return value
        save()
        try:
            for i,(file,rid,build) in enumerate(selected):
                source=Path(file['path']);before=fingerprint(source)
                print('[RECHECK] '+str(source),flush=True)
                try:
                    value=audit(source,rid,build,2*i);mode=repair_mode(value)
                    if mode in ('PASSED','NEEDS_REBUILD'):
                        outcomes.append([rid,build,mode,str(source),'',json.dumps(value.get('issues',{}))]);save();continue
                    final=batch/('{:04d}-'.format(i)+source.stem);stage=final.with_name(final.name+'.building');stage.mkdir()
                    output=stage/source.name
                    code=measured(rid,build,'convert',stage,[source],[output],
                        [args.java,'-Xmx'+args.heap,'-cp',cp,'RepairResourceEcc',str(source),str(output),mode,str(args.threads)],args.heap,True)
                    if code:raise ValueError('Java repair failed; inspect '+str(stage/'operations'))
                    checked=audit(output,rid,build,2*i+1)
                    if checked.get('status')!='PASSED' or checked.get('recordsRead')!=value.get('recordsRead') or fingerprint(source)!=before:
                        raise ValueError('Full post-repair audit/count/source fingerprint failed')
                    digest=hashes(output,{},'all')
                    manifest=dict(schema='sdfa-resource-build/v1',resourceId=rid,assembly=build,
                        release=file.get('metadata',{}).get('release') or 'legacy-source-identity-unverified',generatedAt=now(),
                        source=dict(path=str(source),hashes=hashes(source,{},'all')),sourceAudit=value['reportPath'],
                        repair=mode,javaHeap=args.heap,threads=args.threads,originalUntouched=True,publicDeploymentEnabled=False,
                        sortOrder='contig_rank when present,contig,start/startPos,end/endPos',
                        rangeConvention='0-based-inclusive record indices',stats=dict(records=checked['recordsRead']),
                        files={source.name:dict(bytes=output.stat().st_size,md5=digest['md5'],sha256=digest['sha256'])})
                    atomic(stage/'manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2));stage.rename(final)
                    published=final/source.name
                    # Rename changes ctime: bind the already-completed scan to the final unchanged file.
                    checked.update(path=str(published),fingerprint=fingerprint(published),stagingPath=str(output))
                    atomic(Path(checked['reportPath']),json.dumps(checked,ensure_ascii=False,indent=2))
                    summary['files'][-1]['path']=str(published)
                    outcomes.append([rid,build,'REPAIRED',str(source),str(published),mode])
                    print('[REPAIRED] '+str(published),flush=True)
                except (OSError,ValueError,subprocess.CalledProcessError) as error:
                    outcomes.append([rid,build,'FAILED',str(source),'',str(error)]);print('[FAILED] '+str(error),flush=True)
                save()
            summary['status']='FAILED' if any(r[2] in ('FAILED','NEEDS_REBUILD') for r in outcomes) else 'SUCCEEDED'
        except BaseException:
            summary['status']='INTERRUPTED';raise
        finally:
            summary['finishedAt']=now();save();scan([root],HERE/'resource-plan.tsv',root/'management/report')
        print('[STATUS] '+str(batch/'status.tsv'),flush=True)
        if summary['status']!='SUCCEEDED':raise SystemExit(1)


if __name__=='__main__':main()
