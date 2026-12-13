#!/usr/bin/env python3
"""Audit every configured direct file in repeated bounded HTTP checks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path

from collection_pipeline import entries, probe, save, now


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,default=Path(__file__).with_name('collection-manifest.json'))
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--rounds',type=int,default=2)
    parser.add_argument('--workers',type=int,default=5)
    args=parser.parse_args()
    if not 2<=args.rounds<=5 or not 1<=args.workers<=8:parser.error('rounds 2..5, workers 1..8')
    rows=entries(args.manifest)
    urls={r['url']:r['format'] for r in rows if not r.get('blockedReason')}
    for row in rows:
        if row.get('blockedReason'):continue
        if row.get('checksumUrl'):urls[row['checksumUrl']]='text'
        if row['assembly']!='Independent':
            ucsc={'GRCh37':'hg19','GRCh38':'hg38','CHM13':'hs1'}[row['assembly']]
            urls['https://hgdownload.soe.ucsc.edu/goldenpath/{0}/bigZips/{0}.chrom.sizes'.format(ucsc)]='text'
        if row['id']=='refseq':urls[row['url'].replace('_genomic.gtf.gz','_assembly_report.txt')]='text'
    checks=[]
    def check(item):
        url,fmt=item
        value=probe(url,fmt,args.rounds)
        print('[{}] {}'.format(value['status'],url),flush=True)
        return value
    args.output.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for result in pool.map(check,urls.items()):
            checks.append(result)
            save(args.output/'link-checks.json',dict(schema='sdfa-collection-link-checks/v1',generatedAt=now(),checks=checks,complete=len(checks)==len(urls)))
    with (args.output/'link-checks.tsv').open('w') as stream:
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n');writer.writerow(['url','format','status','round','head_status','get_status','prefix_bytes','error'])
        for value in checks:
            for attempt in value['rounds']:
                writer.writerow([value['url'],value['format'],attempt['status'],attempt['round'],attempt.get('head',{}).get('status'),attempt.get('get',{}).get('status'),attempt.get('get',{}).get('bytesRead'),attempt.get('error') or attempt.get('headError')])
    print('Passed {} / {} links in {} rounds'.format(sum(c['status']=='PASSED' for c in checks),len(checks),args.rounds))
    raise SystemExit(0 if all(c['status']=='PASSED' for c in checks) else 1)


if __name__=='__main__':main()
