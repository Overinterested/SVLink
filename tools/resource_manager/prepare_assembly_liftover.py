#!/usr/bin/env python3
"""Download and record both UCSC chain directions and assembly size dictionaries."""
import argparse
from pathlib import Path

from collection_pipeline import fetch, probe, save
from resource_inventory import now

SOURCES = {
    'hg19ToHg38.over.chain.gz': ('https://hgdownload.soe.ucsc.edu/goldenPath/hg19/liftOver/hg19ToHg38.over.chain.gz','gzip'),
    'hg38ToHg19.over.chain.gz': ('https://hgdownload.soe.ucsc.edu/goldenPath/hg38/liftOver/hg38ToHg19.over.chain.gz','gzip'),
    'hg19.chrom.sizes': ('https://hgdownload.soe.ucsc.edu/goldenPath/hg19/bigZips/hg19.chrom.sizes','text'),
    'hg38.chrom.sizes': ('https://hgdownload.soe.ucsc.edu/goldenPath/hg38/bigZips/hg38.chrom.sizes','text'),
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True,help='New dependency generation directory')
    p.add_argument('--run',action='store_true')
    a = p.parse_args()
    for name, (url, _) in SOURCES.items(): print('[PLAN] '+name+' '+url,flush=True)
    if not a.run: return
    a.output=a.output.resolve(); a.output.mkdir(parents=True,exist_ok=False)
    manifest=dict(schema='svlink-assembly-dependencies/v1',startedAt=now(),status='RUNNING',files={})
    try:
        for name,(url,fmt) in SOURCES.items():
            evidence=probe(url,fmt,2); save(a.output/(name+'.links.json'),evidence)
            if evidence['status']!='PASSED': raise ValueError('Repeated link check failed: '+url)
            manifest['files'][name]=fetch(url,a.output/name,fmt)
            save(a.output/'manifest.json',manifest)
        manifest['status']='SUCCEEDED'
    except BaseException as error:
        manifest.update(status='FAILED',error=str(error)); raise
    finally:
        manifest['finishedAt']=now(); save(a.output/'manifest.json',manifest)


if __name__=='__main__': main()
