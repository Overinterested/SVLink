#!/usr/bin/env python3
"""Verify/extract a priority bundle and optionally merge the previous local catalog."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile

from package_priority_ecc import sha256


def confined(root, name):
    relative=PurePosixPath(name)
    if relative.is_absolute() or '..' in relative.parts or '\\' in name:
        raise ValueError('Unsafe archive/catalog path: '+name)
    path=root.joinpath(*relative.parts).resolve()
    try:path.relative_to(root.resolve())
    except ValueError:raise ValueError('Path escapes resource root: '+name)
    return path


def import_bundle(archive, output, existing_root=None, existing_catalog=None):
    output=output.resolve()
    if existing_root is not None:existing_root=existing_root.resolve()
    if output.exists() or Path(str(output)+'.building').exists():raise ValueError('Output/staging exists; choose a new directory')
    checksum_file=Path(str(archive)+'.sha256')
    if not checksum_file.is_file():raise ValueError('Download the archive .sha256 sidecar first')
    expected=checksum_file.read_text().split()[0]
    if len(expected)!=64 or sha256(archive)!=expected:raise ValueError('Archive SHA-256 mismatch')
    stage=Path(str(output)+'.building');stage.mkdir(parents=True)
    with tarfile.open(str(archive),'r:gz') as package:
        members=package.getmembers()
        roots={PurePosixPath(m.name).parts[0] for m in members if PurePosixPath(m.name).parts}
        if len(roots)!=1:raise ValueError('Expected exactly one bundle root')
        bundle=stage/next(iter(roots))
        seen=set()
        for member in members:
            target=confined(stage,member.name)
            if target in seen:raise ValueError('Duplicate archive member')
            seen.add(target)
            if member.isdir():target.mkdir(parents=True,exist_ok=True);continue
            if not member.isfile():raise ValueError('Archive links/devices are not accepted')
            target.parent.mkdir(parents=True,exist_ok=True)
            with package.extractfile(member) as src, target.open('wb') as dest:shutil.copyfileobj(src,dest)
    manifest=json.loads((bundle/'manifest.json').read_text())
    if manifest.get('schema')!='sdfa-priority-bundle-v1' or manifest.get('resourceCount')!=8:
        raise ValueError('Unexpected bundle schema or resource count')
    for name,digest in manifest['files'].items():
        path=confined(bundle,name)
        if not path.is_file() or sha256(path)!=digest:raise ValueError('Bundle member checksum mismatch: '+name)
    resources=json.loads((bundle/'resources.json').read_text())
    if len(resources)!=8 or len({r['id'] for r in resources})!=8:raise ValueError('Invalid catalog resource IDs')
    if sum(r['assembly']=='GRCh38' for r in resources)!=5:raise ValueError('Unexpected assembly count')
    for resource in resources:
        path=confined(bundle/'ecc',resource['path'])
        if not path.is_file():raise ValueError('Catalog file not found')
    combined=list(resources);additional=[]
    if (existing_root is None)!=(existing_catalog is None):raise ValueError('Both existing-root and existing-catalog are required')
    if existing_root is not None:
        old=json.loads(existing_catalog.read_text())
        if isinstance(old,dict):old=old['resources']
        new_ids={r['id'] for r in resources}
        if len({r['id'] for r in old})!=len(old):raise ValueError('Duplicate IDs in existing catalog')
        for item in old:
            if item['id'] in new_ids:continue
            resource=dict(item)
            if resource.get('available',True):
                source=confined(existing_root,resource['path'])
                if not source.is_file():raise ValueError('Existing resource missing: '+str(source))
                target=confined(bundle/'ecc','legacy/'+resource['id']+'/'+source.name)
                target.parent.mkdir(parents=True,exist_ok=True)
                for suffix in ('','.ranges.tsv'):
                    origin=Path(str(source)+suffix);dest=Path(str(target)+suffix)
                    if not origin.is_file():raise ValueError('Existing ECC or ranges missing: '+str(origin))
                    try:os.link(str(origin),str(dest));mode='hardlink'
                    except OSError:shutil.copy2(str(origin),str(dest));mode='copy'
                    additional.append(dict(file=str(dest.relative_to(bundle)),source=str(origin),mode=mode))
                resource['path']=str(target.relative_to(bundle/'ecc'))
            combined.append(resource)
    combined_file=bundle/'resources-combined.json'
    combined_file.write_text(json.dumps(combined,indent=2)+'\n')
    (bundle/'local-import.json').write_text(json.dumps(dict(archive=str(archive),archiveSha256=expected,
        existingRoot=str(existing_root) if existing_root else None,legacyFiles=additional,
        catalog='resources-combined.json'),indent=2)+'\n')
    # The containing .building tree is retained as the extraction work area;
    # only the fully verified bundle is published to the requested final path.
    bundle.rename(output)
    stage.rmdir()
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--existing-root',type=Path)
    parser.add_argument('--existing-catalog',type=Path)
    args=parser.parse_args()
    result=import_bundle(args.archive,args.output,args.existing_root,args.existing_catalog)
    print('[IMPORTED] '+str(result))
    print('SDFA_ANNOTATION_RESOURCE_ROOT='+str(result/'ecc'))
    print('SDFA_ANNOTATION_CATALOG='+str(result/'resources-combined.json'))
