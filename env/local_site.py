#!/usr/bin/env python3
"""Persistent, loopback-only launcher for the full local website."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request

SOURCE = Path(__file__).resolve().parents[1]


def write_json(path, value):
    stage = path.with_suffix(path.suffix + '.partial')
    stage.write_text(json.dumps(value, indent=2) + '\n')
    stage.replace(path)


def run(command, log, **kwargs):
    print('Running:', ' '.join(map(str, command)), flush=True)
    with log.open('a') as stream:
        subprocess.run(list(map(str, command)), stdout=stream, stderr=subprocess.STDOUT,
                       check=True, **kwargs)


def free_port(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('127.0.0.1', port))
        except OSError as error:
            raise ValueError(f'Port {port} is occupied. Edit site.json; no process was stopped.') from error


def jdk():
    root = os.environ.get('SVLINK_JAVA_HOME')
    # Conda's java may be a symlink into lib/jvm rather than PREFIX/bin.
    prefix = os.environ.get('CONDA_PREFIX')
    if not root and prefix:
        for relative in ('bin/java', 'lib/jvm/bin/java', 'lib/jvm/Contents/Home/bin/java'):
            conda_java = Path(prefix) / relative
            if conda_java.is_file():
                root = str(conda_java.resolve().parent.parent)
                break
    root = root or os.environ.get('JAVA_HOME')
    if not root and sys.platform == 'darwin':
        result = subprocess.run(['/usr/libexec/java_home', '-v', '17'], text=True, capture_output=True)
        if result.returncode == 0:
            root = result.stdout.strip()
    tools = {name: str(Path(root) / 'bin' / name) if root else shutil.which(name)
             for name in ('java', 'javac', 'jar')}
    for name, command in tools.items():
        if not command or not Path(command).is_file():
            raise ValueError(f'JDK 17 {name} missing; set SVLINK_JAVA_HOME to the JDK directory')
        result = subprocess.run([command, '-version' if name != 'jar' else '--version'],
                                text=True, capture_output=True, check=True)
        if '17.' not in result.stdout + result.stderr and name != 'jar':
            raise ValueError(f'{name} must be version 17; set SVLINK_JAVA_HOME')
    return tools


def preflight(config, ports=False):
    if sys.version_info < (3, 11):
        raise ValueError('Python >=3.11 required; set SVLINK_PYTHON to an explicit Python path')
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE VIRTUAL TABLE test USING rtree_i32(id,a,b)')
    for tool in ('mvn', 'node', 'npm'):
        if not shutil.which(tool):
            raise ValueError(f'Missing {tool}; install it and add it to PATH')
    for name in ('SDFA5.0.jar', 'ecc-alpha-5.1.jar', 'ecc-alpha-5.1-web.jar'):
        if not (SOURCE / 'backend/libs' / name).is_file():
            raise ValueError(f'Missing release dependency: backend/libs/{name}')
    tools = jdk()
    print('Python:', sys.executable)
    for name, command in tools.items():
        print(f'{name}: {command}')
    for name in ('mvn', 'node', 'npm'):
        print(f'{name}: {shutil.which(name)}')
    if ports:
        for name in ('backend_port', 'frontend_port'):
            free_port(config[name])
    print(f'Preflight passed: Python {sys.version.split()[0]}, SQLite RTree, JDK 17, Maven, Node/npm, three JARs')
    space = shutil.disk_usage(SOURCE)
    print(f'Source volume: {space.free / 1024**3:.1f} GiB free; '
          f'{space.used / space.total:.1%} used. Check the data volume separately if on another disk.')
    if space.used / space.total >= .8:
        print('Disk usage exceeds the default 80% queue pause threshold. Check free space and '
              'svlink.limits.disk-high-watermark / disk-critical-watermark in local.yml before annotation.')
    return tools


def process_info(pid):
    result = subprocess.run(['ps', '-p', str(pid), '-o', 'stat=', '-o', 'lstart=', '-o', 'command='],
                            capture_output=True, text=True)
    value = result.stdout.strip() if result.returncode == 0 else ''
    return '' if not value or value.startswith('Z') else value.split(maxsplit=1)[1]


def stop(home):
    state = home / 'processes.json'
    if not state.exists():
        print('No managed processes recorded')
        return
    entries = json.loads(state.read_text())
    for name, entry in entries.items():
        current = process_info(entry['pid'])
        if not current:
            continue
        if not entry.get('identity'):
            raise ValueError(f'{name} has no saved process identity; refusing to signal it')
        if current != entry['identity']:
            raise ValueError(f'{name} PID was reused; refusing to signal it. Inspect {state}')
        os.kill(entry['pid'], signal.SIGTERM)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        active = [entry for entry in entries.values()
                  if process_info(entry['pid']) == entry['identity']]
        if not active:
            state.unlink(missing_ok=True)
            print('Managed services stopped; task and resource data retained')
            return
        time.sleep(.25)
    raise ValueError('A service has not stopped after 20s; inspect logs/processes.json before retrying')


def fetch(url):
    with urllib.request.urlopen(url, timeout=3) as response:
        return response.read()


def check(home, config):
    backend = f'http://127.0.0.1:{config["backend_port"]}/svlink/api/v1'
    frontend = f'http://127.0.0.1:{config["frontend_port"]}/svlink'
    direct = json.loads(fetch(backend + '/system/config'))
    proxied = json.loads(fetch(frontend + '/api/v1/system/config'))
    catalog = json.loads(fetch(frontend + '/api/v1/resources/annotation'))
    contact = json.loads(fetch(frontend + '/api/v1/contact/config'))
    if not isinstance(direct, dict) or direct != proxied or b'<html' not in fetch(frontend + '/').lower():
        raise ValueError('Frontend, proxy or backend response failed validation')
    if not isinstance(contact, dict) or not isinstance(contact.get('enabled'), bool):
        raise ValueError('Feedback configuration response failed validation; rebuild the backend runtime')
    ready = [item for item in catalog if item.get('available')]
    write_json(home / 'logs/check.json', {'url': frontend + '/', 'available': ready,
                                        'feedbackEnabled': contact['enabled']})
    print(f'Website ready: {frontend}/submit/annotate; {len(ready)} available resources')
    if not ready:
        print('Install a compatible resource or run demo before submitting an analysis')


def service_environment(home, tools):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('SDFA_', 'SVLINK_', 'SPRING_', 'SERVER_'))
           and key not in {'JAVA_TOOL_OPTIONS', 'JDK_JAVA_OPTIONS', '_JAVA_OPTIONS',
                           'PYTHONHOME', 'PYTHONPATH', 'JAVA_BIN', 'JAVAC_BIN', 'JAR_BIN', 'PYTHON_BIN'}}
    java_home = str(Path(tools['java']).parent.parent)
    env.update(TMPDIR=str(home / 'tmp'), SQLITE_TMPDIR=str(home / 'tmp'),
               JAVA_HOME=java_home, PATH=str(Path(java_home) / 'bin') + os.pathsep + env.get('PATH', ''),
               PYTHONNOUSERSITE='1')
    return env


def configure(home, config):
    target = home / 'local.yml'
    if target.exists():
        print(f'Preserving editable backend configuration: {target}')
        return
    q = lambda value: json.dumps(str(value))
    # JSON strings are valid YAML scalars, including spaces and Unicode paths.
    target.write_text(f'''spring:
  datasource:
    url: {q('jdbc:h2:file:' + str(home / 'state/tasks'))}
svlink:
  feedback:
    directory: {q(home / 'feedback')}
  limits:
    max-active-jobs: 1
    max-queued-tasks: 10
    max-resource-threads: 1
    max-input-records: 50000
    max-sv-length-bp: 1000000
    max-upload-bytes: 500000000
    max-decompressed-bytes: 2147483648
    java-active-processor-count: 2
    java-max-heap: 2g
    retention-days: 15
    export-retention-hours: 2
    disk-high-watermark: 0.80
    disk-critical-watermark: 0.90
sdfa:
  upload-dir: {q(home / 'uploads')}
  result-dir: {q(home / 'results')}
  jar-path: {q(SOURCE / 'backend/libs/SDFA5.0.jar')}
  jar-directory: {q(SOURCE / 'backend/libs')}
  annotate-ecc-jar-path: {q(home / 'runtime/annotation/annotate-ecc-svlink.jar')}
  report-python: {q(home / 'python/bin/python')}
  report-script: {q(SOURCE / 'tools/result_export/build_report.py')}
  export-script: {q(SOURCE / 'tools/result_export/export_results.py')}
  dbnsfp-runtime: {q(home / 'runtime/dbnsfp/dbnsfp-context.jar')}
  dbnsfp-libs: {q(SOURCE / 'backend/libs')}
logging:
  file:
    name: {q(home / 'logs/application.log')}
''')
    resource_config = home / 'resources.yml'
    if not resource_config.exists():
        resource_config.write_text(f'''svlink:
  gene-locus-root: ""
sdfa:
  annotation-resource-root: {q(home / 'resources')}
  annotation-catalog: {q(home / 'resources/catalog.json')}
  local-repository: ""
  public-resource-packages: ""
  dbnsfp-context-ecc: ""
  dbnsfp-context-ecc-grch37: ""
''')
    catalog = home / 'resources/catalog.json'
    if not catalog.exists():
        write_json(catalog, [])
    print(f'Created {target}; edit resource paths and limits before restart')


def build(home, config, server_jar):
    tools = preflight(config)
    if (home / 'processes.json').exists():
        raise ValueError('Stop this managed site before building a replacement runtime')
    stamp = time.strftime('%Y%m%dT%H%M%S')
    build_root = home / 'builds' / stamp
    build_root.mkdir(parents=True, exist_ok=False)
    env = service_environment(home, tools)
    env.update(PYTHON_BIN=sys.executable, JAVA_BIN=tools['java'], JAVAC_BIN=tools['javac'],
               JAR_BIN=tools['jar'], SDFA_RUNTIME_LIBS=str(SOURCE / 'backend/libs'))
    log = home / 'logs' / f'build-{stamp}.log'
    run([sys.executable, '-m', 'venv', home / 'python'], log, env=env)
    python = home / 'python/bin/python'
    run([python, '-m', 'pip', 'install', '--no-deps', SOURCE], log, env=env)
    run([python, '-m', 'pip', 'install', '-r', SOURCE / 'tools/result_export/requirements.txt'], log, env=env)
    run(['bash', SOURCE / 'tools/annotation/build_svlink_annotation_runtime.sh', build_root / 'annotation'], log, env=env)
    run(['bash', SOURCE / 'tools/annotation/build_dbnsfp_context_runtime.sh', build_root / 'dbnsfp'], log, env=env)
    if server_jar is None:
        backend_source = build_root / 'backend-source'
        shutil.copytree(SOURCE / 'backend', backend_source,
                        ignore=shutil.ignore_patterns('target', 'data', '.git', '*.log'))
        evidence_index = Path('tools/result_export/open-targets-genes.json')
        (build_root / evidence_index).parent.mkdir(parents=True)
        shutil.copy2(SOURCE / evidence_index, build_root / evidence_index)
        run(['mvn', '-q', '-DskipTests', 'package'], log, cwd=backend_source, env=env)
        server_jar = backend_source / 'target/sdfa-web-server-1.0.0.jar'
    shutil.copy2(server_jar, build_root / 'server.jar')
    frontend = build_root / 'frontend-source'
    shutil.copytree(SOURCE / 'frontend', frontend,
                    ignore=shutil.ignore_patterns('node_modules', 'dist', '.git', '*.log'))
    # Help imports the release's Markdown beside frontend, not the live checkout.
    (build_root / 'env').mkdir()
    for document in (SOURCE / 'env').glob('*.md'):
        shutil.copy2(document, build_root / 'env' / document.name)
    run(['npm', 'ci'], log, cwd=frontend, env=env)
    run(['npm', 'run', 'build'], log, cwd=frontend, env=env)
    # Remember immutable artifacts; local.yml follows the active runtime symlink.
    runtime = home / 'runtime'
    staging = home / '.runtime-next'
    staging.unlink(missing_ok=True)
    staging.symlink_to(build_root, target_is_directory=True)
    staging.replace(runtime)
    config['java'] = tools['java']
    config['frontend'] = str(frontend)
    write_json(home / 'site.json', config)
    print(f'Build ready: {build_root}; log: {log}')


def start(home, config):
    tools = preflight(config, ports=True)
    state = home / 'processes.json'
    if state.exists():
        raise ValueError('Managed state already exists; run stop before start')
    jar = (home / 'runtime/server.jar').resolve(strict=True)
    if not (home / 'local.yml').exists():
        raise ValueError('Run configure first')
    frontend = Path(config.get('frontend', str(SOURCE / 'frontend')))
    vite = frontend / 'node_modules/vite/bin/vite.js'
    if not vite.exists():
        raise ValueError('Run build first to install frontend dependencies')
    vite_config = home / 'vite.config.mts'
    vite_config.write_text('import original from ' + json.dumps(str(frontend / 'vite.config.ts')) + ';\n'
        'export default {...original,root:' + json.dumps(str(frontend)) + ',server:{host:"127.0.0.1",port:'
        + str(config['frontend_port']) + ',strictPort:true,proxy:{"/svlink/api":{target:"http://127.0.0.1:'
        + str(config['backend_port']) + '",changeOrigin:true}}}};\n')
    backend = [tools['java'], '-Xms128m', '-Xmx2g', '-XX:ActiveProcessorCount=2',
        '-Djava.io.tmpdir=' + str(home / 'tmp'), '-jar', str(jar), '--spring.profiles.active=server',
        '--spring.config.additional-location=optional:file:' + str(home / 'resources.yml') + ',file:' + str(home / 'local.yml'),
        '--server.address=127.0.0.1', '--server.port=' + str(config['backend_port']),
        '--sdfa.cors.allowed-origins=http://127.0.0.1:' + str(config['frontend_port'])]
    commands = {'backend': backend, 'frontend': ['node', str(vite), '--config', str(vite_config)]}
    env = service_environment(home, tools)
    entries = {}
    try:
        for name, command in commands.items():
            with (home / 'logs' / (name + '.log')).open('a') as log:
                child = subprocess.Popen(command, cwd=SOURCE / 'backend' if name == 'backend' else frontend,
                    stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    env=env, start_new_session=True)
            identity = process_info(child.pid)
            if not identity:
                # Popen owns this exact child; no unverified PID lookup is used here.
                child.terminate()
                child.wait(timeout=10)
                raise ValueError(f'{name} exited before a process identity could be recorded')
            entries[name] = {'pid': child.pid, 'identity': identity}
            write_json(state, entries)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if any(not process_info(entry['pid']) for entry in entries.values()):
                raise ValueError('Service exited; inspect backend.log/frontend.log')
            try:
                check(home, config)
                print(f'Logs: {home / "logs"}; stop with the same --home')
                return
            except (OSError, ValueError):
                time.sleep(.5)
        raise ValueError('Startup timed out; inspect logs/backend.log and logs/frontend.log')
    except BaseException:
        stop(home)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['preflight', 'build', 'configure', 'demo', 'start', 'check', 'stop'])
    parser.add_argument('--home', type=Path, default=Path(os.environ.get('SVLINK_HOME', str(Path.home() / 'SVLink-data'))))
    parser.add_argument('--backend-port', type=int)
    parser.add_argument('--frontend-port', type=int)
    parser.add_argument('--server-jar', type=Path, help='build: copy an already built matching server JAR; QA/offline use')
    args = parser.parse_args()
    home = args.home.expanduser().resolve()
    os.umask(0o077)
    for name in ('logs', 'state', 'uploads', 'results', 'resources', 'tmp', 'builds', 'feedback'):
        (home / name).mkdir(parents=True, exist_ok=True)
    site = home / 'site.json'
    config = json.loads(site.read_text()) if site.exists() else {'backend_port': 8083, 'frontend_port': 5176}
    for key in ('backend_port', 'frontend_port'):
        value = getattr(args, key)
        if value is not None:
            if args.action != 'configure':
                raise ValueError('Port options apply to configure; thereafter edit site.json')
            config[key] = value
        if not isinstance(config[key], int) or not 1024 <= config[key] <= 65535:
            raise ValueError('Ports must be integers from 1024 to 65535')
    if config['backend_port'] == config['frontend_port']:
        raise ValueError('Backend and frontend require different ports')
    if args.action == 'configure' or not site.exists():
        write_json(site, config)
    if args.action == 'preflight':
        preflight(config, ports=True)
    elif args.action == 'configure':
        configure(home, config)
    elif args.action == 'build':
        build(home, config, args.server_jar)
    elif args.action == 'demo':
        python = home / 'python/bin/python'
        if (home / 'processes.json').exists():
            raise ValueError('Stop this site before installing the demonstration resources')
        if not (home / 'local.yml').exists():
            raise ValueError('Run configure first')
        demo_root = home / 'private-demo'
        tools = jdk()
        env = service_environment(home, tools)
        env.update(JAVA_BIN=tools['java'], JAVAC_BIN=tools['javac'], JAR_BIN=tools['jar'])
        run([python, SOURCE / 'env/local_site_private_resources.py', 'demo', '--output', demo_root,
             '--runtime', home / 'runtime/annotation'], home / 'logs/demo.log', env=env)
        deployment = json.loads((demo_root / 'deployment.json').read_text())
        q = lambda value: json.dumps(str(value))
        resources = home / 'resources.yml'
        if resources.exists():
            shutil.copy2(resources, home / ('resources-before-demo-' + time.strftime('%Y%m%dT%H%M%S') + '.yml'))
        resources.write_text(f'''svlink:
  gene-locus-root: {q(deployment['geneLocusRoot'])}
sdfa:
  annotation-resource-root: {q(deployment['resourceRoot'])}
  annotation-catalog: {q(deployment['catalog'])}
  local-repository: ""
  public-resource-packages: ""
  dbnsfp-context-ecc: ""
  dbnsfp-context-ecc-grch37: ""
''')
        print(f'Demo installed in {demo_root}; resource settings: {resources}; input: {deployment["inputVcf"]}')
    elif args.action == 'start':
        start(home, config)
    elif args.action == 'check':
        check(home, config)
    elif args.action == 'stop':
        stop(home)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        sys.exit(1)
