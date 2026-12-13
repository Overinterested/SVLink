#!/usr/bin/env python3
"""Measure real ECC scan/contig plans and require exact decompressed output equality."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time


def payload_digest(path):
    digest=hashlib.sha256()
    with gzip.open(path,'rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--catalog',type=Path,required=True)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--classpath',required=True)
    p.add_argument('--baseline-classpath',help='Pre-change actual engine; uses legacy default scan')
    p.add_argument('--resources',default='1000g_sv,hgsvc3_insdel,hgsvc3_inv,encode')
    p.add_argument('--heap',default='512m')
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    plans=[('before',None)] if a.baseline_classpath else []
    plans += [('scan','scan'),('auto','auto')]
    results=[];reference=None
    for label,plan in plans:
        output=a.output/label
        command=['java','-Xmx'+a.heap,'-cp',a.baseline_classpath if label=='before' else a.classpath,
                 'edu.sysu.pmglab.sdfa.command.AnnotateEccProgram','--input',str(a.input.resolve()),
                 '--output',str(output.resolve()),'--resource-root',str(a.root.resolve()),'--catalog',str(a.catalog.resolve()),
                 '--resources',a.resources,'--threads','1']
        if plan:command+=['--query-plan',plan]
        started=time.monotonic()
        with (a.output/(label+'.log')).open('w') as stdout,(a.output/(label+'.time.log')).open('w') as stderr:
            completed=subprocess.run(['/usr/bin/time','-l',*command],stdout=stdout,stderr=stderr)
        seconds=time.monotonic()-started
        text=(a.output/(label+'.time.log')).read_text()
        rss=re.search(r'(\d+)\s+maximum resident set size',text)
        if completed.returncode:raise RuntimeError('Engine failed: '+label)
        runs=json.loads((output/'resource-runs.json').read_text())
        selected=[r for r in runs if r['id'] in a.resources.split(',')]
        if len(selected)!=len(a.resources.split(',')) or any(r['status'] not in ('SUCCEEDED','SUCCEEDED_ZERO_HITS') for r in selected):
            raise ValueError('Incomplete successful resource set: '+label)
        digests={str(path.relative_to(output)):payload_digest(path) for path in sorted((output/'raw').glob('*/*.gz'))}
        if reference is None:reference=digests
        if digests!=reference:raise ValueError('Reference records or relationships changed: '+label)
        result=dict(plan=label,seconds=round(seconds,3),peakRssBytes=int(rss[1]) if rss else None,
                    heap=a.heap,threads=1,input=str(a.input),payloadSha256=digests,exactMatch=True,
                    resources=[{k:r.get(k) for k in ('id','status','queryPlan','recordsScanned','sourceRecordCount',
                        'recordsScannedScope','retainedHitCount','durationMillis')} for r in selected])
        results.append(result)
        (a.output/'validation.json').write_text(json.dumps(dict(status='PASSED',cacheState='uncontrolled; sequential runs',
            scope='actual legacy ECC CLI, four full reference ECCs, exact decompressed record/hit equality',results=results),indent=2)+'\n')
        print(json.dumps({k:result[k] for k in ('plan','seconds','peakRssBytes','exactMatch')}),flush=True)


if __name__=='__main__':main()
