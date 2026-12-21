#!/usr/bin/env python3
"""Versioned resource downloads/builds with per-resource operation evidence."""
import argparse
import contextlib
import csv
import datetime as dt
import fcntl
import gzip
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from email.utils import parsedate_to_datetime

from resource_inventory import atomic, hashes, now, read_json, scan, safe_source_url

HERE = Path(__file__).resolve().parent
AGENT = 'SDFA-resource-collection/1.0 (bounded audit; operator-managed research resources)'


def save(path, value):
    atomic(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def entries(manifest):
    value = read_json(Path(manifest))
    if value.get('schema') != 'sdfa-collection-plan/v1':
        raise ValueError('Unsupported collection plan')
    result = []
    for template in value['entries']:
        for assembly in template['assemblies']:
            row = dict(template, assembly=assembly)
            fmt = dict(assembly=assembly, ucsc={'GRCh37':'hg19','GRCh38':'hg38','CHM13':'hs1'}.get(assembly,''))
            for field in ('url', 'checksumUrl'):
                if row.get(field):
                    row[field] = row[field].format(**fmt)
            for field in ('id','release','variant'):
                if not re.fullmatch(r'[A-Za-z0-9_.-]+', row.get(field, 'main')):
                    raise ValueError('Unsafe plan identity: ' + field)
            row['key'] = row['id'] + '@' + assembly + '@' + row.get('variant','main')
            row['profile'] = row.get('profile','core')
            row['filename'] = row.get('filename') or Path(urlsplit(row['url']).path).name
            if Path(row['filename']).name != row['filename'] or row['filename'] in ('.','..',''):
                raise ValueError('Unsafe filename')
            if urlsplit(row['url']).scheme != 'https':
                raise ValueError('Official download must use HTTPS')
            result.append(row)
    if len({r['key'] for r in result}) != len(result):
        raise ValueError('Duplicate collection identity')
    return result


def request(url, method='GET', headers=None, timeout=30):
    return urlopen(Request(url, method=method, headers={'User-Agent':AGENT, 'Accept-Encoding':'identity', **(headers or {})}), timeout=timeout)


def prefix_valid(prefix, fmt):
    if not prefix:
        raise ValueError('Empty response')
    stripped = prefix.lstrip().lower()
    if stripped.startswith((b'<!doctype html', b'<html', b'<?xml', b'<error', b'<head')):
        raise ValueError('Received web/error page instead of resource')
    if fmt == 'gzip' and prefix[:2] != b'\x1f\x8b':
        raise ValueError('Missing gzip signature')
    if fmt == 'bigwig' and prefix[:4] not in (b'\x26\xfc\x8f\x88', b'\x88\x8f\xfc\x26'):
        raise ValueError('Missing bigWig signature')
    if fmt == 'text':
        import codecs
        codecs.getincrementaldecoder('utf-8-sig')('strict').decode(prefix,final=False)


def retry_delay(error, attempt):
    value=error.headers.get('Retry-After') if isinstance(error,HTTPError) and error.headers else None
    if value:
        try:return max(1,int(value))
        except ValueError:
            try:return max(1,int((parsedate_to_datetime(value)-dt.datetime.now(dt.timezone.utc)).total_seconds()))
            except (ValueError,TypeError):pass
    return 60*attempt if isinstance(error,HTTPError) and error.code==429 else min(5*attempt,15)


def retryable(error):
    return not isinstance(error,(ValueError,HTTPError)) or isinstance(error,HTTPError) and error.code in (408,429,500,502,503,504)


def probe(url, fmt, rounds=2):
    checks = []
    for round_number in range(rounds):
        check = dict(round=round_number+1, startedAt=now(), url=safe_source_url(url))
        try:
            try:
                with request(url, 'HEAD') as response:
                    check['head'] = dict(status=response.status, finalUrl=safe_source_url(response.url), headers={k:response.headers[k] for k in ('Content-Length','Last-Modified','ETag','Content-Type') if k in response.headers})
            except (HTTPError, URLError, OSError) as e:
                check['headError'] = str(e)
            with request(url, headers={'Range':'bytes=0-4095'}) as response:
                prefix = response.read(4096)
                prefix_valid(prefix, fmt)
                if response.status == 206 and not response.headers.get('Content-Range','').startswith('bytes 0-'):
                    raise ValueError('Unexpected byte range response')
                check['get'] = dict(status=response.status, bytesRead=len(prefix), finalUrl=safe_source_url(response.url), range=response.headers.get('Content-Range'), prefixSha256=hashlib.sha256(prefix).hexdigest())
            check['status'] = 'PASSED'
        except (HTTPError, URLError, OSError, ValueError, http.client.HTTPException) as e:
            check.update(status='FAILED', error=str(e))
            last_error=e
        check['finishedAt'] = now()
        if check['status']=='FAILED':
            check['retryEvidence']=[]
            for retry in range(1,3):
                if not retryable(last_error):break
                delay=retry_delay(last_error,retry)
                check['retryEvidence'].append(dict(time=now(),error=str(last_error),waitSeconds=delay))
                print('[HTTP_RETRY] {} wait={}s {}'.format(safe_source_url(url),delay,last_error),flush=True)
                time.sleep(delay)
                try:
                    with request(url,headers={'Range':'bytes=0-4095'}) as response:
                        prefix=response.read(4096);prefix_valid(prefix,fmt)
                        check['retryEvidence'][-1].update(finishedAt=now(),status=response.status,bytesRead=len(prefix))
                        if response.status==206 and not response.headers.get('Content-Range','').startswith('bytes 0-'):raise ValueError('Unexpected retry byte range response')
                        check['get']=dict(status=response.status,bytesRead=len(prefix),finalUrl=safe_source_url(response.url),range=response.headers.get('Content-Range'),prefixSha256=hashlib.sha256(prefix).hexdigest())
                        check['status']='PASSED';break
                except (HTTPError,URLError,OSError,ValueError,http.client.HTTPException) as error:
                    last_error=error
                    check['error']=str(error)
            check['finishedAt']=now()
        checks.append(check)
        if round_number+1<rounds:time.sleep(15 if 'thegencc.org' in urlsplit(url).hostname else 1)
    return dict(url=safe_source_url(url), format=fmt, status='PASSED' if all(c['status']=='PASSED' for c in checks) else 'FAILED', rounds=checks)


def fetch(url, target, fmt='text', expected=None, expected_bytes=None):
    """Resume only when a strong validator permits it; never append an HTTP 200."""
    target = Path(target)
    partial = target.with_name(target.name + '.part')
    transfer = target.with_name(target.name + '.transfer.json')
    prior = read_json(transfer) if transfer.exists() else {}
    attempts = int(os.environ.get('COLLECTION_DOWNLOAD_ATTEMPTS', '3'))
    timeout = float(os.environ.get('COLLECTION_DOWNLOAD_TIMEOUT_SECONDS', '60'))
    if attempts < 1 or timeout <= 0:
        raise ValueError('Download attempts and timeout must be positive')
    for attempt in range(1, attempts + 1):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            validator = prior.get('validator')
            headers = {'Range':'bytes={}-'.format(offset),'If-Range':validator} if offset and validator and prior.get('url') == url else {}
            if offset and not headers:
                offset = 0
            print('[DOWNLOAD_ATTEMPT] {} attempt={}/{} offset={} timeout={}s'.format(
                safe_source_url(url),attempt,attempts,offset,timeout),flush=True)
            with request(url, headers=headers, timeout=timeout) as response:
                if response.status == 206:
                    match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range',''))
                    if not match or int(match.group(1)) != offset or not headers:
                        raise ValueError('Invalid resume response')
                    total = int(match.group(3))
                elif response.status == 200:
                    offset = 0
                    total = int(response.headers['Content-Length']) if response.headers.get('Content-Length') else None
                else:
                    raise ValueError('Unexpected HTTP status ' + str(response.status))
                etag = response.headers.get('ETag')
                validator = etag if etag and not etag.startswith('W/') else response.headers.get('Last-Modified')
                prior = dict(schema='sdfa-transfer/v1',url=url,validator=validator,etag=etag,lastModified=response.headers.get('Last-Modified'),contentLength=total,attempt=attempt,startedAt=now(),httpStatus=response.status,resourceTransferOnly=True,attemptHistory=prior.get('attemptHistory',[]))
                save(transfer, prior)
                next_progress = offset + 256*1024*1024
                with partial.open('ab' if offset else 'wb') as stream:
                    for block in iter(lambda: response.read(1024*1024), b''):
                        stream.write(block)
                        if stream.tell() >= next_progress:
                            print('[DOWNLOAD_PROGRESS] {} bytes={} total={}'.format(target.name,stream.tell(),total),flush=True)
                            next_progress = stream.tell() + 256*1024*1024
            size = partial.stat().st_size
            if total is not None and size != total:
                if size < total:
                    raise OSError('Incomplete HTTP body: {} < {}; retain validator for resume'.format(size,total))
                raise ValueError('HTTP byte count mismatch: {} != {}'.format(size,total))
            if expected_bytes is not None and size != expected_bytes:
                raise ValueError('Published byte count mismatch')
            with partial.open('rb') as stream:
                prefix_valid(stream.read(4096),fmt)
            checksum = hashes(partial, {}, 'all')
            if expected and any(checksum.get(k) != v.lower() for k,v in expected.items()):
                raise ValueError('Published checksum mismatch')
            os.replace(partial, target)
            stat=target.stat()
            checksum['fingerprint']=[stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns]
            prior.update(status='SUCCEEDED',finishedAt=now(),bytes=size,hashes=checksum)
            save(transfer,prior)
            return dict(path=str(target.resolve()),bytes=size,md5=checksum['md5'],sha256=checksum['sha256'],
                hashes=checksum,http=prior,officialChecksumStatus='MATCH' if expected else 'NOT_PUBLISHED_OR_NOT_PINNED')
        except (HTTPError, URLError, OSError, ValueError, http.client.HTTPException) as e:
            delay=retry_delay(e,attempt)
            prior.setdefault('attemptHistory',[]).append(dict(attempt=attempt,time=now(),error=str(e),httpStatus=e.code if isinstance(e,HTTPError) else None,retryAfterSeconds=delay if attempt<attempts else None))
            # Never resume a bad complete body/checksum into itself.
            if isinstance(e, ValueError):
                prior['validator'] = None
            prior['lastError'] = str(e); prior['status']='FAILED'; save(transfer,prior)
            if attempt == attempts:
                raise
            if isinstance(e,HTTPError) and e.code not in (408,429,500,502,503,504):raise
            print('[DOWNLOAD_RETRY] {} wait={}s {}'.format(safe_source_url(url),delay,e),flush=True)
            time.sleep(delay)


def seed_download_partial(row, directory, stage):
    """Copy a matching incomplete transfer into a new attempt; preserve old evidence."""
    for previous in sorted((directory/'downloads').iterdir(), reverse=True):
        if previous == stage or not (previous/'plan.json').is_file():
            continue
        plan = read_json(previous/'plan.json')
        if plan.get('key') != row['key'] or plan.get('url') != row['url']:
            continue
        partial = previous/(row['filename']+'.part')
        transfer = previous/(row['filename']+'.transfer.json')
        if not partial.is_file() or not transfer.is_file():
            continue
        evidence = read_json(transfer)
        if evidence.get('url') != row['url'] or not evidence.get('validator'):
            continue
        size = partial.stat().st_size
        total = evidence.get('contentLength')
        if not size or total is None or size >= total:
            continue
        shutil.copy2(partial,stage/partial.name)
        shutil.copy2(transfer,stage/transfer.name)
        save(stage/'resumed-from.json',dict(sourceAttempt=str(previous),copiedBytes=size,
             url=row['url'],validator=evidence['validator'],createdAt=now()))
        print('[RESUME_SEEDED]',row['key'],'bytes='+str(size),flush=True)
        return


def resource_dir(root, row):
    name = row['id'] + ('--' + row['variant'] if row.get('variant') else '')
    return Path(root) / 'managed' / name / row['assembly'] / row['release']


def new_id():
    return dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]


def checksum_md5(text, basename):
    matches=set()
    for line in text.splitlines():
        match=re.fullmatch(r'\s*([0-9a-fA-F]{32})\s+[* ]?(.+?)\s*',line)
        if match and Path(match.group(2)).name==basename:
            matches.add(match.group(1).lower())
    if len(matches)!=1:raise ValueError('Official checksum missing or conflicting for exact source basename: '+basename)
    return matches.pop()


def resolved_source(row, directory):
    if not (directory/'latest-download.json').is_file():
        raise ValueError('No successful download for '+row['key']+'; retry download first (previous failure logs retained)')
    value = read_json(directory/'latest-download.json')
    manifest = read_json(Path(value['manifest']))
    if manifest.get('resourceId') != row['id'] or manifest.get('assembly') != row['assembly'] or manifest.get('release') != row['release']:
        raise ValueError('Source identity does not match collection plan')
    source = Path(manifest['source']['path'])
    checksum = hashes(source,{},'all')
    if checksum.get('status') != 'COMPUTED' or checksum['sha256'] != manifest['source']['sha256']:
        raise ValueError('Downloaded/adopted source changed; refusing build')
    overlay=directory/'latest-dependencies.json'
    if overlay.exists():
        supplement=read_json(Path(read_json(overlay)['manifest']))
        if supplement.get('sourceSha256')==checksum['sha256']:
            manifest=dict(manifest,dependencies={**manifest.get('dependencies',{}),**supplement['dependencies']},dependencyManifest=str(Path(read_json(overlay)['manifest'])))
    return source, manifest


def dependency_requirements(row):
    result={}
    if row['assembly'] in ('GRCh37','GRCh38','CHM13'):
        ucsc={'GRCh37':'hg19','GRCh38':'hg38','CHM13':'hs1'}[row['assembly']]
        result['chrom.sizes']=('https://hgdownload.soe.ucsc.edu/goldenpath/{0}/bigZips/{0}.chrom.sizes'.format(ucsc),'text')
    if row['assembly'] in ('GRCh37','GRCh38'):
        accession='GCF_000001405.25_GRCh37.p13' if row['assembly']=='GRCh37' else 'GCF_000001405.40_GRCh38.p14'
        result['assembly-report.txt']=('https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/{0}/{0}_assembly_report.txt'.format(accession),'text')
    if (row['id']=='gap' and row['assembly']=='GRCh37') or (row['adapter'] in ('ucsc_rmsk','ucsc_simple') and row['assembly'] in ('GRCh37','GRCh38')):
        ucsc='hg19' if row['assembly']=='GRCh37' else 'hg38'
        result['chromInfo.txt.gz']=('https://hgdownload.soe.ucsc.edu/goldenpath/'+ucsc+'/database/chromInfo.txt.gz','gzip')
    return result


def local_asset(asset_dir, row, name, target):
    asset_dir=Path(asset_dir).resolve()
    catalog=read_json(asset_dir/'assets.json')
    key=row['assembly']+'/'+name
    item=catalog['files'][key]
    path=(asset_dir/item['file']).resolve()
    if not path.is_relative_to(asset_dir) or not path.is_file():raise ValueError('Invalid offline asset path')
    digest=hashes(path,{},'all')
    if digest.get('sha256')!=item['sha256'] or digest.get('md5')!=item['md5'] or path.stat().st_size!=item['bytes']:
        raise ValueError('Offline asset checksum mismatch: '+key)
    shutil.copyfile(path,target)
    digest=hashes(target,{},'all')
    return dict(path=str(target.resolve()),bytes=target.stat().st_size,md5=digest['md5'],sha256=digest['sha256'],hashes=digest,sourceUrl=item['sourceUrl'],offlineAssetManifest=str(asset_dir/'assets.json'),acquisition='verified-offline-copy-not-server-network-download')


def prepare_worker(row, directory, stage, asset_dir=None):
    directory,stage=Path(directory),Path(stage)
    source,manifest=resolved_source(row,directory)
    dependencies={}
    for name,(url,fmt) in dependency_requirements(row).items():
        existing=manifest.get('dependencies',{}).get(name)
        if existing and Path(existing['path']).is_file() and hashes(Path(existing['path']),{},'all').get('sha256')==existing['sha256']:
            dependencies[name]=existing;continue
        item=local_asset(asset_dir,row,name,stage/name) if asset_dir else fetch(url,stage/name,fmt)
        item['sourceUrl']=url;dependencies[name]=item
    save(stage/'manifest.json',dict(schema='sdfa-resource-dependencies/v1',resourceId=row['id'],assembly=row['assembly'],release=row['release'],sourceSha256=manifest['source']['sha256'],dependencies=dependencies,files={n:v for n,v in dependencies.items() if Path(v['path']).parent==stage},preparedAt=now(),networkUsed=not bool(asset_dir)))


def offline_worker(row, stage, asset_dir):
    stage=Path(stage)
    if row['id']!='encode_blacklist':raise ValueError('Offline source import is supported only for the packaged blacklist v2 source')
    source=local_asset(asset_dir,row,row['filename'],stage/row['filename'])
    dependencies={name:local_asset(asset_dir,row,name,stage/name) for name in dependency_requirements(row)}
    with (stage/row['filename']).open('rb') as stream:prefix_valid(stream.read(4096),row['format'])
    save(stage/'manifest.json',dict(schema='sdfa-downloaded-resource/v1',resourceId=row['id'],assembly=row['assembly'],release=row['release'],sourceUrl=row['url'],licenseStatus=row['license'],coordinateSystem=row['coordinates'],source=source,dependencies=dependencies,files={row['filename']:source,**dependencies},importedAt=now(),downloadedAt=None,completion='OFFLINE_SOURCE_HASH_VERIFIED_NO_SERVER_NETWORK_DOWNLOAD',plan=row))


def download_worker(row, attempt_dir):
    attempt_dir = Path(attempt_dir)
    audit = probe(row['url'],row['format'],2)
    save(attempt_dir/'links.json',audit)
    if audit['status'] != 'PASSED':
        reasons='; '.join('round {}: {}'.format(c['round'],c.get('error','unknown error')) for c in audit['rounds'] if c['status']!='PASSED')
        raise ValueError('Repeated source link checks failed: '+reasons+'; evidence: '+str(attempt_dir/'links.json'))
    expected = {k:row[k] for k in ('md5','sha256') if row.get(k)}
    dependencies = {}
    if row.get('checksumUrl'):
        path = attempt_dir/'official-checksum.txt'
        dependencies[path.name]=fetch(row['checksumUrl'],path)
        text = path.read_text()
        expected['md5'] = checksum_md5(text,row['filename'])
    if urlsplit(row['url']).hostname=='thegencc.org':
        print('[SOURCE_COOLDOWN] GenCC: wait 15s between probes and full download',flush=True)
        time.sleep(15)
    target = attempt_dir/row['filename']
    source = fetch(row['url'],target,row['format'],expected,row.get('expectedBytes'))
    # Download and repair use the same requirements. Conversion never fetches them.
    for name,(url,fmt) in dependency_requirements(row).items():
        dependencies[name]=fetch(url,attempt_dir/name,fmt)
    if expected and 'official-checksum.txt' in dependencies:
        source['officialChecksumSource']=row.get('checksumUrl')
    manifest = dict(schema='sdfa-downloaded-resource/v1',resourceId=row['id'],assembly=row['assembly'],
        release=row['release'],sourceUrl=row['url'],sourcePublishedAt=row.get('publishedAt'),
        downloadedAt=now(),coordinateSystem=row['coordinates'],licenseStatus=row['license'],
        projection=row.get('projection','provider-original'),source=source,
        dependencies=dependencies,files={target.name:source,**dependencies},plan=row,
        completion='HTTP_BYTES_HASHED_FORMAT_PREFIX_CHECKED_NOT_FULL_PARSE')
    save(attempt_dir/'manifest.json',manifest)
    print('[DOWNLOADED]',target,source['bytes'],flush=True)


def recorded(row, directory, run_dir, kind, command, inputs=(), outputs=(), metrics=None):
    cmd=[sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(run_dir/'operations'),
        '--resource-id',row['id'],'--assembly',row['assembly'],'--kind',kind,'--release',row['release'],
        '--source-url',row['url'],'--license-status',row['license'],'--coordinates',row['coordinates'],
        '--script',str(HERE/'collection_pipeline.py')]
    for source in inputs:cmd+=['--input',str(source)]
    for output in outputs:cmd+=['--output',str(output)]
    if kind=='convert':
        cmd+=['--java',os.environ.get('JAVA_BIN','java'),'--heap',os.environ.get('COLLECTION_HEAP','4g'),
              '--threads',os.environ.get('COLLECTION_THREADS','2'),'--sort-memory',os.environ.get('COLLECTION_SORT_MEMORY','2G')]
    if metrics:cmd+=['--metrics',str(metrics)]
    code=subprocess.call(cmd+['--']+command)
    return code


def normalize(row, source, stage, dictionary, report=None):
    from collection_normalize import normalize as normalize_source
    return normalize_source(row,source,stage,dictionary,report)


def compile_runtime(stage, jar):
    javac=os.environ.get('JAVAC_BIN','javac')
    classes=stage/'classes';classes.mkdir()
    sources=['SortedIntervalEccBuilder.java','AddEccRangeOptions.java','VerifyResourceEcc.java',
             'InventoryEccInfo.java','LookupEccBuilder.java','ConservationEccBuilder.java','EccCoordinateIndex.java',
             'AuditResourceEcc.java','EccSortIntervals.java','RepairConservationBlocks.java']
    source_root=HERE if (HERE/'SortedIntervalEccBuilder.java').exists() else HERE.parent/'annotation'
    source_paths=[str(HERE/name if (HERE/name).exists() else
        HERE.parent/'annotation/runtime-src'/name if name in ('EccCoordinateIndex.java','RepairConservationBlocks.java') else source_root/name) for name in sources]
    subprocess.run([javac,'-cp',str(jar),'-d',str(classes)]+source_paths,check=True)
    return str(classes)+os.pathsep+str(jar)


def convert_worker(row, directory, stage):
    directory,stage=Path(directory),Path(stage)
    source,source_manifest=resolved_source(row,directory)
    if row['coordinates'].startswith('pending'):
        raise ValueError('Source coordinate definition is unresolved; no ECC publication permitted')
    missing=[name for name in dependency_requirements(row) if name not in source_manifest.get('dependencies',{})]
    if missing:raise ValueError('Offline conversion missing dependencies: '+','.join(missing)+'; run collection_pipeline.py prepare-dependencies on the network node first')
    jar=Path(os.environ.get('ECC_JAR',str(Path(os.environ.get('RESOURCE_ROOT','/srv/svlink/resources'))/'runtime/ecc-alpha-5.1.jar'))).resolve()
    if not jar.is_file():raise ValueError('ECC_JAR missing: '+str(jar))
    cp=compile_runtime(stage,jar)
    java=os.environ.get('JAVA_BIN','java');heap=os.environ.get('COLLECTION_HEAP','4g')
    def run(name,*args,**kwargs):
        subprocess.run([java,'-Xmx'+heap,'-cp',cp,name]+[str(a) for a in args],check=True,**kwargs)
    work=stage/'work.building';work.mkdir()
    destination=work/'resource.ecc'
    deps=source_manifest.get('dependencies',{})
    dictionary=Path(deps['chrom.sizes']['path']) if 'chrom.sizes' in deps else None
    for dependency in deps.values():
        p=Path(dependency['path']);actual=hashes(p,{},'all')
        if actual.get('sha256')!=dependency['sha256']:raise ValueError('Dependency changed: '+str(p))
    dictionary_update=None
    score_file=None
    if row['adapter']=='bigwig':
        tool=os.environ.get('BIGWIGTOBEDGRAPH_BIN','bigWigToBedGraph')
        info=os.environ.get('BIGWIGINFO_BIN','bigWigInfo')
        with (stage/'bigWigInfo.txt').open('w') as out:subprocess.run([info,str(source)],stdout=out,check=True)
        command=[os.environ.get('SORT_BIN','sort'),'-S',os.environ.get('COLLECTION_SORT_MEMORY','2G'),'-T',str(stage),'-t','\t','-k1,1n','-k2,2','-k3,3n','-k4,4n']
        if sys.platform.startswith('linux'):command+=['--parallel='+os.environ.get('COLLECTION_THREADS','2')]
        commands=[[tool,str(source),'/dev/stdout'],[java,'-Xmx256m','-cp',cp,'ConservationEccBuilder','normalize'],command,
            [java,'-Xmx'+heap,'-cp',cp,'ConservationEccBuilder','write',str(destination),row['id'],row['release'],row['assembly']]]
        processes=[]
        try:
            previous=None
            for index,cmd in enumerate(commands):
                process=subprocess.Popen(cmd,stdin=previous,stdout=subprocess.PIPE if index<len(commands)-1 else None,env=dict(os.environ,LC_ALL='C'))
                if previous is not None:previous.close()
                previous=process.stdout;processes.append(process)
            codes=[p.wait() for p in reversed(processes)]
            if any(codes):raise ValueError('Score pipeline failed (downstream-to-upstream exit codes): '+str(codes))
        finally:
            for p in processes:
                if p.poll() is None:p.terminate()
            for p in processes:p.wait()
        run('VerifyResourceEcc',destination,row['assembly'])
        stats=read_json(Path(str(destination)+'.stats.json'))
        match=re.search(r'^basesCovered:\s*([\d,]+)',(stage/'bigWigInfo.txt').read_text(),re.M)
        if not match or int(match.group(1).replace(',',''))!=stats['coveredBases']:
            raise ValueError('bigWig/ECC covered-base count mismatch')
        metrics=dict(stats,inputRecords=stats['records'],droppedRecords=0,fieldCount=5,groupCount=1,
            maxAttributesPerRecord=1,validationStatus='source-coverage-full-order-count-range-options-and-boundary-seek-passed',
            sortOrder='natural-primary-rank,contig,start,end; same convention as legacy conservation reader')
    else:
        from collection_normalize import normalize as normalize_source
        metrics=normalize_source(row,source,stage,dictionary,deps.get('assembly-report.txt',{}).get('path'),(deps.get('chromInfo.txt.gz') or dictionary_update or {}).get('path'))
    normalized=stage/'normalized.tsv'
    if row['adapter']=='lookup_tsv':
        with normalized.open('rb') as inp:run('LookupEccBuilder','build',destination,row['id'],row['release'],stdin=inp)
        run('LookupEccBuilder','verify',destination,metrics['records'])
        metrics.update(fieldCount=3,groupCount=2,validationStatus='lookup-full-read-count-and-boundary-seek-passed')
    elif row['adapter']!='bigwig':
        sorted_path=stage/'sorted.tsv'
        command=[os.environ.get('SORT_BIN','sort'),'-S',os.environ.get('COLLECTION_SORT_MEMORY','2G'),'-T',str(stage),
            '-t','\t','-k1,1n','-k2,2','-k3,3n','-k4,4n','-k5,5']
        if sys.platform.startswith('linux'):command+=['--parallel='+os.environ.get('COLLECTION_THREADS','2')]
        with normalized.open('rb') as inp, sorted_path.open('wb') as out:
            subprocess.run(command,stdin=inp,stdout=out,check=True,env=dict(os.environ,LC_ALL='C'))
        unindexed=stage/'unindexed.ecc'
        with sorted_path.open('rb') as inp:run('SortedIntervalEccBuilder',unindexed,row['id'],row['release'],row['assembly'],stdin=inp)
        run('AddEccRangeOptions',unindexed,destination,65536)
        run('VerifyResourceEcc',destination,row['assembly'],metrics['records'])
        metrics.update(fieldCount=6,groupCount=1,validationStatus='full-order-count-range-options-and-boundary-seek-passed')
    if row['adapter']!='lookup_tsv':
        # Global external ordering keeps even billion-row resources within a bounded ECCSorter batch.
        sorted_ecc=work/'eccsorted.ecc'
        batch_records=int(os.environ.get('COLLECTION_ECCSORT_CHUNK_RECORDS','250000'))
        run('EccSortIntervals',destination,sorted_ecc,os.environ.get('COLLECTION_THREADS','2'),batch_records)
        os.replace(sorted_ecc,destination)
        if row['adapter']=='bigwig':
            # ECCSort drops the old block Options; validate the sidecar and rebind it to sorted rows.
            rebound=work/'score-blocks.ecc'
            run('edu.sysu.pmglab.sdfa.command.RepairConservationBlocks',destination,rebound)
            os.replace(rebound,destination)
            os.replace(Path(str(rebound)+'.ranges.tsv'),Path(str(destination)+'.ranges.tsv'))
        metrics['eccSort']=dict(implementation='ECCSorter',maxBatchRecords=batch_records,
            order='contig_rank,contig,start,end,source_record_id-if-present',
            validation='global-input-order; each-batch-count; global-output-order-and-count')
        # Build indexes before final hashes, so successful managed manifests remain valid.
        indexed=work/'indexed.ecc'
        index_main='edu.sysu.pmglab.sdfa.command.EccCoordinateIndex'
        step=int(os.environ.get('COLLECTION_INDEX_STEP_BP','1000000'))
        run(index_main,'build',destination,indexed,step)
        run(index_main,'verify',destination,indexed)
        os.replace(indexed,destination)
        metrics['coordinateIndex']=dict(stepBp=step,options=['Contig_Start_Index','Contig_End_Index','RESOURCE_RECORD_RANGES'],validation='full-coordinate-scan-and-identical-compressed-payload')
    # Verify source fingerprint/hash again after conversion; never publish a moving input.
    resolved_source(row,directory)
    metrics['measurementDefinitions']=dict(maxAttributesPerRecord='Number of preserved top-level source/context attributes in the richest emitted record; nested originalRecord/sourceColumns not counted as separate attributes.',
        fieldCount='ECC schema fields, not original annotation attributes',groupCount='ECC field groups')
    published=stage/'resource.ecc'
    for p,target in [(destination,published),(Path(str(destination)+'.ranges.tsv'),Path(str(published)+'.ranges.tsv')),
                     (Path(str(destination)+'.stats.json'),Path(str(published)+'.stats.json'))]:
        if p.exists():os.replace(p,target)
    work.rmdir()
    destination=published
    save(stage/'metrics.json',metrics)
    outputs={}
    for p in (destination,Path(str(destination)+'.ranges.tsv'),stage/'metrics.json'):
        if p.exists():
            digest=hashes(p,{},'all');outputs[p.name]=dict(path=str(p),bytes=p.stat().st_size,md5=digest['md5'],sha256=digest['sha256'],hashes=digest)
    runtime_hash=hashes(jar,{},'all')
    tool_versions={}
    for name,command in [('java',[java,'-version']),('javac',[os.environ.get('JAVAC_BIN','javac'),'-version']),('sort',[os.environ.get('SORT_BIN','sort'),'--version'])]:
        result=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
        tool_versions[name]=result.stdout.decode('utf-8','replace')[:3000]
    script_hashes={p.name:hashes(p,{},'all')['sha256'] for p in HERE.glob('*.py')}
    for name in ['SortedIntervalEccBuilder.java','AddEccRangeOptions.java','VerifyResourceEcc.java','ConservationEccBuilder.java','LookupEccBuilder.java','EccCoordinateIndex.java','RepairConservationBlocks.java','AuditResourceEcc.java','EccSortIntervals.java']:
        p=HERE/name if (HERE/name).exists() else HERE.parent/'annotation/runtime-src'/name if name in ('EccCoordinateIndex.java','RepairConservationBlocks.java') else HERE.parent/'annotation'/name
        script_hashes[name]=hashes(p,{},'all')['sha256']
    manifest=dict(schema='sdfa-resource-build/v1',resourceId=row['id'],assembly=row['assembly'],release=row['release'],
        source=source_manifest['source'],sourceManifest=str(Path(source_manifest['source']['path']).parent/'manifest.json'),
        sourceUrl=row['url'],licenseStatus=row['license'],coordinateSystem='not-applicable' if row['adapter']=='lookup_tsv' else '1-based-inclusive',
        recordIndexConvention='0-based-inclusive',sortOrder=metrics.get('sortOrder','source-occurrence' if row['adapter']=='lookup_tsv' else 'dictionary-rank,contig,start,end,source-identity'),
        fieldLayout='lookup Identity(key,source_row)+Source(attributes)' if row['adapter']=='lookup_tsv' else 'contig,contig_rank,start,end,source_record_id,attributes; exact source attributes in JSON',
        stats=metrics,records=metrics['records'],files=outputs,generatedAt=now(),dependencies=deps,dependencyManifest=source_manifest.get('dependencyManifest'),networkUsed=False,runtime=dict(path=str(jar),sha256=runtime_hash['sha256'],md5=runtime_hash['md5'],bytes=jar.stat().st_size),
        toolVersions=tool_versions,scriptSha256=script_hashes,javaHeap=heap,threads=os.environ.get('COLLECTION_THREADS','2'),sortMemory=os.environ.get('COLLECTION_SORT_MEMORY','2G'),
        publication='ECC validation passed; private resource only; public deployment not enabled')
    save(stage/'manifest.json',manifest)
    # Keep failed intermediates, remove only our known successful temporary products.
    for p in (normalized,stage/'sorted.tsv',stage/'unindexed.ecc',score_file):
        if p and p.exists():p.unlink()
    print('[ECC_PUBLISHED]',destination,metrics['records'],flush=True)


def worker(args):
    row=read_json(args.row)
    if args.action=='worker-download':download_worker(row,args.directory)
    elif args.action=='worker-prepare':prepare_worker(row,args.resource_directory,args.directory,args.asset_dir)
    elif args.action=='worker-offline':offline_worker(row,args.directory,args.asset_dir)
    else:convert_worker(row,args.resource_directory,args.directory)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['download','convert','prepare-dependencies','import-offline','check-links','adopt','worker-download','worker-convert','worker-prepare','worker-offline'])
    parser.add_argument('--asset-dir',type=Path,help='Verified offline files directory; default packaged recovery-assets')
    parser.add_argument('--root',type=Path,default=Path(os.environ.get('RESOURCE_ROOT','/srv/svlink/resources')))
    parser.add_argument('--manifest',type=Path,default=HERE/'collection-manifest.json')
    parser.add_argument('--only',help='Comma-separated resource IDs or exact id@assembly@variant keys')
    parser.add_argument('--assemblies',default='GRCh37,GRCh38,Independent')
    parser.add_argument('--profiles',default='core',help='core,genes,population,context,regulatory,scores or all')
    parser.add_argument('--downloaded-only',action='store_true',help='Convert only selected resources with a successful download pointer and resolved coordinates; report others as not ready')
    parser.add_argument('--run',action='store_true',help='Execute; without this option print the plan only')
    parser.add_argument('--plan',action='store_true',help='Explicit plan-only mode')
    parser.add_argument('--redownload',action='store_true',help='New download attempt even if a successful previous source exists')
    parser.add_argument('--resume-failed-downloads',action='store_true',help='Copy a validated incomplete HTTP transfer into the new download attempt')
    parser.add_argument('--rebuild',action='store_true',help='New ECC build even if a previous validated build exists')
    parser.add_argument('--existing',type=Path,help='adopt one existing raw file without moving or modifying it')
    parser.add_argument('--dictionary',type=Path,help='adopt: explicit chrom.sizes dependency for genomic data')
    parser.add_argument('--assembly-report',type=Path,help='adopt: explicit RefSeq contig alias report')
    parser.add_argument('--coordinate-confirmations',type=Path,help='JSON keyed by exact entry key, with coordinates and evidence')
    parser.add_argument('--allow-pending-coordinates',action='store_true',help='Download only; does not permit conversion with unresolved coordinates')
    parser.add_argument('--refresh-inventory',action='store_true')
    parser.add_argument('--row',type=Path);parser.add_argument('--directory',type=Path);parser.add_argument('--resource-directory',type=Path)
    args=parser.parse_args()
    if args.run and args.plan:parser.error('Choose --run or --plan, not both')
    if (args.action=='convert' and args.run) or args.action=='worker-convert':
        from assembly_runtime import require_compute_host
        require_compute_host()
    if args.downloaded_only and args.action!='convert':parser.error('--downloaded-only is only valid for convert')
    if args.resume_failed_downloads and args.action!='download':parser.error('--resume-failed-downloads is only valid for download')
    if args.action.startswith('worker-'):
        worker(args);return
    args.root=args.root.resolve()
    os.environ['RESOURCE_ROOT']=str(args.root)
    selected=entries(args.manifest)
    if args.coordinate_confirmations:
        confirmations=read_json(args.coordinate_confirmations)
        for row in selected:
            if row['key'] in confirmations:
                confirmation=confirmations[row['key']]
                if confirmation.get('coordinates') not in ('0-based-half-open','1-based-inclusive') or not confirmation.get('evidence'):
                    raise ValueError('Coordinate confirmation requires coordinates and evidence')
                row['coordinates']=confirmation['coordinates'];row['coordinateConfirmation']=confirmation
    only=set(args.only.split(',')) if args.only else None
    profiles=set(args.profiles.split(','));assemblies=set(args.assemblies.split(','))
    selected=[r for r in selected if r['assembly'] in assemblies and (only is not None and (r['id'] in only or r['key'] in only) or only is None and ('all' in profiles or r['profile'] in profiles))]
    if only and any(not any(r['id']==key or r['key']==key for r in selected) for key in only):parser.error('Unknown or assembly-excluded --only key')
    if args.action=='adopt' and (len(selected)!=1 or not args.existing):parser.error('adopt needs exactly one entry and --existing FILE')
    if not selected:parser.error('No matching manifest entries')
    batch_plan=None
    if args.downloaded_only:
        ready=[];not_ready=[]
        for row in selected:
            directory=resource_dir(args.root,row)
            reason=None
            if not (directory/'latest-download.json').is_file():reason='NO_SUCCESSFUL_DOWNLOAD'
            elif row['coordinates'].startswith('pending'):reason='COORDINATES_UNRESOLVED'
            if reason:
                not_ready.append(dict(key=row['key'],reason=reason))
                print('[NOT_READY]',row['key'],reason,flush=True)
            else:ready.append(row)
        batch_plan=dict(schema='sdfa-conversion-batch/v1',runId=new_id(),startedAt=now(),status='PLANNED',
            selectedCount=len(selected),readyCount=len(ready),notReady=not_ready,rebuild=args.rebuild,
            scope='Configured managed resources with successful download pointers, not arbitrary files under releases/',results=[])
        selected=ready
        print('[BATCH_PLAN] ready={} not_ready={} rebuild={}'.format(len(ready),len(not_ready),args.rebuild),flush=True)
    def batch_result(row,status,error=None):
        if batch_plan is not None:
            batch_plan['results'].append(dict(key=row['key'],status=status,error=error,observedAt=now()))
            save(args.root/'management/conversion-batches'/(batch_plan['runId']+'.json'),batch_plan)
    for row in selected:print('[PLAN]',row['key'],row['release'],row['adapter'],row['url'],flush=True)
    if not args.run:
        print('Plan only. Add --run to execute. No file download/conversion started.');return
    if batch_plan is not None:
        batch_plan['status']='RUNNING'
        save(args.root/'management/conversion-batches'/(batch_plan['runId']+'.json'),batch_plan)
    failures=0
    for row in selected:
        directory=resource_dir(args.root,row);directory.mkdir(parents=True,exist_ok=True)
        save(directory/'resource-plan.json',dict(schema='sdfa-resource-local-plan/v1',resourceId=row['id'],assembly=row['assembly'],release=row['release'],sourceUrl=row['url'],plan=row))
        try:
            with (directory/'.operation.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if args.action=='convert' and not (directory/'latest-download.json').is_file():
                    state=dict(schema='sdfa-resource-operation/v1',resourceId=row['id'],assembly=row['assembly'],kind='convert',status='SKIPPED_MISSING_DOWNLOAD',runId=new_id(),startedAt=now(),finishedAt=now(),error='No successful latest-download.json; download retry required')
                    save(directory/'prerequisites'/(state['runId']+'.json'),state)
                    failures+=1;print('[SKIPPED_MISSING_DOWNLOAD]',row['key'],'retry this resource download first',flush=True);continue
                if args.action=='check-links':
                    if row.get('blockedReason'):raise ValueError(row['blockedReason'])
                    audit=probe(row['url'],row['format'],2)
                    save(directory/'link-checks'/ (new_id()+'.json'),audit)
                    if audit['status']!='PASSED':raise ValueError('Repeated link probe failed')
                    print('[LINKS_PASSED]',row['key'],flush=True);continue
                if args.action in ('prepare-dependencies','import-offline'):
                    if args.action=='import-offline' and (directory/'latest-download.json').exists() and not args.redownload:
                        resolved_source(row,directory);print('[SKIPPED_EXISTING]',row['key'],flush=True);continue
                    attempt=directory/('dependency-runs' if args.action=='prepare-dependencies' else 'downloads')/new_id();attempt.mkdir(parents=True)
                    row_path=attempt/'plan.json';save(row_path,row)
                    asset_dir=args.asset_dir or (HERE/'recovery-assets' if args.action=='import-offline' else None)
                    command=[sys.executable,str(Path(__file__).resolve()),'worker-prepare' if args.action=='prepare-dependencies' else 'worker-offline','--row',str(row_path),'--directory',str(attempt),'--resource-directory',str(directory)]
                    if asset_dir:command+=['--asset-dir',str(asset_dir.resolve())]
                    code=recorded(row,directory,attempt,'download',command,outputs=[attempt/'manifest.json'])
                    if code:raise ValueError('Dependency/import operation failed; inspect '+str(attempt/'operations'))
                    pointer=directory/('latest-dependencies.json' if args.action=='prepare-dependencies' else 'latest-download.json')
                    save(pointer,dict(manifest=str(attempt/'manifest.json'),updatedAt=now()))
                    print('[DEPENDENCIES_READY]' if args.action=='prepare-dependencies' else '[OFFLINE_IMPORTED]',row['key'],flush=True);continue
                pointer=directory/('latest-build.json' if args.action=='convert' else 'latest-download.json')
                force=args.rebuild if args.action=='convert' else args.redownload
                if args.action=='download' and row.get('blockedReason'):raise ValueError(row['blockedReason'])
                if pointer.exists() and not force:
                    source,source_manifest=resolved_source(row,directory)
                    if args.action=='convert':
                        previous=read_json(Path(read_json(pointer)['manifest']))
                        if previous['source']['sha256']!=source_manifest['source']['sha256']:
                            raise ValueError('Source changed since last build; use --rebuild')
                        for filename,item in previous['files'].items():
                            p=Path(item['path']);digest=hashes(p,{},'all')
                            if digest.get('sha256')!=item['sha256']:raise ValueError('Previous build changed/missing; use --rebuild: '+str(p))
                    batch_result(row,'SKIPPED_EXISTING')
                    print('[SKIPPED_EXISTING]',row['key'],'use --rebuild or --redownload for a fresh run',flush=True);continue
                if row['coordinates'].startswith('pending') and not (args.action=='download' and args.allow_pending_coordinates):
                    raise ValueError('Coordinate definition pending; download-only requires --allow-pending-coordinates')
                attempt=directory/('builds' if args.action=='convert' else 'downloads')/new_id();attempt.mkdir(parents=True)
                if args.action=='download' and args.resume_failed_downloads:
                    seed_download_partial(row,directory,attempt)
                row_path=attempt/'plan.json';save(row_path,row)
                if args.action=='adopt':
                    source=args.existing.resolve();digest=hashes(source,{},'all')
                    if digest.get('status')!='COMPUTED':raise ValueError('Unstable existing source')
                    dependencies={}
                    if row['assembly']!='Independent':
                        if not args.dictionary:raise ValueError('Adopting genomic data needs --dictionary chrom.sizes (explicit assembly)')
                        dep=args.dictionary.resolve();h=hashes(dep,{},'all')
                        dependencies['chrom.sizes']=dict(path=str(dep),bytes=dep.stat().st_size,md5=h.get('md5'),sha256=h.get('sha256'))
                    if args.assembly_report:
                        dep=args.assembly_report.resolve();h=hashes(dep,{},'all');dependencies['assembly-report.txt']=dict(path=str(dep),bytes=dep.stat().st_size,md5=h.get('md5'),sha256=h.get('sha256'))
                    manifest=dict(schema='sdfa-downloaded-resource/v1',resourceId=row['id'],assembly=row['assembly'],release=row['release'],
                        sourceUrl=row['url'],licenseStatus=row['license'],coordinateSystem=row['coordinates'],
                        source=dict(path=str(source),bytes=source.stat().st_size,md5=digest['md5'],sha256=digest['sha256'],hashes=digest),
                        dependencies=dependencies,plan=row,adoptedAt=now(),downloadedAt=None,completion='ADOPTED_EXISTING_DOWNLOAD_TIME_AND_COST_UNKNOWN')
                    save(attempt/'manifest.json',manifest)
                    save(pointer,dict(manifest=str(attempt/'manifest.json'),updatedAt=now()))
                    print('[ADOPTED]',source,'historical metrics remain unknown',flush=True)
                else:
                    command=[sys.executable,str(Path(__file__).resolve()),'worker-'+args.action,'--row',str(row_path),'--directory',str(attempt),'--resource-directory',str(directory)]
                    inputs=[]
                    if args.action=='convert':inputs=[resolved_source(row,directory)[0]]
                    output=attempt/('resource.ecc' if args.action=='convert' else row['filename'])
                    code=recorded(row,directory,attempt,'convert' if args.action=='convert' else 'download',command,inputs,[output],attempt/'metrics.json' if args.action=='convert' else None)
                    if code:
                        logs=sorted((attempt/'operations').glob('*.log'))
                        summary=''
                        if logs:
                            with logs[-1].open('rb') as stream:
                                stream.seek(max(0,logs[-1].stat().st_size-8192));lines=stream.read().decode('utf-8','replace').splitlines()
                            summary=next((line for line in reversed(lines) if line.strip()),'')
                        raise ValueError('Operation exit '+str(code)+': '+summary+'; retained log: '+str(attempt/'operations'))
                    save(pointer,dict(manifest=str(attempt/'manifest.json'),updatedAt=now()))
                    batch_result(row,'SUCCEEDED')
        except (OSError,ValueError,subprocess.CalledProcessError) as e:
            batch_result(row,'FAILED',str(e))
            failures+=1;print('[FAILED]',row['key'],str(e),file=sys.stderr,flush=True)
        finally:
            if args.refresh_inventory:
                try:scan([args.root],HERE/'resource-plan.tsv',args.root/'management/report')
                except (OSError,ValueError) as e:print('[INVENTORY_WARNING]',e,file=sys.stderr)
    if batch_plan is not None:
        batch_plan.update(status='COMPLETED_WITH_ERRORS' if failures else 'COMPLETED',finishedAt=now(),failureCount=failures)
        target=args.root/'management/conversion-batches'/(batch_plan['runId']+'.json')
        save(target,batch_plan)
        print('[BATCH_FINISHED] ready={} processed={} failed={} not_ready={} summary={}'.format(batch_plan['readyCount'],len(batch_plan['results']),failures,len(batch_plan['notReady']),target),flush=True)
    raise SystemExit(1 if failures else 0)


if __name__=='__main__':
    main()
