#!/usr/bin/env python3
"""Configure and run the complete local Docker website; data stays under /data."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request

SOURCE = Path(__file__).resolve().parents[1]


def save_new(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def configure(home):
    os.umask(0o077)
    for name in ('logs', 'state', 'uploads', 'results', 'resources', 'tmp', 'gene-locus-store', 'feedback'):
        (home / name).mkdir(parents=True, exist_ok=True)
    limits = dict([('max-active-jobs', 1), ('max-queued-tasks', 10), ('max-parallel-slots', 2),
                   ('max-resource-threads', 1), ('max-concurrent-result-reads', 4),
                   ('stream-export-concurrency', 2), ('java-active-processor-count', 2),
                   ('java-max-heap', '512m'), ('max-input-records', 50000),
                   ('max-sv-length-bp', 1000000), ('max-upload-bytes', 500000000),
                   ('max-decompressed-bytes', 2147483648), ('retention-days', 15),
                   ('export-retention-hours', 2), ('disk-high-watermark', .80),
                   ('disk-critical-watermark', .90)])
    values = {
        'local.yml': {
            'spring': {'datasource': {'url': 'jdbc:h2:file:' + str(home / 'state/tasks')}},
            'svlink': {'limits': limits, 'feedback': {'directory': str(home / 'feedback')}},
            'sdfa': {
                'upload-dir': str(home / 'uploads'), 'result-dir': str(home / 'results'),
                'jar-path': str(SOURCE / 'backend/libs/SDFA5.0.jar'),
                'jar-directory': str(SOURCE / 'backend/libs'),
                'annotate-ecc-jar-path': str(SOURCE / 'runtime/annotation/annotate-ecc-svlink.jar'),
                'report-python': sys.executable,
                'report-script': str(SOURCE / 'tools/result_export/build_report.py'),
                'export-script': str(SOURCE / 'tools/result_export/export_results.py'),
                'dbnsfp-runtime': str(SOURCE / 'runtime/dbnsfp/dbnsfp-context.jar'),
                'dbnsfp-libs': str(SOURCE / 'backend/libs'),
            },
            'logging': {'file': {'name': str(home / 'logs/application.log')}},
        },
        'resources.yml': {
            'svlink': {'gene-locus-root': str(home / 'gene-locus-store')},
            'sdfa': {'annotation-resource-root': str(home / 'resources'),
                     'annotation-catalog': str(home / 'resources/catalog.json'),
                     'local-repository': '', 'public-resource-packages': '', 'dbnsfp-context-ecc': '', 'dbnsfp-context-ecc-grch37': ''},
        },
        'resources/catalog.json': [],
    }
    for name, value in values.items():
        target = home / name
        if target.exists():
            print('Preserved:', target)
        else:
            save_new(target, value)
            print('Created:', target)
    print('Edit existing keys in local.yml/resources.yml; restart backend after changing them.')


def tools():
    values = {}
    for name in ('java', 'javac', 'jar'):
        command = shutil.which(name)
        if not command:
            raise ValueError('Missing image tool: ' + name)
        values[name] = str(Path(command).resolve())
    return values


def demo(home):
    if not (home / 'local.yml').is_file():
        raise ValueError('Run init first')
    env = dict(os.environ, **{name.upper() + '_BIN': value for name, value in tools().items()})
    output = home / 'private-demo'
    subprocess.run([sys.executable, SOURCE / 'env/local_site_private_resources.py', 'demo',
                    '--output', output, '--runtime', SOURCE / 'runtime/annotation',
                    '--locus-store', home / 'gene-locus-store'], env=env, check=True)
    deployment = json.loads((output / 'deployment.json').read_text())
    target = home / 'resources.yml'
    backup = home / ('resources-before-demo-' + time.strftime('%Y%m%dT%H%M%S') + '.yml')
    if backup.exists():
        raise ValueError('Backup exists; configuration preserved')
    shutil.copy2(target, backup)
    value = {'svlink': {'gene-locus-root': deployment['geneLocusRoot']},
             'sdfa': {'annotation-resource-root': deployment['resourceRoot'],
                      'annotation-catalog': deployment['catalog'], 'local-repository': '',
                      'public-resource-packages': '', 'dbnsfp-context-ecc': '', 'dbnsfp-context-ecc-grch37': ''}}
    stage = home / 'resources.yml.partial'
    save_new(stage, value)
    stage.replace(target)
    print('Demo input inside container:', deployment['inputVcf'])
    print('On the host: SVLINK_HOME/private-demo/sources/input.vcf')


def serve(home):
    for name in ('local.yml', 'resources.yml'):
        if not (home / name).is_file():
            raise ValueError('Missing ' + name + '; run the documented init command first')
    command = [tools()['java'], '-Xms128m', '-Xmx1g', '-XX:ActiveProcessorCount=2',
               '-Djava.io.tmpdir=' + str(home / 'tmp'), '-jar', str(SOURCE / 'backend/app.jar'),
               '--spring.profiles.active=server',
               '--spring.config.additional-location=file:' + str(home / 'resources.yml')
               + ',file:' + str(home / 'local.yml'), '--server.address=0.0.0.0', '--server.port=8080',
               '--sdfa.cors.allowed-origins=' + os.environ.get('SVLINK_SITE_ORIGIN', 'http://127.0.0.1:8084')]
    os.execv(command[0], command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'demo', 'serve', 'check', 'doctor'))
    parser.add_argument('--home', type=Path, default=Path('/data'))
    args = parser.parse_args()
    home = args.home.resolve()
    if args.action == 'init':
        configure(home)
    elif args.action == 'demo':
        demo(home)
    elif args.action == 'serve':
        serve(home)
    elif args.action == 'check':
        with urllib.request.urlopen('http://127.0.0.1:8080/svlink/api/v1/system/config', timeout=5) as response:
            assert isinstance(json.load(response), dict)
        print('Backend JSON ready; browser/task/export acceptance is separate')
    else:
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE VIRTUAL TABLE test USING rtree_i32(id,a,b)')
        print('Python:', sys.version)
        for name, command in tools().items():
            print(name, command)
            subprocess.run([command, '--version' if name == 'jar' else '-version'], check=True)
        print('SQLite RTree: ready; source:', SOURCE, '; data:', home)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print('ERROR:', error, file=sys.stderr)
        sys.exit(1)
