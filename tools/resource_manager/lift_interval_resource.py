#!/usr/bin/env python3
"""Build a separate, indexed GRCh37/38/CHM13 coordinate-projection candidate; never activate."""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import time

from collection_pipeline import save
from resource_inventory import hashes, now
from assembly_runtime import require_compute_host

HERE = Path(__file__).resolve().parent
INDEX = 'edu.sysu.pmglab.sdfa.command.EccCoordinateIndex'


def assembly(value):
    aliases = {'hg19':'GRCh37', 'hg38':'GRCh38', 'hs1':'T2T-CHM13v2.0',
               'CHM13':'T2T-CHM13v2.0', 'CHM13v2.0':'T2T-CHM13v2.0'}
    result = aliases.get(value, value)
    if result not in ('GRCh37', 'GRCh38', 'T2T-CHM13v2.0'):
        raise argparse.ArgumentTypeError('Expected GRCh37, GRCh38 or T2T-CHM13v2.0')
    return result


def read_sizes(path):
    sizes = {}
    for line in path.read_text(encoding='ascii').splitlines():
        name, length = line.split()
        if name in sizes or int(length) < 1: raise ValueError('Invalid/duplicate contig')
        sizes[name] = int(length)
    if not sizes: raise ValueError('Empty contig dictionary')
    return sizes


def canonical_chain(source, target, source_sizes, target_sizes):
    """The bundled chain reader requires tab-delimited alignment block lines."""
    opener = gzip.open if source.name.endswith('.gz') else open
    with opener(source, 'rt', encoding='ascii') as inp, target.open('x', encoding='ascii') as out:
        for line in inp:
            fields = line.split()
            if fields and fields[0] == 'chain':
                if len(fields) != 13 or fields[4] != '+':
                    raise ValueError('Expected UCSC chain with forward source strand')
                if source_sizes.get(fields[2]) != int(fields[3]) or target_sizes.get(fields[7]) != int(fields[8]):
                    raise ValueError('Chain direction/contig size disagrees with assembly dictionaries: '+fields[2]+' -> '+fields[7])
                out.write(' '.join(fields)+'\n')
            elif fields:
                if len(fields) not in (1, 3) or any(not f.isdigit() for f in fields):
                    raise ValueError('Invalid UCSC alignment block')
                out.write('\t'.join(fields)+'\n')
            else:
                out.write('\n')


def normalize_mappings(mapped, sizes_file, output, source_assembly, target_assembly):
    sizes = read_sizes(sizes_file)
    names = sorted(sizes, key=lambda c: (int(c[3:]) if c.startswith('chr') and c[3:].isdigit() else
        {'chrX':23,'chrY':24,'chrM':25}.get(c, 1000), c))
    ranks = {c: n for n, c in enumerate(names)}
    count = 0
    with mapped.open(encoding='utf-8') as inp, output.open('x', encoding='utf-8') as out:
        for line in inp:
            row = json.loads(line)
            contig = row['contig']
            if contig not in sizes and 'chr'+contig in sizes: contig = 'chr'+contig
            if contig == 'MT' and 'chrM' in sizes: contig = 'chrM'
            if contig not in sizes or not 1 <= row['start'] <= row['end'] <= sizes[contig]:
                raise ValueError('Mapped interval outside target dictionary: '+str(row['sourceRow']))
            raw = row['sourceAttributes']
            try: original = json.loads(raw)
            except json.JSONDecodeError: original = raw
            # Coordinate-bearing and strand-bearing source fields stay explicitly source-scoped.
            attributes = dict(sourceAttributes=original, liftover=dict(sourceAssembly=source_assembly,
                targetAssembly=target_assembly, sourceRow=row['sourceRow'], sourceContig=row['sourceContig'],
                sourceStart=row['sourceStart'], sourceEnd=row['sourceEnd'], orientation=row['orientation'],
                variantSemanticsValidated=False))
            if isinstance(original, dict):
                for key, value in original.items():
                    if key.upper() in ('AF','AC','AN','SVTYPE') or key.lower().startswith(('af_', 'ac_', 'an_', 'freq_')):
                        attributes[key] = value
            values = [str(ranks[contig]), contig, str(row['start']), str(row['end']), row['id'],
                json.dumps(attributes, ensure_ascii=True, separators=(',', ':'), allow_nan=False)]
            if any('\t' in v or '\n' in v or '\r' in v for v in values): raise ValueError('Invalid tabular identity')
            out.write('\t'.join(values)+'\n'); count += 1
    return count


def source_path(name):
    choices = [HERE/name, HERE.parent/'annotation'/name, HERE.parent/'annotation/runtime-src'/name]
    return next((p for p in choices if p.is_file()), choices[0])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--source-assembly', type=assembly, required=True)
    p.add_argument('--target-assembly', type=assembly, required=True)
    p.add_argument('--forward-chain', type=Path, required=True)
    p.add_argument('--reverse-chain', type=Path, required=True)
    p.add_argument('--target-sizes', type=Path, required=True)
    p.add_argument('--source-sizes', type=Path, required=True)
    p.add_argument('--id', required=True)
    p.add_argument('--release', required=True, help='Source release; derived label is added automatically')
    p.add_argument('--output', type=Path, required=True, help='New candidate generation directory')
    p.add_argument('--root', type=Path, default=Path('/srv/svlink/resources'))
    p.add_argument('--jar', type=Path)
    p.add_argument('--java', default=os.environ.get('JAVA_BIN','java17'))
    p.add_argument('--javac', default=os.environ.get('JAVAC_BIN','javac17'))
    p.add_argument('--heap', default=os.environ.get('COLLECTION_HEAP','80g'))
    p.add_argument('--sort-memory', default=os.environ.get('COLLECTION_SORT_MEMORY','4G'))
    p.add_argument('--threads', type=int, default=int(os.environ.get('COLLECTION_THREADS','4')))
    p.add_argument('--eccsort-batch-records', type=int, default=int(os.environ.get('COLLECTION_ECCSORT_CHUNK_RECORDS','250000')))
    p.add_argument('--run', action='store_true')
    args = p.parse_args()
    if args.source_assembly == args.target_assembly: p.error('Assemblies must differ')
    if args.id.lower() == 'dbnsfp': p.error('dbNSFP is excluded')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', args.id) or not re.fullmatch(r'[A-Za-z0-9_.-]+', args.release): p.error('Unsafe resource/release identity')
    if not re.fullmatch(r'[1-9][0-9]*[mMgG]',args.heap) or args.threads < 1 or args.eccsort_batch_records < 1: p.error('Invalid heap/threads/ECCSort batch')
    args.source = args.source.resolve(strict=True)
    args.output = args.output.resolve()
    jar = (args.jar or args.root/'runtime/ecc-alpha-5.1.jar').resolve()
    print('[PLAN] {} {} -> {}: {}'.format(args.id,args.source_assembly,args.target_assembly,args.output),flush=True)
    if not args.run: return
    require_compute_host()
    inputs = [args.source, args.forward_chain.resolve(strict=True), args.reverse_chain.resolve(strict=True), args.target_sizes.resolve(strict=True), jar, args.source_sizes.resolve(strict=True)]
    before = {str(f):hashes(f,{},'all') for f in inputs}
    if not all(h.get('status')=='COMPUTED' for h in before.values()): raise ValueError('Unstable source/dependency')
    args.output.mkdir(parents=True, exist_ok=False)
    status = dict(schema='svlink-liftover-build/v1',resourceId=args.id,assembly=args.target_assembly,
        release=args.release+'-lifted-to-'+args.target_assembly,sourceRelease=args.release,sourceAssembly=args.source_assembly,
        generatedAt=now(),status='RUNNING',activationAllowed=False,inputs=before,files={},
        policy='strict unique reciprocal complete single alignment block; coordinate projection only',
        attributePolicy='Exact original attributes remain under sourceAttributes; only AF/AC/AN/SVTYPE/frequency summaries are promoted. Alleles, strand, coordinates and transcript models are not reannotated.')
    target = args.output/'resource.ecc'
    started = time.monotonic()
    try:
        classes = args.output/'classes'; classes.mkdir()
        sources = [source_path(n) for n in ['LiftIntervalEcc.java','AuditResourceEcc.java','SortedIntervalEccBuilder.java','EccCoordinateIndex.java','EccSortIntervals.java']]
        status['scriptSha256'] = {str(s):hashes(s,{},'all')['sha256'] for s in sources+[Path(__file__).resolve()]}
        subprocess.run([args.javac,'--release','8','-cp',str(jar),'-d',str(classes),*map(str,sources)],check=True)
        cp = str(classes)+os.pathsep+str(jar)
        def run(name, *arguments, stdin=None):
            command = [args.java,'-Xmx'+args.heap,'-XX:ActiveProcessorCount='+str(args.threads),'-cp',cp,name,*map(str,arguments)]
            recorded = [sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(args.output/'operations'),
                '--resource-id',args.id,'--assembly',args.target_assembly,'--release',status['release'],
                '--kind','verify' if name==INDEX and arguments[0] in ('verify','audit') else 'convert',
                '--java',args.java,'--heap',args.heap,'--threads',str(args.threads),'--script',str(Path(__file__).resolve()),'--',*command]
            subprocess.run(recorded,check=True,stdin=stdin)
        save(args.output/'manifest.json',status)
        forward, reverse = args.output/'forward.chain', args.output/'reverse.chain'
        source_sizes, target_sizes = read_sizes(inputs[5]), read_sizes(inputs[3])
        canonical_chain(inputs[1],forward,source_sizes,target_sizes)
        canonical_chain(inputs[2],reverse,target_sizes,source_sizes)
        mapped, rejected, stats = [args.output/n for n in ('mapped.jsonl','rejected.jsonl','metrics.json')]
        run('LiftIntervalEcc',args.source,forward,reverse,args.source_assembly,args.target_assembly,mapped,rejected,stats)
        normalized, ordered = args.output/'normalized.tsv', args.output/'sorted.tsv'
        count = normalize_mappings(mapped,inputs[3],normalized,args.source_assembly,args.target_assembly)
        metrics = json.loads(stats.read_text())
        if count != metrics['records']: raise ValueError('Normalized count mismatch')
        command = ['sort','-S',args.sort_memory,'-T',str(args.output),'-t','\t','-k1,1n','-k2,2','-k3,3n','-k4,4n','-k5,5']
        if sys.platform.startswith('linux'): command.append('--parallel='+str(args.threads))
        with normalized.open('rb') as inp, ordered.open('xb') as out:
            subprocess.run(command,stdin=inp,stdout=out,check=True,env=dict(os.environ,LC_ALL='C'))
        unindexed = args.output/'candidate.unindexed.ecc'
        with ordered.open('rb') as inp:
            run('SortedIntervalEccBuilder',unindexed,args.id,status['release'],args.target_assembly,stdin=inp)
        eccsorted = args.output/'candidate.eccsorted.ecc'
        run('EccSortIntervals',unindexed,eccsorted,args.threads,args.eccsort_batch_records)
        run(INDEX,'build',eccsorted,target,1000000)
        run(INDEX,'verify',eccsorted,target)
        audit = args.output/'audit.json'; run('AuditResourceEcc',target,audit)
        if json.loads(audit.read_text())['status'] != 'PASSED': raise ValueError('Coordinate/range audit failed')
        for f in inputs:
            if hashes(f,{},'all').get('sha256') != before[str(f)]['sha256']: raise ValueError('Input changed during build: '+str(f))
        status.update(status='CANDIDATE_VALIDATED',stats=metrics,records=count,
            eccSort=dict(implementation='ECCSorter',maxBatchRecords=args.eccsort_batch_records,
                order='contig_rank,contig,start,end,source_record_id'),
            coordinateIndex=dict(stepBp=1000000,options=['Contig_Start_Index','Contig_End_Index','RESOURCE_RECORD_RANGES']),
            source=dict(path=str(args.source),sha256=before[str(args.source)]['sha256']))
        for f in [target,rejected,stats,audit,forward,reverse]:
            h=hashes(f,{},'all'); status['files'][f.name]=dict(path=str(f),bytes=f.stat().st_size,md5=h.get('md5'),sha256=h.get('sha256'))
        save(args.output/'catalog.candidate.json',[dict(id=args.id+'_lifted_'+args.target_assembly.lower(),
            label=args.id+' (coordinate projection)',assembly=args.target_assembly,release=status['release'],path=str(target),
            available=False,defaultSelected=False,unavailableReason='Coordinate projection passed; source identity, variant semantics and annotation smoke review required.')])
        # Exact original attributes remain in ECC; remove only successful temporary products.
        for f in [mapped,normalized,ordered,unindexed,eccsorted]: f.unlink()
        print('[CANDIDATE_VALIDATED] '+str(target),flush=True)
    except BaseException as error:
        status.update(status='FAILED',error=str(error)); raise
    finally:
        status['finishedAt']=now(); status['elapsedSeconds']=time.monotonic()-started
        usage=resource.getrusage(resource.RUSAGE_CHILDREN)
        status['peakChildRssBytes']=usage.ru_maxrss*(1 if sys.platform=='darwin' else 1024)
        status['memoryMetricScope']='Maximum individual child RSS; not simultaneous process-tree memory. Java heap is per JVM; sort memory is separate.'
        save(args.output/'manifest.json',status)


if __name__ == '__main__':
    main()
