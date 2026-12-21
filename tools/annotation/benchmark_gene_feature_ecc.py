#!/usr/bin/env python3
"""Compare flat and hierarchical real gene ECCs on the same normalized input; retain compact evidence."""
import argparse,gzip,hashlib,json,os,platform,re,subprocess,tempfile,threading,time
from pathlib import Path

MAIN='edu.sysu.pmglab.sdfa.command.'
def size(root):
    return sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink())
def measured(command,out,label,watch):
    before=size(watch);state={'peak':before,'peakTreeRss':0};stop=threading.Event();process=None
    def monitor():
        while not stop.is_set():
            try:
                state['peak']=max(state['peak'],size(watch))
                if process is not None:
                    snapshot=subprocess.run(['ps','-axo','pid=,ppid=,rss='],capture_output=True,text=True,check=True)
                    procs=[tuple(map(int,line.split()))for line in snapshot.stdout.splitlines()if len(line.split())==3]
                    descendants={process.pid}
                    for _ in range(8):
                        grown=descendants|{pid for pid,ppid,rss in procs if ppid in descendants}
                        if grown==descendants:break
                        descendants=grown
                    state['peakTreeRss']=max(state['peakTreeRss'],sum(rss*1024 for pid,ppid,rss in procs if pid in descendants))
            except FileNotFoundError:pass
            stop.wait(.25)
    thread=threading.Thread(target=monitor,daemon=True);thread.start();start=time.monotonic()
    timecmd=['/usr/bin/time','-l'] if platform.system()=='Darwin' else ['/usr/bin/time','-v']
    with (out/(label+'.log')).open('w')as stdout,(out/(label+'.time.log')).open('w')as stderr:
        process=subprocess.Popen([*timecmd,*command],stdout=stdout,stderr=stderr);returncode=process.wait()
    elapsed=time.monotonic()-start;stop.set();thread.join();state['peak']=max(state['peak'],size(watch))
    text=(out/(label+'.time.log')).read_text()
    rss=re.search(r'(\d+)\s+maximum resident set size',text) if platform.system()=='Darwin' else re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)',text)
    result=dict(seconds=elapsed,peakRssBytes=int(rss[1])*(1 if platform.system()=='Darwin'else 1024)if rss else None,
                treeBytesBefore=before,treeBytesAfter=size(watch),peakTreeBytesSampled=state['peak'],peakNewTreeBytesSampled=state['peak']-before,storageSamplingSeconds=.25,peakProcessTreeRssBytesSampled=state['peakTreeRss'],exitCode=returncode)
    (out/(label+'.metrics.json')).write_text(json.dumps(result,indent=2)+'\n')
    if returncode:raise RuntimeError(f'{label} failed; see {out/(label+".time.log")}')
    print(json.dumps(dict(phase=label,**result)),flush=True);return result

def canonical_digest(path,kind):
    # External byte sorting retains duplicate multiplicity and bounds RAM.
    with tempfile.TemporaryDirectory(prefix='svlink-gene-compare-')as tmp:
        unsorted=Path(tmp)/'rows';ordered=Path(tmp)/'ordered'
        opener=gzip.open if path.suffix=='.gz'else open
        count=0
        with opener(path,'rt')as stream,unsorted.open('w')as dest:
            if kind=='hits':next(stream)
            for line in stream:
                if kind=='records':line=json.dumps(json.loads(line),sort_keys=True,separators=(',',':'),ensure_ascii=False)+'\n'
                dest.write(line);count+=1
        subprocess.run(['sort','-S','64M','-T',tmp,'-o',str(ordered),str(unsorted)],check=True,env=dict(os.environ,LC_ALL='C'))
        digest=hashlib.sha256()
        with ordered.open('rb')as f:
            for block in iter(lambda:f.read(1024*1024),b''):digest.update(block)
        return dict(rows=count,sha256=digest.hexdigest())

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,default=Path(__file__).resolve().parents[2]);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--input',type=Path,required=True);p.add_argument('--runtime',type=Path,required=True);p.add_argument('--repeats',type=int,default=1);p.add_argument('--keep-task-output',action='store_true');p.add_argument('--java',default='java');p.add_argument('--heap',default='768m')
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);root=a.project.resolve();out=a.output.resolve();cp=os.pathsep.join(map(str,[a.runtime.resolve()/'annotate-ecc-svlink.jar',root/'backend/libs/SDFA5.0.jar',root/'backend/libs/ecc-alpha-5.1.jar']))
    if a.repeats<1:raise ValueError('repeats must be positive')
    base=[a.java,'-Xmx'+a.heap,'-Decc.cache='+str(out/'ecc-cache'),'-cp',cp];catalog=json.loads((root/'data/local-web-test/catalog.json').read_text());resources=[r for r in catalog if r['id']in ('gene','refseq')]
    report=dict(scope='CN405 gene resources only; unchanged source feature hits and separate gene flanks',cacheState='uncontrolled OS cache; independent JVMs; alternate order per repeat',heap=a.heap,input=str(a.input.resolve()),resources=[])
    report['status']='RUNNING';(out/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    for r in resources:
        rid=r['id'];source=(root/'data/local-web-test/resources'/r['path']).resolve();model=out/(rid+'.gene-rna.ecc')
        entry=dict(id=rid,source=str(source),sourceBytes=source.stat().st_size)
        phase=rid+'-convert'
        if not model.exists():
            entry['conversion']=measured([*base,MAIN+'GeneFeatureEcc','convert',str(source),str(model)],out,phase,out)
        else:entry['conversion']=json.loads((out/(phase+'.metrics.json')).read_text())
        entry['constructionMethod']='convert'
        entry['modelBytes']=model.stat().st_size
        entry['verification']=measured([*base,MAIN+'GeneFeatureEcc','verify',str(source),str(model)],out,rid+'-verify',out)
        entry['roundtrip']=json.loads((out/(rid+'-verify.log')).read_text().strip().splitlines()[-1]);entry['runs']=[]
        golden=None
        for repeat in range(a.repeats):
            for label,path in ([('flat',source),('gene',model)]if repeat%2==0 else [('gene',model),('flat',source)]):
                name=f'{rid}-{label}-{repeat}';config=out/(name+'.catalog.json');config.write_text(json.dumps([{**r,'path':str(path)}]))
                import shutil
                with tempfile.TemporaryDirectory(prefix='.'+name+'-',dir=out)as tmp:
                    task=Path(tmp)/'task';task.mkdir()
                    metrics=measured([a.java,'-Xmx'+a.heap,'-Decc.cache='+str(Path(tmp)/'ecc-cache'),'-cp',cp,MAIN+'AnnotateEccProgram','--input',str(a.input.resolve()),'--output',str(task),'--resource-root',str(out),'--catalog',str(config),'--resources',rid,'--threads','1'],out,name,Path(tmp))
                    run=json.loads((task/'resource-runs.json').read_text())[0]
                    if run['status']not in ('SUCCEEDED','SUCCEEDED_ZERO_HITS'):raise RuntimeError(run)
                    record=task/'raw'/rid
                    equality={name:canonical_digest(record/file,kind)for name,file,kind in [('hits','hits.tsv.gz','hits'),('records','records.jsonl.gz','records'),('locus',f'locus-inputs/{"RefSeq"if rid=="refseq"else"GENCODE"}.from-ecc.gtf','locus')]}
                    if golden is None:golden=equality
                    if equality!=golden:raise AssertionError((rid,label,'Changed relationships/attributes/locus',equality,golden))
                    item=dict(format=label,repeat=repeat,metrics=metrics,run=run,canonicalOutputs=equality,exactMatch=True)
                    entry['runs'].append(item)
                    partial={**report,'resources':[*report['resources'],entry]};(out/'comparison.json').write_text(json.dumps(partial,indent=2)+'\n')
                    if a.keep_task_output:shutil.copytree(task,out/(name+'-task'))
        report['resources'].append(entry);(out/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    report['status']='PASSED';(out/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':main()
