# Direct script invocation from the Java bridge also works.
if __package__ in (None, ''):
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    __package__='svlink_local'
import argparse
import json
import os
import sys
from pathlib import Path
from .common import read_json
from .registry import Registry


def main(argv=None):
    parser=argparse.ArgumentParser(prog='svlink-local',description='Private local SV resource registry (FAM/PED/dbNSFP excluded)')
    parser.add_argument('--repo',default=os.environ.get('SVLINK_LOCAL_REPOSITORY',str(Path.home()/'.local/share/svlink')))
    sub=parser.add_subparsers(dest='action',required=True)
    imp=sub.add_parser('import');imp.add_argument('source',type=Path);imp.add_argument('--schema',required=True,type=Path)
    ecc=sub.add_parser('import-ecc');ecc.add_argument('source',type=Path);ecc.add_argument('--schema',required=True,type=Path);ecc.add_argument('--ecc-jar',required=True,type=Path)
    sub.add_parser('list');sub.add_parser('jobs');sub.add_parser('doctor');sub.add_parser('repair-deletions')
    pin=sub.add_parser('pin');pin.add_argument('owner');pin.add_argument('resources',nargs='+')
    release=sub.add_parser('release');release.add_argument('owner')
    for action in ('activate','deactivate','verify','remove'):
        cmd=sub.add_parser(action);cmd.add_argument('reference')
    query=sub.add_parser('query');query.add_argument('reference');query.add_argument('chrom');query.add_argument('start',type=int);query.add_argument('end',type=int);query.add_argument('--plan',choices=['indexed','scan'],default='indexed')
    detail=sub.add_parser('detail');detail.add_argument('reference');detail.add_argument('key')
    ann=sub.add_parser('annotate');ann.add_argument('input',type=Path);ann.add_argument('--output',type=Path,required=True);ann.add_argument('--resources',nargs='+',required=True);ann.add_argument('--assembly',default='GRCh38');ann.add_argument('--profile',choices=['local_custom','web_public_grch38'],default='local_custom');ann.add_argument('--plan',choices=['auto','indexed','scan'],default='auto');ann.add_argument('--filters-json',default='{}');ann.add_argument('--owner');ann.add_argument('--max-records',type=int)
    serve=sub.add_parser('serve');serve.add_argument('--port',type=int,default=8765);serve.add_argument('--host',default='127.0.0.1');serve.add_argument('--repo',default=argparse.SUPPRESS);serve.add_argument('--catalog-url');serve.add_argument('--public-key');serve.add_argument('--key-id');serve.add_argument('--allow-host',action='append',default=[]);serve.add_argument('--test-loopback-downloads',action='store_true')
    key=sub.add_parser('keygen');key.add_argument('--private',required=True);key.add_argument('--public',required=True)
    publish=sub.add_parser('publish-catalog');publish.add_argument('--resources',nargs='+',required=True);publish.add_argument('--output',required=True,type=Path);publish.add_argument('--base-url',required=True);publish.add_argument('--private-key',required=True);publish.add_argument('--key-id',required=True)
    for action in ('sync','install'):
        cmd=sub.add_parser(action);cmd.add_argument('reference');cmd.add_argument('--public-key',required=True);cmd.add_argument('--key-id',required=True);cmd.add_argument('--allow-host',action='append',required=True);cmd.add_argument('--test-loopback-downloads',action='store_true')
    saved=sub.add_parser('export-replay');saved.add_argument('task',type=Path);saved.add_argument('--output',required=True,type=Path);saved.add_argument('--private-key',required=True,type=Path);saved.add_argument('--key-id',required=True)
    restored=sub.add_parser('import-replay');restored.add_argument('archive',type=Path);restored.add_argument('--output',required=True,type=Path);restored.add_argument('--public-key',required=True,type=Path);restored.add_argument('--key-id',required=True);restored.add_argument('--owner')
    table=sub.add_parser('export-table');table.add_argument('task',type=Path);table.add_argument('--output',required=True,type=Path);table.add_argument('--scope',choices=['summary','evidence'],default='summary');table.add_argument('--filters-json',default='{}')
    offline=sub.add_parser('export-portable');offline.add_argument('task',type=Path);offline.add_argument('--output',required=True,type=Path)
    args=parser.parse_args(argv);registry=Registry(args.repo)
    if args.action=='serve':
        from .server import serve
        serve(registry,args.port,args.host,args.catalog_url,args.public_key,args.key_id,args.allow_host,args.test_loopback_downloads);return
    elif args.action=='keygen':
        from .signing import keygen
        result=keygen(args.private,args.public)
    elif args.action=='export-replay':
        from .replay import export_replay
        result=str(export_replay(registry,args.task,args.output,args.private_key,args.key_id))
    elif args.action=='import-replay':
        from .replay import import_replay
        result=import_replay(registry,args.archive,args.public_key,args.key_id,args.output,args.owner)
    elif args.action=='export-table':
        from .replay import table_export
        result=str(table_export(args.task/'results.sqlite',args.output,args.scope,json.loads(args.filters_json),registry))
    elif args.action=='export-portable':
        from .replay import portable
        result=str(portable(registry,args.task,args.output))
    elif args.action=='publish-catalog':
        from .catalog import publish
        result=publish(registry,args.resources,args.output,args.base_url,args.private_key,args.key_id)
    elif args.action=='sync':
        from .catalog import sync
        result=sync(registry,args.reference,args.public_key,args.key_id,args.allow_host,args.test_loopback_downloads)
    elif args.action=='install':
        from .catalog import install
        result=install(registry,args.reference,args.public_key,args.key_id,args.allow_host,allow_loopback=args.test_loopback_downloads)
    elif args.action=='import': result=registry.import_resource(args.source,read_json(args.schema))
    elif args.action=='import-ecc':
        from .bridge import import_ecc
        result=import_ecc(registry,args.source,read_json(args.schema),args.ecc_jar)
    elif args.action=='annotate':
        from .engine import annotate
        result=annotate(registry,args.input,args.output,args.resources,args.assembly,args.profile,args.plan,json.loads(args.filters_json),args.owner,args.max_records)
    elif args.action=='pin':result=registry.pin(args.owner,args.resources)
    elif args.action=='release':result=registry.release(args.owner)
    elif args.action=='list': result=registry.list()
    elif args.action=='repair-deletions':result=registry.finish_deletions()
    elif args.action=='jobs': result=registry.jobs()
    elif args.action=='doctor': result=dict(repository=str(registry.root),packages=len(registry.list()),sqlite='ready',excluded=['FAM','PED','dbNSFP'])
    elif args.action=='query':
        for record in registry.query(args.reference,args.chrom,args.start,args.end,args.plan):
            print(json.dumps(record,ensure_ascii=False,separators=(',',':')))
        return
    elif args.action=='detail': result=registry.detail(args.reference,args.key)
    else: result=getattr(registry,args.action)(args.reference)
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))

if __name__=='__main__':
    try: main()
    except (ValueError,OSError,KeyError) as error: print(str(error),file=sys.stderr);sys.exit(2)

def web(argv=None):
    """Dedicated entry point for the local HTML manager."""
    return main(['serve', *(sys.argv[1:] if argv is None else argv)])
