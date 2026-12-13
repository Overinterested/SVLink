"""Publication-time importer of existing verified ECC; explicit schema remains mandatory."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from .common import read_json, sha256


def java_command(name):
    executable=shutil.which(name)
    if executable:
        return executable
    prefixes=[Path(sys.prefix),Path(sys.base_prefix)]
    java_home=os.environ.get('JAVA_HOME')
    if java_home:
        prefixes.append(Path(java_home))
    for prefix in prefixes:
        candidate=prefix/'lib'/'jvm'/'bin'/name
        if candidate.is_file():
            return str(candidate)
    raise ValueError(f'{name} is unavailable; install OpenJDK 17 or set JAVA_HOME')


def import_ecc(registry,source,schema,ecc_jar):
    source=Path(source).resolve();ecc_jar=Path(ecc_jar).resolve()
    before=sha256(source)
    with tempfile.TemporaryDirectory(dir=registry.root/'staging') as temporary:
        temp=Path(temporary);source_java=Path(__file__).with_name('EccResourceExport.java')
        javac=java_command('javac');java=java_command('java')
        subprocess.run([javac,'-cp',str(ecc_jar),'-d',str(temp),str(source_java)],check=True,timeout=120)
        target=temp/'source.jsonl'
        subprocess.run(['java','-Xmx1g','-cp',str(temp)+os.pathsep+str(ecc_jar),'EccResourceExport',str(source),str(target)],check=True,timeout=3600)
        if sha256(source)!=before:raise ValueError('ECC changed during export')
        config={**schema,'format':'ecc','coordinateSystem':'1-based-inclusive','sourceEccSha256':before}
        return registry.import_resource(target,config)
