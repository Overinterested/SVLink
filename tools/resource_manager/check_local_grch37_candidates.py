#!/usr/bin/env python3
"""Find local GRCh37 resource candidates without promoting them to server evidence."""
import argparse
import csv
import json
import re
from pathlib import Path

from render_resource_snapshot import SnapshotParser

HERE = Path(__file__).resolve().parent
ALIASES = {
    'pgg_sv':['pgg'], 'gnomad_sv':['gnomad'], '1000g_sv':['1000g'],
    'dbvar_studies':['dbvar','nstd'], 'dbvar_nr_common':['dbvar','nstd'],
    'dbvar_nr_pathogenic':['dbvar','nstd'], 'screen_ccre':['ccre'],
    'repeatmasker':['repeatmasker','rmsk','repeat'], 'simple_repeat':['simplerepeat','simple_repeat'],
    'cytoband':['cytoband'], 'gap':['gap'], 'enhancerdb2':['enhancerdb2'],
    'phylop':['phylop'], 'phastcons':['phastcons'], 'gencode':['gencode'],
    'refseq':['refseq','refgene'], 'dgv':['dgv'], 'colors_sv':['colors'],
    'hgsvc_sv':['hgsvc'], 'svafotate_core':['svafotate'], 'genehancer':['genehancer'],
    'enhanceratlas':['enhanceatlas'], 'tad':['tad'], 'gene':['refgene'],
}
ASSEMBLY = re.compile(r'grch[_-]?37|hg19|hg37|b37', re.I)
EXTENSIONS = {'.ecc','.ccf','.bed','.gz','.gtf','.bw','.bigwig','.txt','.tsv','.vcf','.fasta','.fa'}


def load_snapshot(path):
    text=path.read_text(encoding='utf-8')
    if path.suffix.lower()=='.html':
        parser=SnapshotParser();parser.feed(text);text=''.join(parser.parts)
    value=json.loads(text)
    if value.get('schema')!='sdfa-resource-inventory/v1':raise ValueError('Unsupported server snapshot')
    return value


def candidates(snapshot,roots):
    paths=[]
    for root in roots:
        if not root.exists():continue
        for path in root.rglob('*'):
            try:
                if path.is_file() and path.suffix.lower() in EXTENSIONS and ASSEMBLY.search(str(path)):
                    paths.append(path.resolve())
            except OSError:pass
    result=[]
    for row in snapshot['resources']:
        if row.get('assembly')!='GRCh37' or row.get('files'):continue
        names=ALIASES.get(row['resourceId'],[row['resourceId'].replace('_','')])
        normalized=[n.lower().replace('_','') for n in names]
        matches=[]
        for path in paths:
            folded=str(path).lower().replace('_','').replace('-','')
            if any(name in folded for name in normalized):
                suffix=path.suffix.lower()
                state='LEGACY_CCF_NOT_ECC' if suffix=='.ccf' else 'LOCAL_ECC_NEEDS_AUDIT' if suffix=='.ecc' else 'LOCAL_RAW_CANDIDATE'
                matches.append(dict(path=str(path),bytes=path.stat().st_size,format=suffix,state=state))
        result.append(dict(key=row['key'],resourceId=row['resourceId'],name=row['name'],priority=row['priority'],
            serverStatus='NOT_OBSERVED',localCandidates=matches,
            conclusion='LOCAL_CANDIDATE_ONLY' if matches else 'NO_LOCAL_CANDIDATE_FOUND'))
    return dict(schema='sdfa-local-grch37-candidates/v1',serverSnapshotId=snapshot.get('snapshotId'),
        serverHost=snapshot.get('host'),serverSnapshotAt=snapshot.get('generatedAt'),
        roots=[str(p.resolve()) for p in roots],resources=result,
        limitation='Local candidate paths are not server files, source validation, license clearance, or annotation acceptance.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--snapshot',type=Path,required=True)
    p.add_argument('--root',type=Path,action='append',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();value=candidates(load_snapshot(a.snapshot),a.root)
    a.output.mkdir(parents=True,exist_ok=True)
    (a.output/'local-grch37-candidates.json').write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    with (a.output/'local-grch37-candidates.tsv').open('w',newline='',encoding='utf-8') as stream:
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        writer.writerow(['resource','priority','server_status','local_candidate_state','path','bytes'])
        for row in value['resources']:
            if row['localCandidates']:
                for f in row['localCandidates']:writer.writerow([row['key'],row['priority'],row['serverStatus'],f['state'],f['path'],f['bytes']])
            else:writer.writerow([row['key'],row['priority'],row['serverStatus'],'NONE','',''])
    count=sum(bool(r['localCandidates']) for r in value['resources'])
    print('[LOCAL_CANDIDATES] {} of {} server-unobserved GRCh37 resources have likely local file matches'.format(count,len(value['resources'])))
    print('[REPORT] '+str(a.output/'local-grch37-candidates.tsv'))


if __name__=='__main__':main()
