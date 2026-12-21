import contextlib
import gzip
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

VERSION = 'svlink-local/1.0.0'
MAX_LINE = 1024 * 1024
MAX_JSON = 4 * 1024 * 1024
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z')
DIGEST = re.compile(r'[a-f0-9]{64}\Z')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest_value(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def read_json(path, limit=MAX_JSON):
    with Path(path).open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('JSON exceeds byte limit')
    return json.loads(raw, parse_constant=lambda v: (_ for _ in ()).throw(ValueError('Non-finite JSON')))


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(canonical(value)); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def checked_name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value) or 'dbnsfp' in value.lower():
        raise ValueError('Invalid or excluded resource name')
    return value


def checked_digest(value):
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise ValueError('Invalid SHA-256 identity')
    return value


def contained(root, path):
    root = Path(root).resolve()
    path = Path(path).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Path outside managed directory')
    return path


@contextlib.contextmanager
def text_lines(path, max_bytes=2 * 1024**3):
    """Bound decoded bytes and each physical line before allocation."""
    with Path(path).open('rb') as raw:
        compressed = raw.read(2) == b'\x1f\x8b'; raw.seek(0)
        with contextlib.ExitStack() as stack:
            stream = stack.enter_context(gzip.GzipFile(fileobj=raw)) if compressed else raw
            def lines():
                total = 0
                while True:
                    line = stream.readline(MAX_LINE + 1)
                    if not line: break
                    total += len(line)
                    if len(line) > MAX_LINE or total > max_bytes:
                        raise ValueError('Decoded input byte/line limit exceeded')
                    yield line.decode('utf-8', errors='strict').rstrip('\r\n')
            yield lines()


def fsync_directory(path):
    fd=os.open(path,os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def fsync_tree(path):
    for item in Path(path).iterdir():
        if item.is_file():
            with item.open('rb') as stream: os.fsync(stream.fileno())
    fsync_directory(path)
