#!/usr/bin/env python3
"""Plan CHM13 resources, fetch pinned dependencies, and build phased projection candidates."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

from assembly_runtime import require_compute_host
from collection_pipeline import fetch, probe, save
from plan_active_resources import component
from resource_guidance import usable_release
from resource_inventory import ALIASES, hashes, now

HERE = Path(__file__).resolve().parent
TARGET = 'T2T-CHM13v2.0'
PHASES = ('00-existing', '01-native', '02-regulatory', '03-dosage', '04-sv', '05-scores', '06-other')
REGULATORY = {'enhancerdb2', 'fantom5', 'screen_ccre'}
DOSAGE = {'clingen_dosage_gene', 'clingen_dosage_region'}
SV = {'gnomad_sv', '1000g_sv', 'dbvar_studies', 'hgsvc_sv', 'colors_sv', 'pgg_sv', 'dgv', 'clinvar_sv', 'svafotate_core'}
GENES = {'gencode', 'refseq'}
CONTEXT = {'segdup', 'repeatmasker', 'simple_repeat', 'cytoband', 'gap', 'gc', 'umap', 'encode_blacklist', 'reference_fasta'}
LOOKUPS = {'hgnc', 'gencc', 'gnomad_constraint'}
ALIASES_ASSEMBLY = {'CHM13':TARGET, 'CHM13v2.0':TARGET, 'hs1':TARGET, 'hg19':'GRCh37', 'hg38':'GRCh38'}


def dependency_sources():
    base = 'https://s3-us-west-2.amazonaws.com/human-pangenomics/T2T/CHM13/assemblies/chain/v1_nflo/'
    result = {name:(base+name, 'text') for name in (
        'grch38-chm13v2.chain', 'chm13v2-grch38.chain', 'hg19-chm13v2.chain', 'chm13v2-hg19.chain')}
    for ucsc in ('hg19', 'hg38', 'hs1'):
        name = ucsc+'.chrom.sizes'
        result[name] = ('https://hgdownload.soe.ucsc.edu/goldenPath/'+ucsc+'/bigZips/'+name, 'text')
    return result


def policy(rid, category):
    if rid == 'mane':
        return '06-other', 'TRANSCRIPT_MAPPING_REVIEW_REQUIRED', 'MANE transcript designations are not a native CHM13 gene model.'
    if rid in LOOKUPS:
        return '06-other', 'SHARE_BY_IDENTIFIER', 'Reuse by gene identifier; do not relabel genomic coordinates as CHM13.'
    if rid in GENES or category == 'gene_model':
        return '01-native', 'TARGET_GENE_MODEL_REQUIRED', 'Use a provider CHM13 model, or a gene-model-aware transfer; no flat interval lift.'
    if rid in CONTEXT:
        return '01-native', 'TARGET_SPECIFIC_RESOURCE_REQUIRED', 'Use CHM13-specific annotations/recompute; old-reference properties must not be silently transferred.'
    if category == 'conservation' or rid in ('phylop', 'phastcons'):
        return '05-scores', 'SPECIALIZED_SCORE_MAPPING_REQUIRED', 'Keep source alignment score meaning; requires a separate streaming score mapping policy.'
    if rid in ('hgsvc_sv', 'colors_sv'):
        return '01-native', 'PROVIDER_CHM13_CALLSET_REQUIRED', 'Provider CHM13 callsets exist; obtain the assembly-specific release instead of lifting the GRCh38 callset.'
    if rid in REGULATORY:
        return '02-regulatory', 'PROJECT_COORDINATES', 'Project intervals only; preserve source experiment/tissue and all original attributes.'
    if rid in DOSAGE:
        return '03-dosage', 'PROJECT_COORDINATES', 'Projected dosage interval evidence; not new CHM13 clinical curation or a native transcript model.'
    if rid in SV:
        return '04-sv', 'PROJECT_COORDINATES', 'Coordinate evidence only. Alleles, paired breakends, SV type/orientation and variant identity still need semantic validation.'
    return '06-other', 'RESOURCE_POLICY_REVIEW_REQUIRED', 'No reviewed mapping policy for this resource type; do not guess.'


def build_plan(snapshot, selection=None):
    selection = selection or {}
    groups = {}
    for resource in snapshot['resources']:
        rid = ALIASES.get(resource['resourceId'], resource['resourceId'])
        if rid.lower() == 'dbnsfp':
            continue
        assembly = ALIASES_ASSEMBLY.get(resource['assembly'], resource['assembly'])
        for file in resource['files']:
            if file.get('kind') not in ('ecc', 'raw') or file.get('partial') or not file.get('bytes'):
                continue
            # Generated projections are candidates, never evidence of an installed native target.
            if '-lifted-to-' in str(file.get('metadata', {}).get('release', '')):
                continue
            part = component(rid, file['path'])
            key = rid+'@'+part
            group = groups.setdefault(key, dict(resourceId=rid, component=part, category=resource['category'], files={}))
            group['files'].setdefault(assembly, []).append(file)
    unknown = set(selection)-set(groups)
    if unknown:
        raise ValueError('Unknown selection key(s): '+', '.join(sorted(unknown)))
    rows = []
    for key, group in sorted(groups.items()):
        rid = group['resourceId']
        phase, action, reason = policy(rid, group['category'])
        target = group['files'].get(TARGET, [])
        source_assembly, source = None, None
        alternatives = []
        for assembly in ('GRCh38', 'GRCh37'):
            alternatives.extend(dict(f, assembly=assembly) for f in group['files'].get(assembly, [])
                                if f['kind']=='ecc' and f.get('streamAudit', {}).get('status')=='PASSED')
        if target:
            phase, action = '00-existing', 'EXISTING_CHM13_ECC' if any(f['kind']=='ecc' for f in target) else 'CONVERT_EXISTING_CHM13_RAW'
            reason = 'Skip liftOver. Confirm target version is v2.0, source identity and current audit before installation.'
        elif action == 'PROJECT_COORDINATES':
            if key in selection:
                chosen = [f for f in alternatives if f['path']==selection[key]]
                if len(chosen) != 1:
                    raise ValueError('Selection is not a passed source: '+key)
            else:
                preferred = [f for f in alternatives if f['assembly']=='GRCh38'] or alternatives
                def tier(f):
                    return next((i for i, token in enumerate(('/derived/', '/repairs/', '/managed/', '/releases/', '/exports/'))
                                 if token in f['path']), 5)
                chosen = [f for f in preferred if tier(f)==min(map(tier, preferred))] if preferred else []
            if len(chosen) == 1:
                source = chosen[0]; source_assembly = source['assembly']
                if not usable_release(source.get('metadata', {}).get('release')):
                    action, reason = 'SOURCE_RELEASE_REVIEW_REQUIRED', 'Read ECC header/provenance; source release must be verified.'
            elif chosen:
                action, reason = 'SOURCE_SELECTION_REQUIRED', 'Multiple passed versions; select an exact source in selection.json; do not guess newest.'
            else:
                action, reason = 'SOURCE_AUDIT_REQUIRED', 'No passed source ECC in this snapshot; audit source or convert downloaded raw data first.'
        rows.append(dict(key=key, resourceId=rid, component=group['component'], category=group['category'],
                         phase=phase, action=action, reason=reason, targetAssembly=TARGET,
                         sourceAssembly=source_assembly, sourcePath=source['path'] if source else None,
                         sourceRelease=source.get('metadata', {}).get('release') if source else None,
                         sourceHashes=source.get('hashes', {}) if source else {},
                         targetFiles=target, sourceAlternatives=alternatives, activationAllowed=False))
    return dict(schema='svlink-chm13-plan/v1', generatedAt=now(), sourceSnapshotAt=snapshot.get('generatedAt'),
                sourceHost=snapshot.get('host'), excluded=['dbnsfp'], targetAssembly=TARGET,
                resources=sorted(rows, key=lambda r:(r['phase'],r['key'])), activationAllowed=False)


def write_plan(value, output):
    output.mkdir(parents=True, exist_ok=False)
    save(output/'plan.json', value)
    with (output/'plan.tsv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['phase','key','action','source_assembly','source_path','source_release','reason'])
        for r in value['resources']:
            writer.writerow([r['phase'], r['key'], r['action'], r['sourceAssembly'], r['sourcePath'], r['sourceRelease'], r['reason']])
    save(output/'selection.template.json', {r['key']:None for r in value['resources'] if r['action']=='SOURCE_SELECTION_REQUIRED'})
    for r in value['resources']:
        print('[{}] {} {} {}'.format(r['phase'],r['key'],r['action'],r['sourcePath'] or ''), flush=True)


def download_dependencies(output, execute):
    sources = dependency_sources()
    for name,(url,_) in sources.items():
        print('[DEPENDENCY] '+name+' '+url, flush=True)
    if not execute:
        return
    output.mkdir(parents=True, exist_ok=False)
    value = dict(schema='svlink-chm13-dependencies/v1', startedAt=now(), status='RUNNING', files={},
                 chainSource='T2T official CHM13 README; chain/v1_nflo',
                 scope='Coordinate mapping. No target FASTA allele validation; no native annotation download.')
    try:
        for name,(url,fmt) in sources.items():
            evidence = probe(url, fmt, 2)
            save(output/(name+'.links.json'), evidence)
            if evidence['status'] != 'PASSED':
                raise ValueError('Repeated link check failed: '+name)
            info = fetch(url, output/name, fmt)
            info.update(hashes(output/name, {}, 'all'))
            value['files'][name] = info
            save(output/'manifest.json', value)
        value['status'] = 'SUCCEEDED'
    except BaseException as error:
        value.update(status='FAILED', error=str(error))
        raise
    finally:
        value['finishedAt'] = now()
        save(output/'manifest.json', value)


def validate_dependencies(directory):
    value = json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
    if value.get('status') != 'SUCCEEDED':
        raise ValueError('Dependencies have not completed successfully')
    for name in dependency_sources():
        expected = value.get('files', {}).get(name, {}).get('sha256')
        if not expected or hashes(directory/name, {}, 'all').get('sha256') != expected:
            raise ValueError('Dependency changed or unverified: '+name)


def command_for(row, dependencies, output, root, java, javac, heap, threads):
    source = row['sourceAssembly']
    prefix, ucsc = ('grch38','hg38') if source=='GRCh38' else ('hg19','hg19')
    return [sys.executable, str(HERE/'lift_interval_resource.py'), '--source',row['sourcePath'],
            '--source-assembly',source,'--target-assembly',TARGET,
            '--forward-chain',str(dependencies/(prefix+'-chm13v2.chain')),
            '--reverse-chain',str(dependencies/('chm13v2-'+prefix+'.chain')),
            '--source-sizes',str(dependencies/(ucsc+'.chrom.sizes')),
            '--target-sizes',str(dependencies/'hs1.chrom.sizes'),
            '--id',row['resourceId'],'--release',row['sourceRelease'],
            '--output',str(output),'--root',str(root),'--java',java,'--javac',javac,
            '--heap',heap,'--threads',str(threads),'--run']


def run_phase(args):
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    if plan.get('schema') != 'svlink-chm13-plan/v1':
        raise ValueError('Expected CHM13 plan.json')
    selected = [r for r in plan['resources'] if r['phase']==args.phase]
    ready = [r for r in selected if r['action']=='PROJECT_COORDINATES']
    for row in selected:
        print('[{}] {} {}'.format(row['action'],row['key'],row['reason']), flush=True)
    print('[BATCH] phase={} total={} ready={} manual={}'.format(args.phase,len(selected),len(ready),len(selected)-len(ready)), flush=True)
    if not args.run:
        for row in ready:
            print(json.dumps(command_for(row,args.dependencies,args.output/row['key'],args.root,
                                         args.java,args.javac,args.heap,args.threads)), flush=True)
        return
    require_compute_host()
    if not ready:
        raise ValueError('No executable projection in this phase; see plan.tsv actions')
    validate_dependencies(args.dependencies)
    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(schema='svlink-chm13-batch/v1',phase=args.phase,startedAt=now(),status='RUNNING',
                  planPath=str(args.plan),planSha256=hashes(args.plan,{},'all')['sha256'],
                  manualResources=[r['key'] for r in selected if r not in ready],resources=[],activationAllowed=False)
    save(args.output/'batch.json', report)
    try:
        for row in ready:
            target = args.output/row['key']
            log = args.output/(row['key']+'.log')
            result = dict(key=row['key'],source=row['sourcePath'],output=str(target),log=str(log),startedAt=now())
            try:
                path = Path(row['sourcePath'])
                expected = row.get('sourceHashes', {})
                if expected.get('fingerprint') and hashes(path,{},'none').get('fingerprint') != expected['fingerprint']:
                    raise ValueError('Source changed since inventory; rescan and plan again')
                if expected.get('sha256') and hashes(path,{},'all').get('sha256') != expected['sha256']:
                    raise ValueError('Source checksum changed since inventory')
                with log.open('x',encoding='utf-8') as stream:
                    proc = subprocess.run(command_for(row,args.dependencies,target,args.root,args.java,args.javac,
                                                      args.heap,args.threads), stdout=stream,stderr=subprocess.STDOUT)
                result['exitCode'] = proc.returncode
                if proc.returncode:
                    raise ValueError('Conversion failed; inspect '+str(log))
                manifest = json.loads((target/'manifest.json').read_text())
                if manifest.get('status') != 'CANDIDATE_VALIDATED':
                    raise ValueError('Candidate validation did not complete')
                result.update(status='CANDIDATE_VALIDATED',records=manifest['records'],stats=manifest['stats'])
            except Exception as error:
                result.update(status='FAILED',error=str(error))
            result['finishedAt'] = now()
            report['resources'].append(result)
            save(args.output/'batch.json',report)
            print('[{}] {} {}'.format(result['status'],row['key'],str(log)),flush=True)
        report['status'] = 'FAILED' if any(r['status']=='FAILED' for r in report['resources']) else 'PARTIAL_REVIEW_REQUIRED' if report['manualResources'] else 'CANDIDATES_VALIDATED'
    finally:
        if report['status']=='RUNNING':
            report['status']='INTERRUPTED'
        report['finishedAt'] = now()
        save(args.output/'batch.json',report)
    print('[REPORT] '+str(args.output/'batch.json'),flush=True)
    if report['status']!='CANDIDATES_VALIDATED':
        raise SystemExit(1 if report['status']=='FAILED' else 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    plan = commands.add_parser('plan')
    plan.add_argument('--snapshot',type=Path,required=True)
    plan.add_argument('--selection',type=Path,help='JSON object: resource_id@component -> exact passed source ECC path')
    plan.add_argument('--output',type=Path,required=True)
    dependencies = commands.add_parser('dependencies')
    dependencies.add_argument('--output',type=Path,required=True)
    dependencies.add_argument('--run',action='store_true')
    run = commands.add_parser('run')
    run.add_argument('--plan',type=Path,required=True)
    run.add_argument('--phase',choices=PHASES,required=True)
    run.add_argument('--dependencies',type=Path,required=True)
    run.add_argument('--output',type=Path,required=True)
    run.add_argument('--root',type=Path,default=Path('/srv/svlink/resources'))
    run.add_argument('--java',default=os.environ.get('JAVA_BIN','java17'))
    run.add_argument('--javac',default=os.environ.get('JAVAC_BIN','javac17'))
    run.add_argument('--heap',default=os.environ.get('COLLECTION_HEAP','80g'))
    run.add_argument('--threads',type=int,default=int(os.environ.get('COLLECTION_THREADS','4')))
    run.add_argument('--run',action='store_true')
    args = parser.parse_args()
    if args.action=='plan':
        snapshot = json.loads(args.snapshot.read_text(encoding='utf-8'))
        if snapshot.get('schema')!='sdfa-resource-inventory/v1':
            parser.error('Expected resource inventory snapshot.json')
        selection = json.loads(args.selection.read_text(encoding='utf-8')) if args.selection else None
        write_plan(build_plan(snapshot,selection),args.output.resolve())
    elif args.action=='dependencies':
        download_dependencies(args.output.resolve(),args.run)
    else:
        args.plan=args.plan.resolve(); args.output=args.output.resolve(); args.dependencies=args.dependencies.resolve()
        run_phase(args)


if __name__=='__main__':
    main()
