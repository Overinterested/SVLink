"""Immutable task-local reference details, indexed as independent gzip members."""
import gzip
import hashlib
import json
import re
from pathlib import Path

MAX_RECORD_BYTES = 256 * 1024 * 1024


def record_prefix(key):
    suffix = re.split(r'[:/]', key)[-1]
    return suffix[:2].lower() if re.fullmatch(r'[a-fA-F0-9]{2,}', suffix) else hashlib.sha256(key.encode()).hexdigest()[:2]


class ObjectWriter:
    def __init__(self, root):
        self.root = Path(root)
        self.written = set()

    def put(self, record):
        resource = record['resourceId']
        if not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*', resource):
            raise ValueError('Invalid resource identity')
        relative = 'objects/records/' + resource + '/' + record_prefix(record['recordKey']) + '.jsonl.gz'
        raw = json.dumps(record, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
        if len(raw) > MAX_RECORD_BYTES:
            raise ValueError(
                f'Reference record exceeds byte limit: serializedBytes={len(raw)} limitBytes={MAX_RECORD_BYTES} '
                f'resourceId={resource[:256]!r} recordKey={record["recordKey"][:256]!r}'
            )
        compressed = gzip.compress(raw, compresslevel=1, mtime=0)
        if len(compressed) > MAX_RECORD_BYTES:
            raise ValueError(
                f'Compressed reference member exceeds byte limit: compressedBytes={len(compressed)} '
                f'serializedBytes={len(raw)} limitBytes={MAX_RECORD_BYTES} '
                f'resourceId={resource[:256]!r} recordKey={record["recordKey"][:256]!r}'
            )
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        # Each member can be sought and decompressed without reading its neighbours.
        with path.open('ab' if relative in self.written else 'wb') as stream:
            offset = stream.tell()
            stream.write(compressed)
        self.written.add(relative)
        return {'path': relative, 'offset': offset, 'size': len(compressed),
                'sha256': hashlib.sha256(raw).hexdigest()}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def read_object(root, ref, max_bytes=MAX_RECORD_BYTES):
    root = Path(root).resolve()
    path = (root / ref['path']).resolve()
    if not path.is_relative_to(root / 'objects'):
        raise ValueError('Object path escapes task objects')
    offset, size = int(ref['offset']), int(ref['size'])
    if offset < 0 or size < 1 or size > max_bytes:
        raise ValueError('Invalid object byte range')
    with path.open('rb') as stream:
        stream.seek(offset)
        member = stream.read(size)
    if len(member) != size:
        raise ValueError('Incomplete object member')
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(member)) as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes or hashlib.sha256(raw).hexdigest() != ref['sha256']:
        raise ValueError('Reference object integrity check failed')
    return json.loads(raw)


def compact_record(record, ref):
    keys = ('recordKey', 'resourceId', 'resource', 'resourceLabel', 'recordId', 'recordIdType',
            'release', 'assembly', 'referenceCoordinates', 'referenceType', 'geneId', 'geneSymbol',
            'feature', 'sourceEccRow', 'frequency', 'detailKey', 'detailAsset',
            'associationKind', 'identifierPolicy', 'summaryQueryOrdinal')
    return {**{key: record[key] for key in keys if key in record}, 'objectRef': ref}


def reference_session(repository=None):
    from contextlib import nullcontext
    if repository is None:return nullcontext(None)
    import sys
    local=Path(__file__).resolve().parents[1]/'local'
    if str(local) not in sys.path:sys.path.insert(0,str(local))
    from svlink_local.registry import Registry
    return Registry(repository).detail_session()


def detail_record(root, compact, reader=None):
    from .reference_attributes import present
    if compact.get('sharedRef'):
        if reader is None:raise ValueError('Installed reference repository required for shared details')
        ref=compact['sharedRef']
        return present({**reader.detail(ref['packageDigest'],ref['recordKey']),**compact})
    return present(read_object(root, compact['objectRef']) if compact.get('objectRef') else dict(compact))
