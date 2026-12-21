#!/usr/bin/env python3
"""Derive selected reference payloads without changing coordinates or overwriting originals."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import uuid
from resource_inventory import atomic, hashes, now, scan
from resource_guidance import fingerprint

HERE=Path(__file__).resolve().parent
ITEMS=[('1000g_sv','0001-1000G_SV_freezeV3_GRCh38','1000G_SV_freezeV3_GRCh38.ecc','vcf'),
       ('hgsvc3_insdel','0004-HGSVC3_INSDEL_GRCh38','HGSVC3_INSDEL_GRCh38.ecc','vcf'),
       ('hgsvc3_inv','0005-HGSVC3_INV_GRCh38','HGSVC3_INV_GRCh38.ecc','vcf'),
       ('encode','0006-ENCODE_cCRE_GRCh38','ENCODE_cCRE_GRCh38.ecc','ccre')]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path('/srv/svlink/resources'))
    p.add_argument('--sources',type=Path,help='Directory with the four source basenames; otherwise fixed selected repair batch')
    p.add_argument('--output',type=Path)
    p.add_argument('--java',default=os.environ.get('JAVA_BIN',shutil.which('java17') or 'java'))
    p.add_argument('--javac',default=os.environ.get('JAVAC_BIN','javac'))
    p.add_argument('--heap',default='2g')
    p.add_argument('--only',help='Comma-separated IDs: 1000g_sv,hgsvc3_insdel,hgsvc3_inv,encode')
    p.add_argument('--run',action='store_true');p.add_argument('--refresh-inventory',action='store_true')
    a=p.parse_args();root=a.root.resolve()
    only=set(a.only.split(',')) if a.only else {r[0] for r in ITEMS}
    if not only or not only<={r[0] for r in ITEMS}:p.error('Unknown or empty resource selection')
    selected=[]
    for rid,folder,name,mode in ITEMS:
        if rid not in only:continue
        source=(a.sources/name if a.sources else root/'repairs/audit-sort-20261020T010031Z-32365de7'/folder/name).resolve()
        if not source.is_file():p.error('Missing source: '+str(source))
        selected.append((rid,source,mode));print('[PLAN] {} {} {}'.format(rid,mode,source),flush=True)
    if not a.run:return
    output=(a.output or root/'derived'/('sites-only-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8])).resolve()
    if output.exists():p.error('Use a new output directory; never overwrite')
    output.mkdir(parents=True);classes=output/'classes';classes.mkdir()
    jar=root/'runtime/ecc-alpha-5.1.jar';sdfa=root/'runtime/SDFA5.0.jar'
    parser=HERE/'AnnotateEccProgram.java'
    if not parser.exists():parser=Path(os.environ.get('SDFA_HOME',HERE.parents[1]/'.local/SDFA5.0'))/'src/edu/sysu/pmglab/sdfa/command/AnnotateEccProgram.java'
    cp=str(sdfa)+os.pathsep+str(jar)
    # Use source/target instead of --release: the server may expose a Java 8
    # javac while java17 is selected for execution.
    subprocess.run([a.javac,'-source','8','-target','8','-cp',cp,'-d',str(classes),str(parser),
        str(HERE/'AuditResourceEcc.java'),str(HERE/'SitesOnlyResourceEcc.java')],check=True)
    cp=str(classes)+os.pathsep+cp
    status=[];catalog=[]
    audit_run=root/'management/ecc-audits'/('sites-only-'+output.name)
    audit_run.mkdir(parents=True,exist_ok=False);audit_reports=[]
    for rid,source,mode in selected:
        stage=output/(rid+'.building');stage.mkdir();target=stage/source.name;before=fingerprint(source)
        try:
            for kind,command,outputs in [
                ('convert',['SitesOnlyResourceEcc','write',str(source),str(target),mode],[target,Path(str(target)+'.stats.json')]),
                ('verify',['SitesOnlyResourceEcc','verify',str(source),str(target),mode],[]),
                ('verify',['AuditResourceEcc',str(target),str(stage/'audit.json')],[stage/'audit.json'])]:
                args=[sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(stage/'operations'),
                    '--resource-id',rid,'--assembly','GRCh38','--kind',kind,'--java',a.java,'--heap',a.heap,
                    '--input',str(source),'--script',str(HERE/'SitesOnlyResourceEcc.java')]
                for item in outputs:args+=['--output',str(item)]
                subprocess.run(args+['--',a.java,'-Xmx'+a.heap,'-cp',cp,*command],check=True)
            audit=json.loads((stage/'audit.json').read_text());stats=json.loads(Path(str(target)+'.stats.json').read_text())
            if audit['status']!='PASSED' or fingerprint(source)!=before:raise ValueError('Source changed or audit failed')
            ih,oh=hashes(source,{},'all'),hashes(target,{},'all')
            if fingerprint(source)!=before:raise ValueError('Source changed during hashing')
            prior=json.loads((source.parent/'manifest.json').read_text()) if (source.parent/'manifest.json').is_file() else {}
            release=prior.get('release','legacy-source-identity-unverified')
            manifest=dict(schema='sdfa-resource-build/v1',resourceId=rid,assembly='GRCh38',release=release,
                generatedAt=now(),host=socket.gethostname(),javaHeap=a.heap,sourceIdentityVerified=False,
                source=dict(path=str(source),hashes=ih),originalUntouched=True,publicDeploymentEnabled=False,
                transformation='remove FORMAT/sample columns' if mode=='vcf' else 'cCRE BED9+1 to JSON attributes',
                coordinateChanges=0,stats=stats,parserSourceSha256=hashes(parser,{},'all')['sha256'],
                files={target.name:dict(bytes=target.stat().st_size,md5=oh['md5'],sha256=oh['sha256'])})
            atomic(stage/'manifest.json',json.dumps(manifest,indent=2));final=output/rid;stage.rename(final)
            report=audit_run/('{:04d}.json'.format(len(audit_reports)))
            published=final/source.name
            audit.update(path=str(published),fingerprint=fingerprint(published),resourceId=rid,assemblyBinding='GRCh38',
                checkedAt=now(),host=socket.gethostname(),reportPath=str(report),contentVerification='full-source-derived-field-comparison')
            atomic(report,json.dumps(audit,indent=2))
            audit_reports.append(dict(path=str(published),report=str(report)))
            category='regulatory' if mode=='ccre' else 'known_sv'
            catalog.append(dict(id=rid,label={'1000g_sv':'1000G SV','hgsvc3_insdel':'HGSVC3 INS/DEL','hgsvc3_inv':'HGSVC3 INV','encode':'ENCODE cCRE'}[rid],
                assembly='GRCh38',release=release,category=category,path=str(final/source.name),available=True,defaultSelected=False,
                sourceIdentityVerified=False))
            status.append(dict(resource=rid,status='SUCCEEDED',path=str(final/source.name),records=stats['records']))
            print('[SUCCEEDED] '+str(final/source.name),flush=True)
        except Exception as error:
            atomic(stage/'failure.json',json.dumps(dict(error=str(error),source=str(source))))
            status.append(dict(resource=rid,status='FAILED',error=str(error)));print('[FAILED] {} {}'.format(rid,error),flush=True)
        atomic(output/'status.json',json.dumps(status,indent=2))
    atomic(output/'test-catalog.json',json.dumps(catalog,indent=2))
    atomic(audit_run/'summary.json',json.dumps(dict(schema='sdfa-ecc-audit-run/v1',files=audit_reports,
        generatedAt=now(),status='SUCCEEDED' if len(audit_reports)==len(selected) else 'FAILED'),indent=2))
    if a.refresh_inventory:scan([root],HERE/'resource-plan.tsv',root/'management/report')
    print('[RESULTS] '+str(output),flush=True)
    if any(s['status']!='SUCCEEDED' for s in status):raise SystemExit(1)


if __name__=='__main__':main()
