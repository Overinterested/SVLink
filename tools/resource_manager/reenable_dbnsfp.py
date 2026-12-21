#!/usr/bin/env python3
"""Plan/check/install assembly-specific dbNSFP generations on a compute node."""
import argparse
import datetime as dt
import fcntl
import gzip
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import uuid

HERE=Path(__file__).resolve().parent


def save(path,value):
    partial=path.with_name(path.name+'.partial')
    partial.write_text(json.dumps(value,indent=2)+'\n')
    partial.replace(path)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path('/srv/svlink/resources'))
    p.add_argument('--java',default=str(Path.home()/'bin/java17'))
    p.add_argument('--javac',default=str(Path.home()/'bin/javac17'))
    p.add_argument('--jar',default='jar')
    p.add_argument('--heap',default='80g',help='Java heap ceiling for coordinate-index copy/verification')
    p.add_argument('--build-heap',default='8g')
    p.add_argument('--threads',type=int,default=4)
    p.add_argument('--sort-memory',default='4G')
    p.add_argument('--grch38-ecc',type=Path)
    p.add_argument('--grch37-ecc',type=Path)
    p.add_argument('--grch37-source',type=Path)
    p.add_argument('--output',type=Path)
    p.add_argument('--build-missing-grch37',action='store_true')
    p.add_argument('--refresh-inventory',action='store_true')
    p.add_argument('--run',action='store_true')
    a=p.parse_args();root=a.root.resolve()
    base=root/'releases/2026-10-09/GRCh38/snv/dbnsfp'
    source=a.grch37_source or base/'dbNSFP5.4a_grch37.gz'
    ecc38=a.grch38_ecc or base/'ecc-builds/20261012T003212Z-7851/dbNSFP.ecc'
    for assembly,path in [('GRCh38',ecc38),('GRCh37',a.grch37_ecc)]:
        print('[PLAN] {} ecc={} exists={}'.format(assembly,path,bool(path and path.is_file())),flush=True)
    print('[PLAN] missing GRCh37 build={} source={}; hg19_chr/hg19_pos(1-based), no LiftOver'.format(a.build_missing_grch37,source),flush=True)
    if not a.run:return
    if socket.gethostname().split('.')[0].lower().startswith(('web','app','login','pogweb')):
        p.error('Run --run on a compute node such as compute01, never on a login/web node')
    (root/'management').mkdir(exist_ok=True)
    lock=(root/'management/dbnsfp-reenable.lock').open('w')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:p.error('Another dbNSFP check/build is running for this root')
    if a.threads<1:p.error('threads must be positive')
    if not ecc38.is_file():p.error('Missing GRCh38 ECC: '+str(ecc38))
    if not a.grch37_ecc and a.build_missing_grch37:
        if not source.is_file():p.error('Missing GRCh37 source: '+str(source))
        with gzip.open(str(source),'rt') as f:
            header=f.readline().rstrip('\n').split('\t')
            if not {'hg19_chr','hg19_pos(1-based)','ref','alt'}.issubset(header):p.error('Missing explicit GRCh37 coordinate columns')
        required=source.stat().st_size*6+ecc38.stat().st_size
        if shutil.disk_usage(root).free<required:p.error('Insufficient working space: conservative budget {} GiB'.format(round(required/1024**3)))
    runid=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
    out=(a.output or root/'derived/dbnsfp-context'/runid).resolve()
    if not out.is_relative_to(root):
        p.error('--output must be within --root so the resource auditor can use its bindings')
    out.mkdir(parents=True,exist_ok=False)
    classes=out/'classes';classes.mkdir()
    cp=str(classes)+os.pathsep+str(root/'runtime/*')
    runtime=HERE/'dbnsfp-runtime-src'
    if not runtime.is_dir():runtime=HERE.parent/'annotation/runtime-src'
    sources=[runtime/n for n in ('AnnotateEccProgram.java','SpecializedEccProgram.java','GeneFeatureEcc.java','EccCoordinateIndex.java','TypedAttributeJson.java','DbnsfpContextProgram.java')]+[HERE/'DbnsfpEccInspect.java']
    subprocess.run([a.javac,'-source','8','-target','8','-cp',cp,'-d',str(classes)]+list(map(str,sources)),check=True)
    subprocess.run([a.jar,'cf',str(out/'dbnsfp-context.jar'),'-C',str(classes),'.'],check=True)
    status=[]
    def operation(assembly,kind,name,command,inputs=(),outputs=(),heap=None):
        args=[sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(out/assembly/'operations'/name),
              '--resource-id','dbnsfp','--assembly',assembly,'--kind',kind,'--release','5.4a',
              '--java',a.java,'--heap',heap or a.heap,'--threads',str(a.threads),'--sort-memory',a.sort_memory,
              '--coordinates','1-based-inclusive','--license-status','review_required','--script',str(Path(__file__))]
        for path in inputs:args+=['--input',str(path)]
        for path in outputs:args+=['--output',str(path)]
        subprocess.run(args+['--']+list(map(str,command)),check=True)
    def java(name,*args):return [a.java,'-Xmx'+a.heap,'-cp',cp,'edu.sysu.pmglab.sdfa.command.'+name]+list(map(str,args))
    for assembly,source_ecc in [('GRCh38',ecc38),('GRCh37',a.grch37_ecc)]:
        dest=out/assembly;dest.mkdir(exist_ok=True)
        entry=dict(resourceId='dbnsfp',assembly=assembly,status='RUNNING');status.append(entry);save(out/'status.json',status)
        try:
            if source_ecc is None:
                if not a.build_missing_grch37:
                    entry.update(status='NOT_READY',reason='GRCh37 ECC missing; use --build-missing-grch37');continue
                built=dest/'grouped-source'
                env=dict(os.environ,JAVA_BIN=a.java,JAVAC_BIN=a.javac,PYTHON_BIN=sys.executable,
                         DBNSFP_HEAP=a.build_heap,DBNSFP_THREADS=str(a.threads),DBNSFP_SORT_MEMORY=a.sort_memory)
                builder=HERE/'dbnsfp-builder/build_dbnsfp_ecc.sh'
                if not builder.is_file():builder=HERE.parent/'annotation/build_dbnsfp_ecc.sh'
                command=['env']+[k+'='+env[k] for k in ('JAVA_BIN','JAVAC_BIN','PYTHON_BIN','DBNSFP_HEAP','DBNSFP_THREADS','DBNSFP_SORT_MEMORY')]
                command+=['bash',str(builder),'--input',str(source),'--output',str(built),'--assembly','GRCh37','--ecc-jar',str(root/'runtime/ecc-alpha-5.1.jar')]
                operation(assembly,'convert','build',command,[source],[built/'manifest.json'],a.build_heap)
                source_ecc=built/'dbNSFP.ecc'
            indexed=dest/'dbNSFP.ecc'
            operation(assembly,'convert','coordinate-index',java('EccCoordinateIndex','build',source_ecc,indexed,1000000),[source_ecc],[indexed])
            operation(assembly,'verify','coordinate-verify',java('EccCoordinateIndex','verify',source_ecc,indexed),[source_ecc,indexed])
            context=dest/'context.ecc'
            operation(assembly,'verify','context-install',java('DbnsfpContextProgram','install','--ecc',indexed,'--assembly',assembly,'--context',context,'--release','5.4a'),[indexed],[context])
            operation(assembly,'verify','context-validate',java('DbnsfpContextProgram','validate','--context',context),[context,indexed])
            m=json.loads(subprocess.check_output(java('DbnsfpContextProgram','validate','--context',context),universal_newlines=True).splitlines()[-1]);probe=dest/'smoke.json'
            sample=json.loads(subprocess.check_output(java('DbnsfpEccInspect',indexed),universal_newlines=True).splitlines()[-1])
            save(dest/'inspection.json',sample)
            if not sample['samples']:raise ValueError('Empty generation')
            first=sample['samples'][0]
            operation(assembly,'verify','query-smoke',java('DbnsfpContextProgram','records','--context',context,'--chrom',first['contig'],'--start',first['start'],'--end',first['end'],'--limit',1,'--output',probe),[context],[probe])
            if not json.loads(probe.read_text())['items']:raise ValueError('Positive query returned no records')
            entry.update(status='PASSED',path=str(indexed),context=str(context),records=m['records'],release='5.4a',
                         eccSha256=m['eccSha256'],generation=m['generation'],activeCatalogChanged=False)
            from resource_guidance import fingerprint
            audit=root/'management/ecc-audits'/('dbnsfp-'+runid)/('0000-'+assembly+'.json')
            audit.parent.mkdir(parents=True,exist_ok=True)
            save(audit,dict(schema='sdfa-ecc-stream-audit/v1',resourceId='dbnsfp',assemblyBinding=assembly,
                 status='PASSED',path=str(indexed),fingerprint=fingerprint(indexed),expectedRecords=m['records'],recordsRead=m['records'],
                 scanComplete=True,checkedAt=dt.datetime.now(dt.timezone.utc).isoformat(),host=socket.gethostname(),
                 rangeCheck='PASSED',positionSort='PASSED',contigSort='PASSED',issues={},reportPath=str(audit),
                 auditScope='Index field projection, full coordinate-index oracle, identical compressed payload, context install scan; all other attributes not decoded',
                 operations=str(dest/'operations')))
        except Exception as e:
            entry.update(status='FAILED',error=str(e));print('[FAILED] {} {}'.format(assembly,e),flush=True)
        finally:
            save(out/'status.json',status)
    # Keep explicit, independently validated binding pointers for each assembly.
    # These point directly to Options-only ECC files; status.json remains run evidence.
    for entry in status:
        pointer=root/'management'/('dbnsfp-context-'+entry['assembly']+'.ecc-path')
        if entry['status']=='PASSED':
            temporary=pointer.with_name(pointer.name+'.partial')
            temporary.write_text(entry['context']+'\n')
            temporary.replace(pointer)
    settings=[]
    for entry in status:
        if entry['status']=='PASSED':
            key='SDFA_DBNSFP_CONTEXT_ECC' if entry['assembly']=='GRCh38' else 'SVLINK_DBNSFP_CONTEXT_ECC_GRCH37'
            settings.append(key+'='+entry['context'])
    (out/'dbnsfp-candidate.env').write_text('\n'.join(settings)+'\n')
    if a.refresh_inventory:
        subprocess.run([sys.executable,str(HERE/'resource_inventory.py'),'--root',str(root),'--output',str(root/'management/report')],check=True)
    print('[RESULTS] '+str(out),flush=True)
    print('Candidate context ECC bindings only. Deploy the updated backend/runtime and configure both assembly paths before restarting SVLink.',flush=True)
    if any(s['status']!='PASSED' for s in status):raise SystemExit(1)


if __name__=='__main__':main()
