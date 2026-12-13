"""Immutable resource-level gene models, shared by tasks and read one locus at a time."""
import contextlib
import gzip
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time
import warnings

from .locus import load_gtf, locus_payload

SCHEMA = 'svevi-gene-locus/v1'
MAX_MODEL_BYTES = 16 * 1024 * 1024


class AmbiguousGeneLocus(ValueError):
    pass


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def chrom_key(value):
    value = re.sub(r'^chr', '', value.lower())
    return 'm' if value == 'mt' else value


def stable_id(value):
    return re.sub(r'\.\d+$', '', value)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def locate(root, reference):
    if not root or reference.get('schema') != SCHEMA:
        raise ValueError('Shared gene locus store is not configured or has an unsupported schema')
    parts = [reference.get(k, '') for k in ('sourceSha256', 'indexSha256')]
    if any(not re.fullmatch('[a-f0-9]{64}', x) for x in parts):
        raise ValueError('Invalid shared locus identity')
    base = Path(root).resolve()
    folder = base.joinpath(*parts).resolve()
    if not folder.is_relative_to(base):
        raise ValueError('Locus model outside resource store')
    manifest = json.loads((folder / 'manifest.json').read_text())
    if manifest != reference:
        raise ValueError('Pinned locus model version differs from installed version')
    path = folder / 'loci.sqlite'
    if not path.resolve().is_relative_to(folder) or path.stat().st_size != manifest['indexBytes']:
        raise ValueError('Locus index missing or changed')
    return path


class LocusReader:
    def __init__(self, root, reference):
        path = locate(root, reference)
        self.db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        self.db.execute('PRAGMA cache_size=-1024')
        identity = json.loads(self.db.execute('SELECT json FROM metadata').fetchone()[0])
        if any(identity.get(k) != reference.get(k) for k in identity):
            self.db.close()
            raise ValueError('Locus database identity differs from manifest')

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def get(self, key, chrom=None, contigs=None):
        sql = 'SELECT m.model,m.sha256 FROM aliases a JOIN models m ON m.gene_id=a.gene_id AND m.chrom=a.chrom WHERE a.key=?'
        params = [stable_id(key)]
        if chrom:
            sql += ' AND m.chrom_key=?'
            params.append(chrom_key(chrom))
        elif contigs:
            keys = sorted({chrom_key(value) for value in contigs})
            sql += ' AND m.chrom_key IN (' + ','.join('?' for _ in keys) + ')'
            params.extend(keys)
        rows = self.db.execute(sql + ' LIMIT 2', params).fetchall()
        if not rows:
            return None
        if len(rows) != 1:
            raise AmbiguousGeneLocus('Ambiguous gene locus; select an SV on the required contig')
        compressed, digest = rows[0]
        if len(compressed) > MAX_MODEL_BYTES:
            raise ValueError('Locus model exceeds size limit')
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            raw = stream.read(MAX_MODEL_BYTES + 1)
        if len(raw) > MAX_MODEL_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError('Locus model checksum/size mismatch')
        return json.loads(raw)


def install(source, entry, root, command):
    """Scan ECC once at installation; disk grouping keeps memory bounded to one gene."""
    source = Path(source).resolve()
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    source_hash = sha256(source)
    source_dir = root / source_hash
    source_dir.mkdir(exist_ok=True)
    import fcntl
    with (source_dir / '.install.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for existing in sorted(source_dir.glob('*/manifest.json')):
            ref = json.loads(existing.read_text())
            if all(ref.get(k) == entry.get(k) for k in ('assembly', 'release')) and ref.get('source') == entry['label']:
                path = locate(root, ref)
                if sha256(path) != ref['indexSha256']:
                    raise ValueError('Existing gene locus index is corrupted; preserve it and investigate')
                return existing.parent, ref
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix='.install-', dir=source_dir) as temporary:
            stage = Path(temporary)
            spool = sqlite3.connect(stage / 'features.sqlite')
            spool.executescript('PRAGMA journal_mode=OFF; PRAGMA cache_size=-32768; PRAGMA temp_store=FILE; CREATE TABLE features(gene_id TEXT,chrom TEXT,gtf TEXT);')
            count = 0
            try:
                with (stage / 'java.log').open('wb') as log:
                    process = subprocess.Popen(command + ['--dump-gene-features', str(source)], stdout=subprocess.PIPE, stderr=log, text=True)
                    try:
                        for line in process.stdout:
                            gid, chrom, gtf = line.rstrip('\n').split('\t', 2)
                            spool.execute('INSERT INTO features VALUES(?,?,?)', (stable_id(gid), chrom, gtf))
                            count += 1
                            if count % 100000 == 0:
                                spool.commit()
                            if count % 1000000 == 0:
                                print('[gene-locus] sourceFeatures=' + str(count), flush=True)
                        if process.wait() != 0:
                            raise ValueError('ECC feature scan failed: ' + (stage / 'java.log').read_text()[-4000:])
                    finally:
                        process.stdout.close()
                        if process.poll() is None:
                            process.terminate()
                            process.wait()
                if count == 0 or sha256(source) != source_hash:
                    raise ValueError('Empty or changing gene resource')
                spool.execute('CREATE INDEX feature_genes ON features(gene_id,chrom)')
                spool.commit()
                identity = dict(schema=SCHEMA, sourceSha256=source_hash, assembly=entry['assembly'], release=entry.get('release'), source=entry['label'])
                with contextlib.closing(sqlite3.connect(stage / 'loci.sqlite')) as db:
                    db.executescript('PRAGMA cache_size=-8192; CREATE TABLE metadata(json TEXT); CREATE TABLE models(gene_id TEXT,chrom TEXT,chrom_key TEXT,model BLOB,sha256 TEXT,PRIMARY KEY(gene_id,chrom)); CREATE TABLE aliases(key TEXT,gene_id TEXT,chrom TEXT,PRIMARY KEY(key,gene_id,chrom));')
                    db.execute('INSERT INTO metadata VALUES(?)', (canonical(identity).decode(),))
                    models = 0
                    rows = spool.execute('SELECT gene_id,chrom,gtf FROM features ORDER BY gene_id,chrom,rowid')
                    for (gid, chrom), group in itertools.groupby(rows, key=lambda r: r[:2]):
                        index = load_gtf((row[2] + '\n' for row in group), entry['label'])
                        if set(index) != {gid}:
                            raise ValueError('Gene grouping differs from source identities: ' + gid)
                        model = locus_payload({entry['label']: index}, gid, entry['label'])
                        model.update(assembly=entry['assembly'], sourceVersion=entry.get('release'))
                        raw = canonical(model)
                        if len(raw) > MAX_MODEL_BYTES:
                            raise ValueError('Gene model exceeds 16 MiB: ' + gid)
                        db.execute('INSERT INTO models VALUES(?,?,?,?,?)', (gid, chrom, chrom_key(chrom), gzip.compress(raw, compresslevel=1, mtime=0), hashlib.sha256(raw).hexdigest()))
                        for alias in {gid, stable_id(model.get('symbol') or gid)}:
                            db.execute('INSERT INTO aliases VALUES(?,?,?)', (alias, gid, chrom))
                        models += 1
                        if models % 5000 == 0:
                            db.commit()
                            print('[gene-locus] models=' + str(models), flush=True)
                    db.commit()
                    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                        raise ValueError('Gene locus index integrity failure')
            finally:
                spool.close()
            ref = {**identity, 'indexSha256': sha256(stage / 'loci.sqlite'), 'indexBytes': (stage / 'loci.sqlite').stat().st_size, 'models': models, 'sourceFeatures': count}
            target = source_dir / ref['indexSha256']
            (stage / 'manifest.json').write_bytes(canonical(ref) + b'\n')
            report = dict(seconds=time.monotonic()-started, sourcePath=str(source), command=command, sourceFeatures=count, models=models)
            (stage / 'build-report.json').write_bytes(canonical(report) + b'\n')
            (stage / 'features.sqlite').unlink()
            # Rename only after all rows, the final checksum and metadata are closed.
            os.rename(stage, target)
            return target, ref


def materialize(root, references, genes, connection=None):
    """Used only by portable export; server report creation must not call this."""
    indexes = {}
    for source, ref in references.items():
        index = {}
        with LocusReader(root, ref) as reader:
            for gene in genes:
                contigs = None
                if connection is not None and not gene.get('chrom'):
                    contigs = [row[0] for row in connection.execute(
                        'SELECT DISTINCT v.chrom FROM variant_genes g JOIN variants v ON v.variant_key=g.variant_key WHERE g.gene_id=?',
                        (str(gene['id']),))]
                try:
                    model = reader.get(str(gene['id']), gene.get('chrom'), contigs)
                    if model is None and gene.get('symbol'):
                        model = reader.get(str(gene['symbol']), gene.get('chrom'), contigs)
                except AmbiguousGeneLocus:
                    warnings.warn('Ambiguous portable gene locus: {} / {}; no model selected'.format(ref['source'], gene['id']))
                    continue
                if model is not None:
                    index[model['geneId']] = model
        indexes[ref['source']] = index
    return indexes
