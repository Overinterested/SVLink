"""Stage local Web resources while preserving verified coordinate-index upgrades."""
import argparse
import hashlib
import json
import os
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def check_resource(source, target, resource_id):
    if not os.path.lexists(target):
        return 'LINK'
    if target.is_file() and os.path.samefile(source, target):
        return 'REUSE'
    try:
        if not target.is_file() or target.is_symlink():
            raise ValueError('目标不是普通文件')
        original_hash = sha256(source)
        target_hash = sha256(target)
        if source.stat().st_size == target.stat().st_size and original_hash == target_hash:
            return 'REUSE_IDENTICAL'
        metadata = json.loads(Path(str(target) + '.coordinate-index.json').read_text())
        backup = Path(str(target) + '.backup')
        verification = metadata['verification']['result']
        build = metadata['build']['result']
        if not (metadata['id'] == resource_id
                and metadata['status'] in {'PUBLISHED', 'SUCCEEDED'}
                and Path(metadata['resolvedSource']).resolve() == target.resolve()
                and Path(metadata['backup']).resolve() == backup.resolve()
                and backup.is_file()
                and metadata['sourceBytes'] == source.stat().st_size == backup.stat().st_size
                and metadata['indexedBytes'] == target.stat().st_size
                and metadata['originalSha256'] == original_hash
                and metadata['indexedSha256'] == target_hash
                and (os.path.samefile(source, backup) or sha256(backup) == original_hash)
                and build['status'] == 'BUILT'
                and verification['status'] == 'PASSED'
                and build['records'] == metadata['records'] == verification['records']
                and verification.get('coordinateIndexExact') is True
                and verification.get('compressedPayloadIdentical') is True):
            raise ValueError('坐标索引清单、备份或校验值不匹配')
        return 'REUSE_INDEXED'
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(
            f'已有资源与源文件不一致，且无法验证为坐标索引升级，拒绝覆盖：{target}\n'
            f'源文件：{source}\n原因：{error}\n'
            '请核对 .ecc.backup 和 .ecc.coordinate-index.json；不要删除源 ECC 或备份。'
        ) from error


def prepare_resources(root, run, check_only=False):
    catalog = json.loads((root / 'data/perf/all-resources-cn405-20261023/catalog.json').read_text())
    if len(catalog) != 19 or len({r['id'] for r in catalog}) != 19:
        raise ValueError('本机测试预期 19 个唯一的区间资源')
    staged, pairs = [], []
    for resource in catalog:
        source = Path(resource['path'])
        model_root = os.environ.get('SVLINK_TEST_GENE_MODELS')
        if model_root and resource['id'] in {'gene', 'refseq'}:
            source = Path(model_root).expanduser().resolve() / (resource['id'] + '.gene-rna.ecc')
            resource = dict(resource, geneModelSchema='svevi-gene-rna/v2')
        if resource['assembly'] != 'GRCh38' or not source.is_file():
            raise ValueError(f'资源缺失或组装不符：{resource["id"]}: {source}')
        target = run / 'resources' / resource['id'] / source.name
        pairs.append((source, target, resource['id']))
        sidecar = Path(str(source) + '.ranges.tsv')
        if sidecar.is_file():
            pairs.append((sidecar, Path(str(target) + '.ranges.tsv'), resource['id']))
        staged.append(dict(resource, path=str(target.relative_to(run / 'resources'))))
    # Check the whole selection before adding any links or replacing the catalog.
    checked = [(src, dst, rid, check_resource(src, dst, rid)) for src, dst, rid in pairs]
    for source, target, resource_id, status in checked:
        if status == 'LINK' and not check_only:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(source, target)
        if target.suffix == '.ecc':
            print(f'[{status}] {resource_id}: {target}', flush=True)
    if not check_only:
        temporary = run / 'catalog.json.partial'
        temporary.write_text(json.dumps(staged, ensure_ascii=False, indent=2) + '\n')
        os.replace(temporary, run / 'catalog.json')
    print(f'[RESOURCES_CHECKED] {len(staged)} resources; checkOnly={check_only}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--run-root', type=Path)
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    try:
        prepare_resources(args.root, args.run_root or args.root / 'data/local-web-test', args.check_only)
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + '\n')
