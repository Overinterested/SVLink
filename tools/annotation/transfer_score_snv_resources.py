#!/usr/bin/env python3
"""Package/import the published score ECC and dbNSFP products, without raw/work data."""
import argparse
import datetime
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile


def digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):value.update(block)
    return value.hexdigest()


def safe(root,name):
    relative=PurePosixPath(name)
    if not relative.parts or relative.is_absolute() or '..' in relative.parts or '\\' in name:
        raise ValueError('Unsafe resource path: '+name)
    target=root.joinpath(*relative.parts).resolve()
    try:target.relative_to(root.resolve())
    except ValueError:raise ValueError('Path escapes bundle: '+name)
    return target


class HashReader:
    def __init__(self,stream):self.stream=stream;self.hash=hashlib.sha256()
    def read(self,size=-1):
        data=self.stream.read(size);self.hash.update(data);return data


def choose(source,name):
    manifest=json.loads((source/'manifest.json').read_text())
    if manifest.get('assembly')!='GRCh38':raise ValueError('Wrong assembly')
    if name=='dbnsfp':
        if manifest.get('schema')!='dbnsfp-grouped-v4':raise ValueError('Expected completed dbNSFP v4')
        records=manifest['eccStats']['records']
        if records<=0 or records!=manifest['normalization']['outputRecords']:raise ValueError('dbNSFP record count mismatch')
        extra=['ecc-stats.json','normalization.json','header.tsv','schema.tsv','contigs.txt','source-snapshot.json']
        with gzip.open(source/'records.tsv.gz','rt') as stream:columns=stream.readline().lstrip('#').rstrip('\r\n').split('\t')
        if columns[:5]!=['chrom','pos','ref','alt','source_row']:raise ValueError('Wrong indexed dbNSFP header')
        query_manifest=dict(assembly='GRCh38',release=manifest['release'],sourceUrl='https://www.gersteinlab.org/dbNSFP/',
            licenseStatus=manifest.get('licenseStatus','review_required'),file='records.tsv.gz',index='records.tsv.gz.csi',
            columns=columns,engine='BGZF+Tabix',coordinateSystem='1-based-inclusive',
            matchRule='assembly+chrom+pos+REF+ALT',svContext='Context only; do not infer sample SNP genotypes from an SV')
        generated={'query-manifest.json':query_manifest}
    else:
        if manifest.get('schema')!='conservation-score-v1' or manifest.get('resource')!=name or manifest.get('records',0)<=0:
            raise ValueError('Expected completed conservation score resource: '+name)
        records=manifest['records'];extra=[];generated={}
    files=dict(manifest['files'])
    required=['dbNSFP.ecc','dbNSFP.ecc.ranges.tsv','records.tsv.gz','records.tsv.gz.csi','schema.json'] if name=='dbnsfp' else [name+'.ecc',name+'.ecc.ranges.tsv',name+'.ecc.stats.json','source.json','bigWigInfo.txt']
    if not all(f in files for f in required):raise ValueError('Missing required build checksum entries')
    for filename in list(files)+extra+['manifest.json','checksums.sha256']:
        path=safe(source,filename)
        if not path.is_file() or path.is_symlink():raise ValueError('Missing file or unexpected symlink: '+str(path))
        if filename not in files:files[filename]=dict(sha256=digest(path),bytes=path.stat().st_size)
    return manifest,files,generated,records


def pack_one(source,name,destination):
    if '.building' in source.parts or source.name.endswith('.building'):raise ValueError('Cannot package an unfinished build')
    manifest,files,generated,records=choose(source,name)
    destination.mkdir(parents=True,exist_ok=True)
    archive=destination/(name+'-grch38-20261013.tar.gz');partial=Path(str(archive)+'.partial')
    if archive.exists() or partial.exists():raise ValueError('Archive/partial exists; use a new --output directory')
    total=sum(safe(source,n).stat().st_size for n in files)
    # gzip -1 can expand incompressible bytes slightly; leave headroom.
    if shutil.disk_usage(destination).free < total*1.02+64*1024**2:
        raise ValueError('Not enough server free disk for one archive: '+name)
    transfer=dict(schema='score-snv-transfer-v1',id=name,assembly='GRCh38',records=records,
                  release=manifest.get('release'),files={},sourceDirectory=str(source),
                  createdAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  buildValidation='Published source manifests and SHA-256 matched during packaging; no full ECC rescan')
    for filename,expected in files.items():
        transfer['files'][filename]=dict(sha256=expected['sha256'],bytes=safe(source,filename).stat().st_size)
    generated_data={filename:(json.dumps(value,indent=2)+'\n').encode() for filename,value in generated.items()}
    for filename,data in generated_data.items():
        transfer['files'][filename]=dict(sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    print('[PACKING] {} records={} uncompressedBytes={} archive={}'.format(name,records,total,archive),flush=True)
    with tarfile.open(str(partial),'w:gz',compresslevel=1,format=tarfile.PAX_FORMAT) as tar:
        # Manifest first permits bounded, sequential extraction of huge packs.
        data=(json.dumps(transfer,indent=2)+'\n').encode()
        info=tarfile.TarInfo(name+'/transfer-manifest.json');info.size=len(data);info.mode=0o644;tar.addfile(info,io.BytesIO(data))
        for filename,expected in sorted(files.items()):
            path=safe(source,filename);before=path.stat()
            if expected.get('bytes',before.st_size)!=before.st_size:raise ValueError('Source size mismatch: '+filename)
            info=tarfile.TarInfo(name+'/'+filename);info.size=before.st_size;info.mode=0o644
            with path.open('rb') as stream:
                hashed=HashReader(stream);tar.addfile(info,hashed)
            after=path.stat()
            if hashed.hash.hexdigest()!=expected['sha256'] or (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
                raise ValueError('Source checksum mismatch or changed file: '+filename)
            transfer['files'][filename]=dict(sha256=expected['sha256'],bytes=before.st_size)
        for filename,data in generated_data.items():
            info=tarfile.TarInfo(name+'/'+filename);info.size=len(data);info.mode=0o644;tar.addfile(info,io.BytesIO(data))
            transfer['files'][filename]=dict(sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    checksum=digest(partial)
    partial.rename(archive)
    Path(str(archive)+'.sha256').write_text(checksum+'  '+archive.name+'\n')
    print('[SUCCEEDED] '+str(archive),flush=True)


def import_one(archive,root):
    archive=archive.resolve();root=root.resolve();root.mkdir(parents=True,exist_ok=True)
    expected=Path(str(archive)+'.sha256').read_text().split()[0]
    if len(expected)!=64 or digest(archive)!=expected:raise ValueError('Archive SHA-256 mismatch')
    with tarfile.open(str(archive),'r|gz') as tar:
        entry=tar.next()
        if entry is None:raise ValueError('Empty archive')
        parts=PurePosixPath(entry.name).parts
        if len(parts)!=2 or parts[1]!='transfer-manifest.json':raise ValueError('Expected transfer manifest first')
        name=parts[0]
        if name not in ('phyloP100way','phastCons100way','dbnsfp'):raise ValueError('Unknown resource')
        if entry.size>2*1024**2 or not entry.isfile():raise ValueError('Invalid transfer manifest')
        transfer=json.load(tar.extractfile(entry))
        if transfer.get('schema')!='score-snv-transfer-v1' or transfer.get('id')!=name:raise ValueError('Wrong transfer schema')
        destination=root/name;stage=root/(name+'.building')
        if destination.exists() or stage.exists():raise ValueError('Resource/staging already exists: '+str(destination))
        total=sum(v['bytes'] for v in transfer['files'].values())
        if shutil.disk_usage(root).free<total+1024**3:raise ValueError('Insufficient disk to extract {} bytes for {}'.format(total,name))
        stage.mkdir();seen=set()
        (stage/'transfer-manifest.json').write_text(json.dumps(transfer,indent=2)+'\n')
        seen.add('transfer-manifest.json')
        while True:
            member=tar.next()
            if member is None:break
            parts=PurePosixPath(member.name).parts
            if len(parts)<2 or parts[0]!=name:raise ValueError('Unexpected archive root')
            filename=str(PurePosixPath(*parts[1:]));target=safe(stage,filename)
            if filename in seen or not member.isfile():raise ValueError('Duplicate or non-file archive member')
            seen.add(filename)
            spec=transfer['files'].get(filename)
            if filename!='transfer-manifest.json' and (spec is None or spec['bytes']!=member.size):raise ValueError('Unexpected archive file')
            target.parent.mkdir(parents=True,exist_ok=True)
            with tar.extractfile(member) as source,target.open('wb') as out:
                hashed=HashReader(source)
                shutil.copyfileobj(hashed,out,1024**2)
            if spec and hashed.hash.hexdigest()!=spec['sha256']:raise ValueError('Member checksum mismatch: '+filename)
        if seen!=set(transfer['files'])|{'transfer-manifest.json'}:raise ValueError('Missing archive members')
    stage.rename(destination)
    regenerate_catalogs(root)
    print('[IMPORTED] '+str(destination),flush=True)


def regenerate_catalogs(root):
    catalog=[]
    for name in ('phyloP100way','phastCons100way','dbnsfp'):
        path=root/name/'transfer-manifest.json'
        if not path.is_file():continue
        entry=json.loads(path.read_text())
        catalog.append(dict(id=name.lower(),label='dbNSFP' if name=='dbnsfp' else name,assembly='GRCh38',
            release=entry['release'],records=entry['records'],kind='SNV' if name=='dbnsfp' else 'CONSERVATION_SCORE',
            directory=str(root/name),manifest=str(root/name/('query-manifest.json' if name=='dbnsfp' else 'manifest.json')),
            imported=True,webAvailable=False,queryMode='exact_allele_or_SV_context' if name=='dbnsfp' else 'length_weighted_interval_summary'))
    (root/'specialized-resources.json').write_text(json.dumps(catalog,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command')
    pack=sub.add_parser('pack')
    pack.add_argument('--score-result',type=Path,required=True)
    pack.add_argument('--dbnsfp-result',type=Path,required=True)
    pack.add_argument('--output',type=Path,required=True)
    pack.add_argument('--only',choices=['phyloP100way','phastCons100way','dbnsfp'])
    load=sub.add_parser('import')
    load.add_argument('archives',type=Path,nargs='+')
    load.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='pack':
        for name in ([args.only] if args.only else ('phyloP100way','phastCons100way','dbnsfp')):
            pack_one(args.dbnsfp_result if name=='dbnsfp' else args.score_result/name,name,args.output)
    elif args.command=='import':
        for archive in args.archives:import_one(archive,args.output)
    else:parser.error('Choose pack or import')
