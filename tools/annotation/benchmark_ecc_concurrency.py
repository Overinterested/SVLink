#!/usr/bin/env python3
"""Bounded local simultaneous ECC jobs; measures summed RSS, never extrapolates to 200 jobs."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

from benchmark_ecc_contig_plan import payload_digest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True);p.add_argument('--catalog',type=Path,required=True)
    p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--classpath',required=True);p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--concurrency',type=int,default=2);p.add_argument('--heap',default='512m')
    p.add_argument('--resources',default='1000g_sv,hgsvc3_insdel,hgsvc3_inv,encode')
    a=p.parse_args()
    if not 1<=a.concurrency<=2:p.error('Local safety budget supports one or two jobs')
    a.output.mkdir(parents=True,exist_ok=False)
    processes=[];started=time.monotonic()
    try:
        for i in range(a.concurrency):
            label='job-'+str(i);output=a.output/label
            command=['java','-Xmx'+a.heap,'-cp',a.classpath,'edu.sysu.pmglab.sdfa.command.AnnotateEccProgram',
                '--input',str(a.input.resolve()),'--output',str(output.resolve()),'--resource-root',str(a.root.resolve()),
                '--catalog',str(a.catalog.resolve()),'--resources',a.resources,'--threads','1','--query-plan','auto']
            stdout=(a.output/(label+'.log')).open('w');stderr=(a.output/(label+'.time.log')).open('w')
            proc=subprocess.Popen(['/usr/bin/time','-l',*command],stdout=stdout,stderr=stderr)
            processes.append((proc,stdout,stderr,label,output))
        peak_sum=0;samples=0
        while any(proc.poll() is None for proc,*_ in processes):
            ps=subprocess.check_output(['ps','-axo','pid=,ppid=,rss='],text=True)
            rows=[tuple(map(int,line.split())) for line in ps.splitlines() if len(line.split())==3]
            parent_ids={proc.pid for proc,*_ in processes};children={pid for pid,parent,_ in rows if parent in parent_ids}
            rss=sum(memory*1024 for pid,_,memory in rows if pid in children)
            peak_sum=max(peak_sum,rss);samples+=1;time.sleep(.1)
        wall=time.monotonic()-started
        reference={str(path.relative_to(a.reference)):payload_digest(path) for path in sorted((a.reference/'raw').glob('*/*.gz'))}
        jobs=[]
        for proc,stdout,stderr,label,output in processes:
            stdout.close();stderr.close()
            if proc.returncode:raise RuntimeError(label+' failed')
            digests={str(path.relative_to(output)):payload_digest(path) for path in sorted((output/'raw').glob('*/*.gz'))}
            if reference!=digests:raise ValueError('Concurrent output differs: '+label)
            text=(a.output/(label+'.time.log')).read_text();rss=re.search(r'(\d+)\s+maximum resident set size',text)
            runs=json.loads((output/'resource-runs.json').read_text())
            selected=[r for r in runs if r['id'] in a.resources.split(',')]
            if len(selected)!=len(a.resources.split(',')) or any(r['status'] not in ('SUCCEEDED','SUCCEEDED_ZERO_HITS') for r in selected):raise ValueError('Incomplete resources: '+label)
            jobs.append(dict(job=label,exitCode=proc.returncode,peakRssBytes=int(rss[1]) if rss else None,exactMatch=True))
        report=dict(status='PASSED',concurrency=a.concurrency,heapPerJob=a.heap,resourceThreadsPerJob=1,
            classpath=a.classpath,
            seconds=round(wall,3),sampledSumProcessRssPeakBytes=peak_sum,samplingIntervalSeconds=.1,samples=samples,
            accounting='sum of simultaneous JVM RSS samples; includes shared pages in each process, excludes filesystem cache',
            input=str(a.input),resources=a.resources.split(','),jobs=jobs,
            limitation='Controlled direct CLI jobs; does not model 200 simultaneously running annotations or durable queue throughput')
        (a.output/'validation.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    finally:
        for proc,stdout,stderr,*_ in processes:
            if proc.poll() is None:proc.terminate();proc.wait()
            stdout.close();stderr.close()


if __name__=='__main__':main()
