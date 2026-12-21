#!/usr/bin/env python3
"""Package the public local website sources, JARs and Help without user data."""
import argparse
import hashlib
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
VERSION = '1.0.4'
TREES = ('benchmarks/hg002', 'backend/src', 'backend/libs', 'frontend/src', 'frontend/public',
         'frontend/tests', 'tools/annotation', 'tools/resource_manager',
         'tools/local', 'tools/result_export', 'env',
         'docs/gene-ecc-server-migration-20261027.md',
         'docs/dbnsfp-ecc-server-guide.md',
         'docs/dbnsfp-reenable-20261107.md')
FILES = ('LICENSE', 'README.md', 'pyproject.toml', 'backend/pom.xml',
         'frontend/package.json', 'frontend/package-lock.json', 'frontend/index.html',
         'frontend/tsconfig.json',
         'frontend/vite.config.ts', '.dockerignore')
EXCLUDED = {'node_modules', 'dist', 'target', '__pycache__', '.git', '.venv',
            '.cache', 'data', 'secrets', 'reviews', '_state', '.DS_Store'}
EXCLUDED_PATHS = ('backend/src/main/resources/application-prod.yml',
                  'env/server', 'env/local_web_test.sh', 'tools/resource_manager/recovery-assets', 'env/check_prod_postgres.py', 'frontend/public/examples')
RELEASE_JARS = {'SDFA5.0.jar', 'ecc-alpha-5.1.jar', 'ecc-alpha-5.1-web.jar'}
EXAMPLE_PATH = 'frontend/public/examples/cn405-2000/index.html'
EXAMPLE_LANDING = b'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>SVLink saved example</title>
<h1>SVLink saved example</h1>
<p>The saved CN405 report is hosted on the public SVLink website. Opening it does not submit your local input or results.</p>
<p><a href="https://pog.fudan.edu.cn/svlink/examples/cn405-2000/index.html" rel="noreferrer">Open the public example report</a></p>
</html>
'''


def excluded(relative):
    name = relative.as_posix()
    if name == 'tools/resource_manager/assembly_completion.env':
        # Generic assembly defaults sourced by complete_assembly_resources.sh.
        return False
    return (
        any(part in EXCLUDED or part.startswith('.env') for part in relative.parts)
        or any(name == path or name.startswith(path + '/') for path in EXCLUDED_PATHS)
        or relative.suffix in {'.log', '.pyc', '.env', '.pem', '.key', '.sqlite', '.pdf', '.bak', '.back', '.jks', '.p12'}
        or (name.startswith('backend/libs/') and relative.suffix == '.jar'
            and relative.name not in RELEASE_JARS)
    )


def package(output):
    selected = {}
    for name in (*FILES, *TREES):
        entry = ROOT / name
        for path in entry.rglob('*') if entry.is_dir() else [entry]:
            relative = path.relative_to(ROOT)
            if excluded(relative):
                continue
            if path.is_symlink():
                raise ValueError('Resolve release symlink explicitly: ' + str(relative))
            if path.is_file():
                selected[relative.as_posix()] = path
    for name in RELEASE_JARS:
        if f'backend/libs/{name}' not in selected:
            raise ValueError(f'Missing required runtime JAR: {name}')
    if (ROOT / 'frontend/public').is_dir():
        selected[EXAMPLE_PATH] = EXAMPLE_LANDING
    manifest = ''.join(hashlib.sha256(payload if isinstance(payload, bytes) else payload.read_bytes()).hexdigest()
                       + '  ' + name + '\n' for name, payload in sorted(selected.items()))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz', compresslevel=6) as archive:
        for name, payload in sorted(selected.items()):
            archive_path = 'svlink-local-site-' + VERSION + '/' + name
            if isinstance(payload, bytes):
                info = tarfile.TarInfo(archive_path)
                info.size = len(payload)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(payload))
                continue
            info = archive.gettarinfo(str(payload), archive_path)
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            info.mode = 0o755 if payload.suffix == '.sh' else 0o644
            with payload.open('rb') as source:
                archive.addfile(info, source)
        info = tarfile.TarInfo('svlink-local-site-' + VERSION + '/manifest.sha256')
        data = manifest.encode()
        info.size, info.mode = len(data), 0o644
        archive.addfile(info, io.BytesIO(data))
    with output.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    output.with_name(output.name + '.sha256').write_text(checksum + '  ' + output.name + '\n')
    print(f'{output}: {len(selected)} files; sha256={checksum}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    package(parser.parse_args().output)
