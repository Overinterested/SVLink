#!/usr/bin/env python3
"""Collect only the eight confirmed successful priority ECC products."""
import argparse
import csv
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys


RESOURCES = [
    ('ClinVar_SV_20261004', 'GRCh38', 'clinical', 'clinvar', 'ClinVar SV', 'main'),
    ('ClinGen_gene', 'GRCh38', 'dosage', 'clingen_gene', 'ClinGen gene dosage', 'gene'),
    ('ClinGen_region', 'GRCh38', 'dosage', 'clingen_region', 'ClinGen region dosage', 'main'),
    ('ClinGen_recurrent_CNV', 'GRCh38', 'dosage', 'clingen_cnv', 'ClinGen recurrent CNV', 'main'),
    ('EnhancerDB2', 'GRCh38', 'regulatory', 'enhancerdb2', 'EnhancerDB2', 'enhancer'),
    ('RefSeq_CHM13', 'T2T-CHM13v2.0', 'gene', 'refseq_chm13', 'RefSeq CHM13', 'main'),
    ('HGSVC3_CHM13_INSDEL', 'T2T-CHM13v2.0', 'known_sv', 'hgsvc3_chm13_insdel', 'HGSVC3 CHM13 INS/DEL', 'main'),
    ('HGSVC3_CHM13_INV', 'T2T-CHM13v2.0', 'known_sv', 'hgsvc3_chm13_inv', 'HGSVC3 CHM13 INV', 'main'),
]


def sha256(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):result.update(block)
    return result.hexdigest()


def successful_run(run, name, assembly):
    with (run/'metadata/build-status.tsv').open() as stream:
        rows=list(csv.DictReader(stream,delimiter='\t'))
    matches=[r for r in rows if r['resource']==name and r['assembly']==assembly and r['status']=='SUCCEEDED']
    if len(matches)!=1:raise ValueError('Expected one SUCCEEDED build: '+name)
    path=Path(matches[0]['output']).resolve()
    expected=(run/assembly/name).resolve()
    if path!=expected:raise ValueError('Unexpected build output path: '+str(path))
    return path,Path(matches[0]['log'])


def collect(main_run, gene_dir, enhancer_run, bundle):
    if bundle.exists():raise ValueError('Bundle directory already exists; use a new name')
    bundle.mkdir(parents=True)
    catalog=[]; file_hashes={}; entries=[]
    for name,assembly,category,rid,label,origin in RESOURCES:
        if origin=='gene':
            source=gene_dir
            log=None
        else:
            source,log=successful_run(main_run if origin=='main' else enhancer_run,name,assembly)
        provenance=json.loads((source/'provenance.json').read_text())
        if provenance.get('assembly')!=assembly:raise ValueError('Provenance assembly mismatch: '+name)
        release=provenance.get('release') or ('export-'+provenance['exportHeaderDate'] if 'exportHeaderDate' in provenance else None)
        if not release:raise ValueError('Missing release: '+name)
        destination=bundle/'ecc'/assembly/category/name
        destination.mkdir(parents=True)
        for suffix in ('.ecc','.ecc.ranges.tsv'):
            filename=name+suffix
            source_file=source/filename
            if not source_file.is_file() or source_file.stat().st_size==0:raise ValueError('Missing or empty file: '+str(source_file))
            target=destination/filename
            before=source_file.stat()
            shutil.copy2(str(source_file),str(target))
            digest=sha256(target)
            after=source_file.stat()
            if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino) or digest!=sha256(source_file):
                raise ValueError('Source changed while copying: '+str(source_file))
            file_hashes[str(target.relative_to(bundle))]=digest
        target=destination/'provenance.json'
        shutil.copy2(str(source/'provenance.json'),str(target))
        file_hashes[str(target.relative_to(bundle))]=sha256(target)
        if log and log.is_file():
            target=bundle/'metadata/logs'/(name+'.log')
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(str(log),str(target))
            file_hashes[str(target.relative_to(bundle))]=sha256(target)
        # Keep coordinate-unmapped results for provenance; not huge source/work TSVs.
        for extra in ('unmapped.bed','unmapped.tsv'):
            if (source/extra).is_file():
                target=destination/extra
                shutil.copy2(str(source/extra),str(target))
                file_hashes[str(target.relative_to(bundle))]=sha256(target)
        if origin=='gene' and (source/'normalized.tsv.unmapped.tsv').is_file():
            target=destination/'unmapped.tsv'
            shutil.copy2(str(source/'normalized.tsv.unmapped.tsv'),str(target))
            file_hashes[str(target.relative_to(bundle))]=sha256(target)
        resource=dict(id=rid,label=label,path=str((destination/(name+'.ecc')).relative_to(bundle/'ecc')),
                      release=release,assembly=assembly,category='known_sv' if rid=='clinvar' else category,
                      available=True,defaultSelected=assembly=='GRCh38',sourceUrl=provenance.get('sourceUrl') or
                      ('https://ftp.clinicalgenome.org/ClinGen_gene_curation_list_GRCh38.tsv' if origin=='gene' else ''),
                      unavailableReason=None)
        catalog.append(resource)
        entries.append(dict(resource=name,assembly=assembly,release=release,sourceDirectory=str(source),path=resource['path']))
    metadata=bundle/'metadata';metadata.mkdir(exist_ok=True)
    for label,run in [('main',main_run),('enhancer',enhancer_run)]:
        path=metadata/(label+'-build-status.tsv')
        shutil.copy2(str(run/'metadata/build-status.tsv'),str(path))
        file_hashes[str(path.relative_to(bundle))]=sha256(path)
    for filename,items in [('resources.json',catalog),('resources-grch38.json',[r for r in catalog if r['assembly']=='GRCh38'])]:
        path=bundle/filename
        path.write_text(json.dumps(items,indent=2)+'\n')
        file_hashes[filename]=sha256(path)
    manifest=dict(schema='sdfa-priority-bundle-v1',createdAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  resources=entries,resourceCount=len(entries),grch38Count=5,chm13Count=3,
                  files=file_hashes,resourceRoot='ecc',dbnsfpIncluded=False,bigWigIncluded=False,
                  notes=['Eight ECC products only; no raw databases, runtimes or sort intermediates.',
                         'GRCh38 and T2T-CHM13v2.0 must be annotated as separate assemblies.',
                         'ClinGen gene dosage is not a transcript reference model.'])
    (bundle/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    with (bundle/'checksums.sha256').open('w') as stream:
        for path,digest in sorted(file_hashes.items()):stream.write(digest+'  '+path+'\n')
    (bundle/'README.txt').write_text('Use ecc/ as resource root. resources-grch38.json selects the five new GRCh38 resources.\n'
        'Merge with your previous GENCODE/RefSeq catalog before testing gene/transcript views.\n'
        'metadata/*-build-status.tsv are historical run records; manifest.json lists the combined bundle.\n')
    # The shell wrapper validates the actual copies, so original files need not
    # be rescanned by Java before being copied.
    return [(bundle/'ecc'/entry['path'],entry['assembly']) for entry in catalog]


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--main-run',type=Path,required=True)
    parser.add_argument('--gene-dir',type=Path,required=True)
    parser.add_argument('--enhancer-run',type=Path,required=True)
    parser.add_argument('--bundle',type=Path,required=True)
    args=parser.parse_args()
    for file,assembly in collect(args.main_run,args.gene_dir,args.enhancer_run,args.bundle):
        print(str(file)+'\t'+assembly)
