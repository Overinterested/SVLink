#!/usr/bin/env bash
# Standalone migration runner; bundled runtime means the server needs no compiler.
set -euo pipefail
export GENE_MIGRATION_BUNDLE="$(cd -- "$(dirname -- "$0")" && pwd)"
exec "${PYTHON_BIN:-python3}" - "$@" <<'PY'
import sys
if sys.version_info < (3,6):
    raise SystemExit('ERROR: Python >=3.6 is required; selected '+sys.executable+' ('+sys.version.split()[0]+'). Set PYTHON_BIN to a newer Python executable.')
import argparse, ctypes, datetime, errno, fcntl, hashlib, json, math, os, platform, re
import shutil, signal, subprocess, tempfile, threading, time
from pathlib import Path

def publish_without_replacing(source,target):
    """Publish atomically without replacing even an empty or dangling target."""
    libc=ctypes.CDLL(None,use_errno=True);left=os.fsencode(source);right=os.fsencode(target)
    if platform.system()=='Darwin':
        call=libc.renamex_np;call.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint]
        code=call(left,right,4)  # RENAME_EXCL
    elif platform.system()=='Linux':
        call=getattr(libc,'renameat2',None)
        if call is not None:
            call.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
            code=call(-100,left,-100,right,1)  # AT_FDCWD, RENAME_NOREPLACE
        else:
            number={'x86_64':316,'aarch64':276}.get(platform.machine())
            if number is None:raise RuntimeError('renameat2 is unavailable for this architecture')
            libc.syscall.restype=ctypes.c_long
            code=libc.syscall(ctypes.c_long(number),ctypes.c_int(-100),ctypes.c_char_p(left),ctypes.c_int(-100),ctypes.c_char_p(right),ctypes.c_uint(1))
    else:raise RuntimeError('Migration supports Linux and macOS only')
    if code==0:return 'rename-noreplace'
    error=ctypes.get_errno()
    if error not in (errno.EINVAL,errno.ENOSYS,errno.EOPNOTSUPP):
        raise OSError(error,os.strerror(error),str(target))
    # Some shared filesystems reject rename flags. Symlink creation is also
    # atomic and exclusive; the verified source directory remains its backing.
    os.symlink(os.path.relpath(source,Path(target).parent),target,target_is_directory=True)
    return 'symlink-noreplace'

def main():
    parser=argparse.ArgumentParser(description='Convert selected GRCh38, GRCh37 and CHM13 gene ECCs to verified gene/RNA v2; publish a new directory; never replace live resources.')
    parser.add_argument('--gencode',type=Path,help='Existing flat GRCh38 GENCODE ECC')
    parser.add_argument('--refseq',type=Path,help='Existing flat GRCh38 RefSeq ECC')
    parser.add_argument('--gencode-grch37-gtf',type=Path,help='GRCh37 GENCODE source GTF/GTF.gz')
    parser.add_argument('--gencode-grch37-assembly-report',type=Path,help='Assembly report matching --gencode-grch37-gtf')
    parser.add_argument('--refseq-grch37-gtf',type=Path,help='GRCh37 RefSeq source GTF/GTF.gz')
    parser.add_argument('--refseq-grch37-assembly-report',type=Path,help='Assembly report matching --refseq-grch37-gtf')
    parser.add_argument('--refseq-chm13',type=Path,help='Existing full-feature flat T2T-CHM13v2.0 RefSeq ECC')
    parser.add_argument('--output',type=Path,required=True,help='New release directory (must not exist)')
    args=parser.parse_args()
    specs=[]
    for rid,label,assembly,source,report,release in [
        ('gene','GENCODE','GRCh38',args.gencode,None,None),
        ('refseq','RefSeq','GRCh38',args.refseq,None,None),
        ('gene_grch37','GENCODE','GRCh37',args.gencode_grch37_gtf,args.gencode_grch37_assembly_report,'v44lift37'),
        ('refseq_grch37','RefSeq','GRCh37',args.refseq_grch37_gtf,args.refseq_grch37_assembly_report,'GCF_000001405.25_GRCh37.p13'),
        ('refseq_chm13','RefSeq','T2T-CHM13v2.0',args.refseq_chm13,None,None)]:
        if source is not None:
            is_gtf=rid in ('gene_grch37','refseq_grch37')
            specs.append(dict(id=rid,label=label,assembly=assembly,path=source.expanduser().resolve(),
                              sourceType='gtf' if is_gtf else 'ecc',assemblyReport=report.expanduser().resolve() if report else None,
                              release=release,modelName=rid.replace('_','-')))
    for source,report,name in [(args.gencode_grch37_gtf,args.gencode_grch37_assembly_report,'GENCODE GRCh37'),
                               (args.refseq_grch37_gtf,args.refseq_grch37_assembly_report,'RefSeq GRCh37')]:
        if (source is None)!=(report is None):parser.error(name+' requires both GTF and assembly report')
    if not specs:parser.error('Provide at least one source ECC or GRCh37 GTF with its assembly report')
    if any(not spec['path'].is_file()for spec in specs):raise ValueError('Source ECC/GTF does not exist')
    if any(spec['assemblyReport'] is not None and not spec['assemblyReport'].is_file()for spec in specs):raise ValueError('Assembly report does not exist')
    if len({os.path.realpath(spec['path'])for spec in specs})!=len(specs):raise ValueError('Each resource must have a distinct source file')
    if any(spec['assemblyReport'] is not None and os.path.samefile(spec['path'],spec['assemblyReport'])for spec in specs):raise ValueError('GTF and assembly report must be distinct files')
    bundle=Path(os.environ['GENE_MIGRATION_BUNDLE']);runtime=bundle/'runtime'
    manifest=json.loads((bundle/'bundle-manifest.json').read_text())
    if manifest.get('schema')!='svlink-gene-migration-bundle/v1':raise ValueError('Unsupported bundle manifest')
    def sha(path):
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for data in iter(lambda:stream.read(1024*1024),b''):h.update(data)
        return h.hexdigest()
    for name,expected in manifest['files'].items():
        file=(bundle/name).resolve()
        if os.path.commonpath([str(bundle.resolve()),str(file)])!=str(bundle.resolve()):
            raise ValueError('Invalid bundle path')
        if not file.is_file()or sha(file)!=expected:raise ValueError('Bundle SHA256 mismatch: '+name)
    for name in ['annotate-ecc-svlink.jar','ecc-alpha-5.1.jar','SDFA5.0.jar','gene-ecc-preflight.jar']:
        if 'runtime/'+name not in manifest['files']:raise ValueError('Missing pinned runtime: '+name)
    java=shutil.which(os.environ.get('JAVA_BIN','java'))
    if java is None:raise ValueError('Java executable not found; set JAVA_BIN to an executable, e.g. $HOME/bin/java17')
    heap=os.environ.get('GENE_BUILD_HEAP','768m')
    if not re.fullmatch(r'[1-9][0-9]*[mMgG]',heap):raise ValueError('GENE_BUILD_HEAP must be e.g. 768m or 1g')
    source_heap=os.environ.get('GENE_SOURCE_HEAP','4g')
    if not re.fullmatch(r'[1-9][0-9]*[mMgG]',source_heap):raise ValueError('GENE_SOURCE_HEAP must be e.g. 2g or 4g')
    source_threads=os.environ.get('GENE_SOURCE_THREADS','2')
    if not re.fullmatch(r'[1-9][0-9]*',source_threads):raise ValueError('GENE_SOURCE_THREADS must be a positive integer')
    required=float(os.environ.get('GENE_MIN_FREE_GIB','30'))
    if not math.isfinite(required)or required<0:raise ValueError('GENE_MIN_FREE_GIB must be finite and nonnegative')
    version=subprocess.run([java,'-version'],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
    java_version=(version.stdout+'\n'+version.stderr).strip()
    print('Python executable: '+sys.executable,flush=True)
    print('Python version: '+platform.python_version(),flush=True)
    print('Java executable: '+java,flush=True)
    print(java_version,flush=True)
    for tool in ['sort','ps','gzip']:
        if shutil.which(tool)is None:raise ValueError('Required system command missing: '+tool)
    subprocess.run(['sort','-S','64M','-T',str(bundle)],input=b'',check=True,stdout=subprocess.DEVNULL)
    timer=Path('/usr/bin/time')
    if not timer.is_file():raise ValueError('Install /usr/bin/time (GNU time on Linux)')
    timeflags=['-l']if platform.system()=='Darwin'else['-v']
    subprocess.run([str(timer),*timeflags,java,'-version'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    output=args.output.expanduser().absolute();output.parent.mkdir(parents=True,exist_ok=True)
    with (output.parent/'.gene-rna-v2-migration.lock').open('a+b')as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Another migration holds the output-parent lock')
        if output.exists()or output.is_symlink():raise ValueError('Refusing to overwrite output: '+str(output))
        if shutil.disk_usage(output.parent).free<required*1024**3:raise ValueError('Insufficient free disk; require '+str(required)+' GiB')
        # Probe actual filesystem support before spending minutes on conversion.
        with tempfile.TemporaryDirectory(prefix='.gene-publish-probe-',dir=output.parent)as temp:
            left=Path(temp)/'left';right=Path(temp)/'right';left.mkdir();right.mkdir()
            try:publish_without_replacing(left,right)
            except FileExistsError:pass
            else:raise RuntimeError('Filesystem failed the no-replace publication check')
            right.rmdir();publication=publish_without_replacing(left,right)
        print('Publication mode: '+publication,flush=True)
        stage=Path(tempfile.mkdtemp(prefix='.'+output.name+'.building-',dir=output.parent));print('Working directory: '+str(stage),flush=True)
        report=dict(schema='svlink-gene-migration/v1',status='RUNNING',modelSchema='svevi-gene-rna/v2',assemblies=list(dict.fromkeys(spec['assembly'] for spec in specs)),heap=heap,sourceHeap=source_heap,pythonExecutable=sys.executable,pythonVersion=platform.python_version(),javaExecutable=java,javaVersion=java_version,publicationMode=publication,backingDirectory=str(stage) if publication=='symlink-noreplace' else str(output),startedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),bundleSha256=sha(bundle/'bundle-manifest.json'),resources=[])
        def save():
            (stage/'migration.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
        classpath=os.pathsep.join(str(runtime/name)for name in ['gene-ecc-preflight.jar','annotate-ecc-svlink.jar','SDFA5.0.jar','ecc-alpha-5.1.jar'])
        base=[java,'-Xms64m','-Xmx'+heap,'-Decc.cache='+str(stage/'.ecc-cache'),'-cp',classpath]
        mainclass='edu.sysu.pmglab.sdfa.command.'
        def tree_size():return sum(p.stat().st_size for p in stage.rglob('*')if p.is_file()and not p.is_symlink())
        def measured(label,command):
            stop=threading.Event();before=tree_size();state={'peak':before,'rss':0};process=None
            def monitor():
                while not stop.is_set():
                    try:
                        state['peak']=max(state['peak'],tree_size())
                        if process is not None:
                            snapshot=subprocess.run(['ps','-axo','pid=,ppid=,rss='],stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,check=True)
                            procs=[tuple(map(int,line.split()))for line in snapshot.stdout.splitlines()if len(line.split())==3];children={process.pid}
                            for _ in range(12):
                                more=children|{pid for pid,ppid,rss in procs if ppid in children}
                                if more==children:break
                                children=more
                            state['rss']=max(state['rss'],sum(rss*1024 for pid,ppid,rss in procs if pid in children))
                    except (OSError,subprocess.SubprocessError):pass
                    stop.wait(.25)
            thread=threading.Thread(target=monitor,daemon=True);thread.start();start=time.monotonic()
            try:
                with (stage/(label+'.log')).open('w')as log,(stage/(label+'.time.log')).open('w')as timing:
                    process=subprocess.Popen([str(timer),*timeflags,*command],stdout=log,stderr=timing,start_new_session=True)
                    try:code=process.wait()
                    except BaseException:
                        # A stopped nohup supervisor must not release its lock while
                        # Java or the external sort still writes into staging.
                        try:os.killpg(process.pid,signal.SIGTERM)
                        except ProcessLookupError:pass
                        try:process.wait(timeout=5)
                        except subprocess.TimeoutExpired:pass
                        # time can exit before Java/sort: kill any surviving group
                        # members even when the group leader has already finished.
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        process.wait()
                        raise
            finally:stop.set();thread.join()
            text=(stage/(label+'.time.log')).read_text()
            pattern=r'(\d+)\s+maximum resident set size'if platform.system()=='Darwin'else r'Maximum resident set size \(kbytes\):\s*(\d+)'
            found=re.search(pattern,text);after=tree_size()
            metrics=dict(seconds=time.monotonic()-start,exitCode=code,peakRssBytes=int(found[1])*(1 if platform.system()=='Darwin'else 1024)if found else None,peakProcessTreeRssBytesSampled=state['rss'],treeBytesBefore=before,treeBytesAfter=after,peakNewTreeBytesSampled=max(state['peak'],after)-before,samplingSeconds=.25)
            (stage/(label+'.metrics.json')).write_text(json.dumps(metrics,indent=2)+'\n')
            if code:raise RuntimeError(label+' failed; see '+str(stage/(label+'.time.log')))
            print(label+': '+json.dumps(metrics),flush=True);return metrics
        try:
            save();catalog=[];preflight={};source_ecc_dir=stage/'source-ecc';source_ecc_dir.mkdir()
            for spec in specs:
                rid=spec['id'];source_input=spec['path'];source_ecc=source_input
                source_info=dict(path=str(source_input),bytes=source_input.stat().st_size,sha256=sha(source_input),type=spec['sourceType'])
                if spec['assemblyReport'] is not None:
                    report_path=spec['assemblyReport'];source_info['assemblyReport']=dict(path=str(report_path),bytes=report_path.stat().st_size,sha256=sha(report_path))
                if spec['sourceType']=='gtf':
                    if source_input.suffix=='.gz':subprocess.run(['gzip','-t',str(source_input)],check=True)
                    source_ecc=source_ecc_dir/(rid+'.flat.ecc')
                    command=[java,'-Xms64m','-Xmx'+source_heap,'-Decc.cache='+str(stage/'.ecc-cache'),'-cp',classpath,
                             'edu.sysu.pmglab.easytools.annotation.AnnotationEccProgram','--type','gtf','--input',str(source_input),
                             '--output',str(source_ecc),'--assembly',spec['assembly'],'--source',spec['label'],'--release',spec['release'],
                             '--assembly-report',str(spec['assemblyReport']),'--threads',source_threads,'--strict']
                    source_info['buildMetrics']=measured(rid+'-source-build',command)
                result=subprocess.run([*base,mainclass+'GeneEccPreflight',str(source_ecc),spec['assembly']],stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
                (stage/(rid+'-preflight.log')).write_text(result.stdout+result.stderr)
                if result.returncode:raise ValueError(rid+' source preflight failed; see '+str(stage/(rid+'-preflight.log')))
                source_check=json.loads(result.stdout.strip().splitlines()[-1])
                if spec['sourceType']=='gtf':
                    source_check['flatEccSha256']=source_check['sha256'];source_check['flatEccBytes']=source_check['bytes']
                    source_check['path']=str(source_input);source_check['bytes']=source_info['bytes'];source_check['sha256']=source_info['sha256']
                preflight[rid]=dict(source=source_check,sourceInput=source_info,sourceEccPath=str(source_ecc))
            for spec in specs:
                rid=spec['id'];source=Path(preflight[rid]['sourceEccPath']);model=stage/(spec['modelName']+'.gene-rna.ecc')
                entry=dict(id=rid,label=spec['label'],assembly=spec['assembly'],source=preflight[rid]['source'],sourceInput=preflight[rid]['sourceInput']);report['resources'].append(entry);save()
                entry['conversionMetrics']=measured(rid+'-convert',[*base,mainclass+'GeneFeatureEcc','convert',str(source),str(model)])
                entry['verificationMetrics']=measured(rid+'-verify',[*base,mainclass+'GeneFeatureEcc','verify',str(source),str(model)])
                verification=json.loads((stage/(rid+'-verify.log')).read_text().strip().splitlines()[-1])
                if verification.get('exactFeatures')is not True or verification.get('sourceFeatures')!=entry['source']['recordCount']:raise ValueError('Source/model feature count mismatch')
                expected_ecc_sha=entry['source'].get('flatEccSha256',entry['source']['sha256'])
                if sha(source)!=expected_ecc_sha or sha(Path(entry['sourceInput']['path']))!=entry['sourceInput']['sha256']:raise ValueError('Source changed during migration')
                if 'assemblyReport' in entry['sourceInput'] and sha(Path(entry['sourceInput']['assemblyReport']['path']))!=entry['sourceInput']['assemblyReport']['sha256']:raise ValueError('Assembly report changed during migration')
                entry.update(verification=verification,path=str(output/model.name),bytes=model.stat().st_size,sha256=sha(model))
                meta=entry['source']['metadata'];release=(meta.get('annotation.release')or meta.get('resource.release')or['unspecified'])[0]
                catalog.append(dict(id=rid,label=spec['label'],category='gene',assembly=spec['assembly'],release=release,path=str(output/model.name),available=True,geneModelSchema='svevi-gene-rna/v2'))
                if spec['sourceType']=='gtf':
                    for artifact in source.parent.glob(source.name+'*'):
                        if artifact.is_file():artifact.unlink()
                    entry['source']['flatEccRemovedAfterConversion']=True
                save()
            source_ecc_dir.rmdir()
            (stage/'catalog.entries.json').write_text(json.dumps(catalog,indent=2)+'\n')
            report.update(status='PASSED',finishedAt=datetime.datetime.now(datetime.timezone.utc).isoformat());save()
            published=publish_without_replacing(stage,output)
            if published=='symlink-noreplace':print('Published backing directory (keep): '+str(stage),flush=True)
            print('PASSED: '+str(output));print('Catalog entries (not activated): '+str(output/'catalog.entries.json'))
        except BaseException as error:
            report.update(status='FAILED',error=str(error));save()
            print('Failed staging retained for diagnosis: '+str(stage),file=sys.stderr);raise

def interrupted(number,frame):raise KeyboardInterrupt('Interrupted by signal '+str(number))
signal.signal(signal.SIGTERM,interrupted)
signal.signal(signal.SIGINT,interrupted)
try:main()
except KeyboardInterrupt as error:
    print('INTERRUPTED: '+str(error),file=sys.stderr);sys.exit(130)
except Exception as error:
    print('ERROR: '+str(error),file=sys.stderr);sys.exit(1)
PY
