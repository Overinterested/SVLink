#!/usr/bin/env python3
"""Quarantine two confirmed out-of-bounds r2.1 source records and rebuild on compute node."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from assembly_runtime import require_compute_host
from collection_pipeline import entries, new_id, resource_dir, resolved_source, save
from resource_inventory import read_json

HERE=Path(__file__).resolve().parent
KEY='gnomad_sv@GRCh37@main'
SHA256='c843ff53b4bf36c7f733cb08565860065b3b0189375d135e33db0886381598d8'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--plan',type=Path,required=True,help='Original assembly completion plan directory')
    p.add_argument('--run',action='store_true')
    a=p.parse_args()
    rows=[r for r in entries(a.plan/'native-targets.json') if r['key']==KEY]
    if len(rows)!=1:raise ValueError('Expected one GRCh37 gnomAD plan')
    row=rows[0]
    if row['release']!='r2.1' or row['coordinates']!='0-based-half-open':
        raise ValueError('Unexpected source release or coordinate convention')
    row['coordinateExclusions']={
        'gnomAD-SV_v2.1_DUP_17_45077':dict(contig='17',start=81155100,end=81196000,
            reason='Source END exceeds GRCh37 chr17 length 81195210 by 790 bp; original retained without clipping'),
        'gnomAD-SV_v2.1_DUP_17_45082':dict(contig='17',start=81180750,end=81196000,
            reason='Source END exceeds GRCh37 chr17 length 81195210 by 790 bp; original retained without clipping')}
    print('[PLAN] inputRecords=387477 expectedOutputRecords=387475 quarantined=2; no coordinate clipping',flush=True)
    if not a.run:return
    require_compute_host()
    source,evidence=resolved_source(row,resource_dir(a.root,row))
    if evidence['source']['sha256']!=SHA256:
        raise ValueError('Source SHA-256 differs from reviewed official file; review before exclusions')
    directory=a.root/'management/gnomad-coordinate-recovery'/new_id()
    directory.mkdir(parents=True)
    # entries() regenerates the key; keep the original row metadata and explicit exclusions.
    row['assemblies']=['GRCh37']
    manifest=directory/'manifest.json'
    save(manifest,dict(schema='sdfa-collection-plan/v1',entries=[row],
        sourceReview=dict(sha256=SHA256,sourcePath=str(source),totalRecords=387477,
                          quarantinedRecords=2,expectedRetainedRecords=387475)))
    subprocess.run([sys.executable,str(HERE/'collection_pipeline.py'),'convert',
        '--root',str(a.root),'--manifest',str(manifest),'--only',KEY,'--assemblies','GRCh37',
        '--run','--refresh-inventory'],check=True)


if __name__=='__main__':main()
