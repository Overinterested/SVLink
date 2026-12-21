#!/usr/bin/env python3
"""Package one fully verified sites-only ECC batch without changing resources."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile

ITEMS = [
    ('1000g_sv', '1000G_SV_freezeV3_GRCh38.ecc', 'known_sv', '1000G SV'),
    ('hgsvc3_insdel', 'HGSVC3_INSDEL_GRCh38.ecc', 'known_sv', 'HGSVC3 INS/DEL'),
    ('hgsvc3_inv', 'HGSVC3_INV_GRCh38.ecc', 'known_sv', 'HGSVC3 INV'),
    ('encode', 'ENCODE_cCRE_GRCh38.ecc', 'regulatory', 'ENCODE cCRE'),
]


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('/srv/svlink/resources'))
    p.add_argument('--derived', type=Path, required=True)
    p.add_argument('--output', type=Path)
    a = p.parse_args()
    root, derived = a.root.resolve(), a.derived.resolve()
    output = (a.output or root/'exports'/('sites-only-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.tar.gz')).resolve()
    if output.exists() or Path(str(output)+'.partial').exists():
        p.error('Archive already exists; use a new output filename')
    status = json.loads((derived/'status.json').read_text())
    if len(status) != len(ITEMS) or any(x.get('status') != 'SUCCEEDED' for x in status):
        p.error('Derived batch must contain four SUCCEEDED resources')
    query_path = next((derived/name for name in ('query-validation/validation.json',)
                       if (derived/name).is_file()), None)
    if query_path is None:
        candidates = sorted(derived.glob('query-validation-*/validation.json'))
        query_path = candidates[-1] if candidates else None
    if query_path is None:
        p.error('Missing query-validation/validation.json')
    query = json.loads(query_path.read_text())
    if query.get('status') != 'PASSED' or query.get('positiveQueries') != 48 or query.get('negativeQueries') != 1:
        p.error('Query validation is not the expected 48-positive/1-negative PASSED result')
    by_id = {x['resource']: x for x in status}
    if set(by_id) != {x[0] for x in ITEMS}:
        p.error('Unexpected resource set in status.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp)/'sites-only-resource-bundle'
        (stage/'ecc').mkdir(parents=True)
        (stage/'evidence').mkdir()
        resources, files = [], {}
        for rid, filename, category, label in ITEMS:
            record = by_id[rid]
            source = Path(record['path']).resolve()
            if source != (derived/rid/filename).resolve() or not source.is_file():
                p.error('Unexpected or missing derived path for '+rid)
            manifest = json.loads((derived/rid/'manifest.json').read_text())
            audit = json.loads((derived/rid/'audit.json').read_text())
            stats = json.loads(Path(str(source)+'.stats.json').read_text())
            audited_records = audit.get('recordsRead', audit.get('expectedRecords'))
            if (audit.get('status') != 'PASSED' or audit.get('scanComplete') is not True
                    or audit.get('rangeCheck') != 'PASSED' or audited_records != record['records']):
                p.error('Content audit mismatch for '+rid)
            if (stats.get('records') != record['records'] or manifest.get('sourceIdentityVerified') is not False
                    or manifest.get('publicDeploymentEnabled') is not False):
                p.error('Stats/source identity check failed for '+rid)
            relative = Path('ecc')/filename
            target = stage/relative
            shutil.copy2(source, target)
            resources.append(dict(id=rid, label=label, assembly='GRCh38', release=manifest.get('release'),
                category=category, path=relative.as_posix(), available=True, defaultSelected=False,
                sourceIdentityVerified=False, provenance='source identity unverified; validation bundle only'))
            evidence_dir = stage/'evidence'/rid
            evidence_dir.mkdir()
            for name, origin in [('manifest.json', derived/rid/'manifest.json'),
                                 ('audit.json', derived/rid/'audit.json'),
                                 ('stats.json', Path(str(source)+'.stats.json'))]:
                shutil.copy2(origin, evidence_dir/name)
                files[str((evidence_dir/name).relative_to(stage))] = digest(evidence_dir/name)
            operation_dir = derived/rid/'operations'
            if operation_dir.is_dir():
                shutil.copytree(operation_dir, evidence_dir/'operations')
                for item in sorted((evidence_dir/'operations').glob('*.json')):
                    files[str(item.relative_to(stage))] = digest(item)
            files[relative.as_posix()] = digest(target)
        (stage/'resources.json').write_text(json.dumps(resources, indent=2)+'\n')
        shutil.copy2(query_path, stage/'evidence/query-validation.json')
        files['resources.json'] = digest(stage/'resources.json')
        files['evidence/query-validation.json'] = digest(stage/'evidence/query-validation.json')
        audit_dir = root/'management/ecc-audits'/('sites-only-'+derived.name)
        if audit_dir.is_dir():
            shutil.copytree(audit_dir, stage/'evidence/registered-audits')
            for item in sorted((stage/'evidence/registered-audits').rglob('*')):
                if item.is_file(): files[str(item.relative_to(stage))] = digest(item)
        manifest = dict(schema='sdfa-sites-only-bundle/v1', createdAt=dt.datetime.now(dt.timezone.utc).isoformat(),
            host=os.uname().nodename, sourceBatch=str(derived), queryValidation=query,
            resourceCount=len(resources), resources=resources, files=files,
            productionActivation=False, dbnsfpIncluded=False)
        (stage/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        archive_partial = Path(str(output)+'.partial')
        with tarfile.open(archive_partial, 'w:gz') as tar:
            tar.add(stage, arcname=stage.name)
        archive_partial.replace(output)
    archive_hash = digest(output)
    Path(str(output)+'.sha256').write_text('{}  {}\n'.format(archive_hash, output.name))
    print('[PACKAGED] '+str(output))
    print('[SHA256] '+archive_hash)


if __name__ == '__main__':
    main()
