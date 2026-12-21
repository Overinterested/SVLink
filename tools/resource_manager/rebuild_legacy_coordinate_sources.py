#!/usr/bin/env python3
"""Verify four pinned raw sources, rebuild indexed GRCh38 ECC, then project to GRCh37."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from assembly_runtime import require_compute_host
from collection_normalize import text
from collection_pipeline import entries, resource_dir, save
from resource_inventory import hashes, now

HERE = Path(__file__).resolve().parent
DEPENDENCIES = {
    'hg38.chrom.sizes': 'e1d9152418038457a959e949d99c9caf7ae3e4f87cfbb4ffe7d8b9a54ba1202b',
    'hg19.chrom.sizes': 'b404927655a4aada254ea94ad4da0c8901ed0737e67a0dcabedf673354b1f505',
    'hg38ToHg19.over.chain.gz': '14a712e8e147d9fc8e9d87d51977b46f6f8ddb93efbe5d0843d86b6205f587b1',
    'hg19ToHg38.over.chain.gz': '5c0598e500ceb5a78c73086929e8ef993aec309bcafb595139b53d440b125a1d',
}


def inspect_source(path, spec):
    """Bounded header/first-record evidence. Full checksums run only on compute nodes."""
    evidence = dict(path=str(path), bytes=path.stat().st_size, expectedAssembly='GRCh38',
        externalEvidence=spec['assemblyEvidence'], sourceUrl=spec['url'])
    if spec['adapter']=='ccre':
        with text(path) as stream:
            line = next((s for s in stream if s.strip() and not s.startswith(('#','track','browser'))), '')
        fields = line.rstrip().split('\t')
        if len(fields)!=10 or not fields[3].startswith('EH38'):
            raise ValueError('Expected pinned GRCh38 ENCODE BED9+1, not a guessed assembly')
        evidence.update(firstRecord=line.rstrip(), coordinateSystem='0-based-half-open')
        return evidence
    references=[]; chr1=None; columns=None
    with text(path) as stream:
        for n,line in enumerate(stream,1):
            if n>100000:raise ValueError('Excessive VCF header')
            if line.startswith('##reference='):references.append(line.strip())
            match=re.match(r'##contig=<ID=chr1,length=(\d+)[,>]',line)
            if match:chr1=int(match.group(1))
            if line.startswith('#CHROM'):columns=line.rstrip().split('\t')
            if not line.startswith('#'):
                first=line.rstrip().split('\t')
                if not columns or columns[:8]!=['#CHROM','POS','ID','REF','ALT','QUAL','FILTER','INFO'] or len(first)<8:
                    raise ValueError('Missing valid VCF fixed-eight-column header/record')
                evidence['firstRecord']='\t'.join(first[:8])
                evidence['sourceSampleCount']=max(0,len(columns)-9)
                break
        else:raise ValueError('Empty VCF')
    ref=' '.join(references)
    if chr1!=248956422 or not re.search(r'hg38|GRCh38|human-b38',ref,re.I) or re.search(r'hg19|GRCh37|human-b37',ref,re.I):
        raise ValueError('VCF reference/chr1 length does not confirm GRCh38: '+ref)
    evidence.update(referenceHeaders=references,chr1Length=chr1,coordinateSystem='1-based VCF with padding anchor')
    return evidence


def verify_source(path, spec):
    digest=hashes(path,{},'all')
    if digest.get('status')!='COMPUTED' or path.stat().st_size!=spec['bytes'] or any(digest.get(k)!=spec[k] for k in ('md5','sha256')):
        raise ValueError('Raw source differs from pinned historical checksums: '+str(path))
    return digest


def build_plan(specs):
    result=[]
    for spec in specs:
        row=dict(id=spec['id'],variant=spec['variant'],assemblies=['GRCh38'],
            release=spec['release']+'-coordinate-v2',sourceRelease=spec['release'],profile='regulatory',
            adapter=spec['adapter'],format='gzip',url=spec['url'],filename=Path(spec['raw']).name,
            coordinates='0-based-half-open' if spec['adapter']=='ccre' else '1-based-inclusive',
            license='review_required',assemblyEvidence=spec['assemblyEvidence'],activationAllowed=False)
        if spec['adapter']=='vcf_sv':row['vcfSpanPolicy']='vcf-record-anchor-inclusive/v1'
        result.append(row)
    return dict(schema='sdfa-collection-plan/v1',entries=result)


def check_java(java, javac):
    versions={}
    for name, executable in [('java',java),('javac',javac)]:
        run=subprocess.run([executable,'-version'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=True,timeout=20)
        version=run.stdout.decode('utf-8','replace')
        match=re.search(r'(?:version\s+"|javac\s+)(\d+)',version)
        if not match or int(match.group(1))<17:raise ValueError(name+' must be Java 17+: '+version)
        versions[name]=dict(executable=executable,major=int(match.group(1)),version=version.strip())
    if versions['javac']['major']>versions['java']['major']:
        raise ValueError('javac is newer than java; select matching JDK wrappers')
    return versions


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path('/srv/svlink/resources'))
    p.add_argument('--dependencies',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True,help='New evidence/projection batch directory; never overwritten')
    p.add_argument('--java',default=os.environ.get('JAVA_BIN','java17'))
    p.add_argument('--javac',default=os.environ.get('JAVAC_BIN','javac17'))
    p.add_argument('--heap',default='80g')
    p.add_argument('--threads',type=int,default=4)
    p.add_argument('--sort-memory',default='4G')
    p.add_argument('--only',help='Exact resource id@variant keys, comma separated')
    p.add_argument('--run',action='store_true')
    p.add_argument('--refresh-inventory',action='store_true')
    a=p.parse_args()
    if not re.fullmatch(r'[1-9][0-9]*[mMgG]',a.heap) or a.threads<1:p.error('Invalid heap/threads')
    a.root=a.root.resolve();a.output=a.output.resolve();a.dependencies=a.dependencies.resolve()
    config=json.loads((HERE/'legacy-source-coordinates.json').read_text())
    specs=config['resources']
    if a.only:
        wanted=set(a.only.split(','));known={r['id']+'@'+r['variant'] for r in specs}
        if not wanted<=known:p.error('Unknown --only keys: '+','.join(sorted(wanted-known)))
        specs=[r for r in specs if r['id']+'@'+r['variant'] in wanted]
    if a.run:print('[COMPUTE_NODE] '+require_compute_host(),flush=True)
    raw_root=a.root/'releases/2026-10-05/GRCh38/raw'
    evidence=[]
    for spec in specs:
        source=raw_root/spec['raw']
        item=inspect_source(source,spec);evidence.append(item)
        print('[PLAN] {}@{}: GRCh38 source rebuild -> GRCh37 projection; raw={}'.format(spec['id'],spec['variant'],source),flush=True)
    if not a.run:
        print('[PLAN_ONLY] Headers checked; full checksums, ECCSort, indexes and LiftOver have not run.',flush=True)
        return
    versions=check_java(a.java,a.javac)
    for name,digest in DEPENDENCIES.items():
        if hashes(a.dependencies/name,{},'all').get('sha256')!=digest:raise ValueError('Pinned dependency checksum mismatch: '+name)
    report=HERE/'recovery-assets/GRCh38/assembly-report.txt'
    assets=json.loads((HERE/'recovery-assets/assets.json').read_text())
    if hashes(report,{},'all').get('sha256')!=assets['files']['GRCh38/assembly-report.txt']['sha256']:
        raise ValueError('Reference assembly report checksum mismatch')
    a.output.mkdir(parents=True,exist_ok=False)
    plan_path=a.output/'source-build-plan.json';save(plan_path,build_plan(specs))
    save(a.output/'source-header-evidence.json',evidence)
    save(a.output/'tool-versions.json',versions)
    env=dict(os.environ,RESOURCE_ROOT=str(a.root),JAVA_BIN=a.java,JAVAC_BIN=a.javac,COLLECTION_HEAP=a.heap,
        COLLECTION_THREADS=str(a.threads),COLLECTION_SORT_MEMORY=a.sort_memory,COLLECTION_INDEX_STEP_BP='1000000')
    results=[]
    for spec,row in zip(specs,entries(plan_path)):
        result=dict(key=row['key'],status='RUNNING',source=str(raw_root/spec['raw']),activationAllowed=False)
        try:
            fingerprint=verify_source(raw_root/spec['raw'],spec)
            save(a.output/(spec['id']+'--'+spec['variant']+'.source.json'),dict(
                hashes=fingerprint,expected=spec,historicalManifest=str(a.root/config['historicalManifest']),
                note='Current bytes match the historical download manifest; no download timestamp or cost invented.'))
            base=[sys.executable,str(HERE/'collection_pipeline.py')]
            common=['--root',str(a.root),'--manifest',str(plan_path),'--only',row['key'],'--profiles','all','--run']
            subprocess.run(base+['adopt',*common,'--existing',result['source'],
                '--dictionary',str(a.dependencies/'hg38.chrom.sizes'),'--assembly-report',str(report)],env=env,check=True)
            subprocess.run(base+['convert',*common],env=env,check=True)
            directory=resource_dir(a.root,row)
            build_path=Path(json.loads((directory/'latest-build.json').read_text())['manifest'])
            build=json.loads(build_path.read_text());ecc=Path(build['files']['resource.ecc']['path'])
            metrics=build['stats']
            if build['source']['sha256']!=spec['sha256'] or metrics.get('coordinatePolicy')!=(row.get('vcfSpanPolicy') or 'BED0-half-open-to-inclusive/v1'):
                raise ValueError('Reused build policy/source mismatch')
            # Full record/range audit of the final indexed source, before opening the chain.
            cp=str(build_path.parent/'classes')+os.pathsep+env.get('ECC_JAR',str(a.root/'runtime/ecc-alpha-5.1.jar'))
            audit=a.output/(spec['id']+'--'+spec['variant']+'.source-audit.json')
            subprocess.run([sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(a.output/'operations'),
                '--resource-id',row['id'],'--assembly','GRCh38','--release',row['release'],'--kind','verify',
                '--java',a.java,'--heap',a.heap,'--threads',str(a.threads),'--',
                a.java,'-Xmx'+a.heap,'-cp',cp,'AuditResourceEcc',str(ecc),str(audit)],env=env,check=True)
            if json.loads(audit.read_text())['status']!='PASSED':raise ValueError('Source audit did not pass')
            projection=a.output/(spec['id']+'--'+spec['variant']+'-GRCh37')
            result.update(rebuiltSource=str(ecc),sourceBuildManifest=str(build_path),sourceRecords=build['records'],
                legacyCoordinateChanges=metrics['legacyCoordinateChanges'],referenceSpanRules=metrics['referenceSpanRules'])
            subprocess.run([sys.executable,str(HERE/'lift_interval_resource.py'),'--root',str(a.root),
                '--source',str(ecc),'--id',spec['id']+'_'+spec['variant'],'--release',row['release'],
                '--source-assembly','GRCh38','--target-assembly','GRCh37',
                '--source-sizes',str(a.dependencies/'hg38.chrom.sizes'),'--target-sizes',str(a.dependencies/'hg19.chrom.sizes'),
                '--forward-chain',str(a.dependencies/'hg38ToHg19.over.chain.gz'),
                '--reverse-chain',str(a.dependencies/'hg19ToHg38.over.chain.gz'),
                '--java',a.java,'--javac',a.javac,'--heap',a.heap,'--threads',str(a.threads),
                '--sort-memory',a.sort_memory,'--output',str(projection),'--run'],env=env,check=True)
            lifted=json.loads((projection/'manifest.json').read_text())
            if lifted['status']!='CANDIDATE_VALIDATED':raise ValueError('Projection not validated')
            result.update(status='CANDIDATE_VALIDATED',projection=str(projection/'resource.ecc'),
                projectedRecords=lifted['records'],rejectedRecords=lifted['stats']['rejectedRecords'])
            print('[RESOURCE_READY] '+row['key'],flush=True)
        except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as error:
            result.update(status='FAILED',error=str(error));print('[FAILED] '+row['key']+': '+str(error),flush=True)
        results.append(result)
        save(a.output/'status.json',dict(generatedAt=now(),activeCatalogChanged=False,resources=results))
        with (a.output/'status.tsv').open('w',newline='') as stream:
            cols=['key','status','sourceRecords','legacyCoordinateChanges','projectedRecords','rejectedRecords','rebuiltSource','projection','error']
            writer=csv.DictWriter(stream,cols,delimiter='\t',extrasaction='ignore');writer.writeheader();writer.writerows(results)
    if a.refresh_inventory:
        subprocess.run([sys.executable,str(HERE/'resource_inventory.py'),'--root',str(a.root),
            '--output',str(a.root/'management/report'),'--catalog',str(HERE/'resource-plan.tsv')],env=env,check=True)
    print('[STATUS] '+str(a.output/'status.tsv'),flush=True)
    if any(r['status']=='FAILED' for r in results):raise SystemExit(1)


if __name__=='__main__':
    main()
