"""Fixed conversion/annotation child process with resource and wall-time budgets."""
import os
import sys
from pathlib import Path
from .common import read_json,atomic_json
from .registry import Registry


def main():
    import resource
    # Existing converter contains no network, user expressions, commands or plugins.
    resource.setrlimit(resource.RLIMIT_CPU,(3600,3600))
    resource.setrlimit(resource.RLIMIT_FSIZE,(20*1024**3,20*1024**3))
    resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
    if sys.platform.startswith('linux'):resource.setrlimit(resource.RLIMIT_AS,(4*1024**3,4*1024**3))
    request=read_json(sys.argv[1]);registry=Registry(request['repo'])
    if request['action'] in {'verify','activate','deactivate','remove'}:result=getattr(registry,request['action'])(request['reference'])
    elif request['action']=='import':result=registry.import_resource(request['source'],request['schema'],request['jobId'])
    elif request['action']=='annotate':
        from .engine import annotate
        result=annotate(registry,request['source'],registry.root/'tasks'/request['jobId'],request['resources'],request['assembly'],owner=request['jobId'])
    elif request['action']=='install':
        from .catalog import install
        result=install(registry,request['digest'],request['publicKey'],request['keyId'],request['hosts'],request['jobId'],request.get('allowLoopback',False))
    elif request['action']=='sync':
        from .catalog import sync
        result=sync(registry,request['url'],request['publicKey'],request['keyId'],request['hosts'],request.get('allowLoopback',False))
    else:raise ValueError('Unapproved worker operation')
    atomic_json(request['result'],{'result':result})

if __name__=='__main__':main()
