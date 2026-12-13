#!/usr/bin/env python3
"""Verify a server-derived ECC archive and create an isolated local test overlay."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile


def sha256(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def confined(root, name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or '..' in relative.parts or '\\' in name:
        raise ValueError('Unsafe archive member: '+name)
    path = root.joinpath(*relative.parts).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Archive member escapes extraction root')
    return path


def import_bundle(archive, destination, existing_root, existing_catalog):
    archive, destination = archive.resolve(), destination.resolve()
    if destination.exists():
        raise ValueError('Destination exists; use a new test-overlay directory')
    sidecar = Path(str(archive)+'.sha256')
    if not sidecar.is_file():
        raise ValueError('Missing .sha256 sidecar')
    expected = sidecar.read_text().split()[0]
    if sha256(archive) != expected:
        raise ValueError('Archive SHA-256 mismatch')
    stage = Path(str(destination)+'.building')
    if stage.exists():
        raise ValueError('Staging directory already exists')
    stage.mkdir(parents=True)
    try:
        with tarfile.open(archive, 'r:gz') as tar:
            members = tar.getmembers()
            roots = {PurePosixPath(m.name).parts[0] for m in members if PurePosixPath(m.name).parts}
            if len(roots) != 1:
                raise ValueError('Expected one archive root directory')
            for member in members:
                target = confined(stage, member.name)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as source, target.open('wb') as output:
                        shutil.copyfileobj(source, output)
                else:
                    raise ValueError('Archive links/devices are not accepted')
        bundle = stage/next(iter(roots))
        manifest = json.loads((bundle/'manifest.json').read_text())
        if manifest.get('schema') != 'sdfa-sites-only-bundle/v1' or manifest.get('productionActivation') is not False:
            raise ValueError('Unexpected or deployable bundle schema')
        for name, digest in manifest['files'].items():
            path = confined(bundle, name)
            if not path.is_file() or sha256(path) != digest:
                raise ValueError('Bundle member checksum mismatch: '+name)
        new_resources = json.loads((bundle/'resources.json').read_text())
        if len(new_resources) != 4 or {r['id'] for r in new_resources} != {'1000g_sv','hgsvc3_insdel','hgsvc3_inv','encode'}:
            raise ValueError('Unexpected resources in bundle')
        validation = manifest.get('queryValidation', {})
        if validation.get('status') != 'PASSED' or validation.get('positiveQueries') != 48 or validation.get('negativeQueries') != 1:
            raise ValueError('Server query validation evidence is incomplete')
        old = json.loads(existing_catalog.read_text())
        if isinstance(old, dict):
            old = old['resources']
        replaced = {r['id'] for r in new_resources}
        combined = []
        for item in old:
            if item['id'] in replaced:
                continue
            copy = dict(item)
            if copy.get('available', True):
                path = (existing_root/copy['path']).resolve()
                if not path.is_file():
                    raise ValueError('Existing resource file missing: '+str(path))
                copy['path'] = str(path)
            combined.append(copy)
        new_relative_paths = {}
        for resource in new_resources:
            # resources.json stores paths relative to the bundle root (for
            # example ecc/file.ecc), not relative to bundle/ecc.
            bundled_path = confined(bundle, resource['path'])
            if not bundled_path.is_file():
                raise ValueError('Bundled ECC missing: '+resource['id'])
            new_relative_paths[resource['id']] = resource['path']
            combined.append(resource)
        bundle.rename(destination)
        stage.rmdir()
        for resource in combined:
            if resource['id'] in new_relative_paths:
                resource['path'] = str((destination / PurePosixPath(new_relative_paths[resource['id']])).resolve())
        (destination/'resources-combined.json').write_text(json.dumps(combined, indent=2)+'\n')
        (destination/'LOCAL-TEST-ONLY.txt').write_text(
            'Server-derived resources are overlaid for an isolated local validation.\n'
            'Existing resource paths in resources-combined.json are absolute local paths.\n'
            'This catalog is not a production activation approval.\n')
        return destination
    except Exception:
        # Keep failed staging evidence for inspection; never touch an existing destination.
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--existing-root', type=Path, required=True)
    p.add_argument('--existing-catalog', type=Path, required=True)
    a = p.parse_args()
    result = import_bundle(a.archive, a.destination, a.existing_root.resolve(), a.existing_catalog.resolve())
    print('[IMPORTED_FOR_LOCAL_TEST] '+str(result))
    print('SDFA_ANNOTATION_RESOURCE_ROOT='+str(result/'ecc'))
    print('SDFA_ANNOTATION_CATALOG='+str(result/'resources-combined.json'))


if __name__ == '__main__':
    main()
