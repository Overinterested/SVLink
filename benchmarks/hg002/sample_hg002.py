#!/usr/bin/env python3
"""Regenerate and verify the five nested SVLink HG002 benchmark inputs."""

import argparse
import gzip
import hashlib
import sys
import tempfile
import zlib
from pathlib import Path

VERSION = "1.0.0"
SEED = 20261207
SIZES = (1000, 3000, 5000, 10000, 20000)
CHROMS = [f"chr{i}" for i in range(1, 23)] + ["chrX", "chrY"]
SOURCE_GZ = "5c366d4da7cc6139d8d0f7c1e1971e94ff815f7a74c8bed514b79ef6bc5a1625"
SOURCE_VCF = "2d5a939da1da49b9b192bf807422e4771bdfeabd3b1ea36cab23dfcfc066ad29"

# SHA-256 of complete VCF text, including the header and terminal LF.
VCF_SHA256 = {
    1000: "54bf8cc826fcdab0a0eaf9840370f2ff1d0c36db87d509306b8c88e67f317e9f",
    3000: "17b5d3304d9cd32a1ff21f366081c765b917a43ea3a1754970cefcd20ec93c27",
    5000: "2f5c1c1d088a0aa27ce826f418cf49171dc09b02726c6c4876c7feda070b014a",
    10000: "157d332ede820e65ca0eac05e13f4b5fb4b0b74d3694771136bada3ac88256c8",
    20000: "c25adb617359061e47dff83c9246c7b63c04b23274db183d39dd4e56b63ca03d",
}
# Reference file hashes also allow a byte-level check of the gzip containers.
FILE_SHA256 = {
    "HG002_10000_SV_test.vcf.gz": "383a5c6c9fd81967ab50360cdb910227bd49a2ce2f63dd44a2523a3c277cf346",
    "HG002_1000_SV_test.vcf.gz": "b17185b15db6d4642a802cfd288bb445b7cae0fdacd6f9b8cf6a8dd79042b3af",
    "HG002_20000_SV_test.vcf.gz": "a3a15104fa2a434395f1331431f67840f1dcbf3194d9f312a90f99b332a61c0e",
    "HG002_3000_SV_test.vcf.gz": "1b716ec86aebabe2da6af326585b26a6eb8d8ffad81d5e7890d2c118c2bbfc18",
    "HG002_5000_SV_test.vcf.gz": "e6a076b35a64e4b0fe17dd10a890db025765521164bf3f66884f592bf603d33a",
    "sampling-counts.tsv": "de341e4cb4f84ae1457631a35ccbf1a9ffb1d250a77a26361f2d2d9506ed844d",
    "source-row-index.tsv": "7b8e3282a947e8feb920108c25de36e21f5c48394e6239e59574ed1daf3d794e",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class JavaRandom:
    """The java.util.Random stream used by the original sampler."""

    multiplier = 0x5DEECE66D
    mask = (1 << 48) - 1

    def __init__(self, seed):
        self.state = (seed ^ self.multiplier) & self.mask

    def next_int(self, bound):
        # nextInt(bound) takes 31 high bits. Reject the incomplete last
        # interval for non-powers of two, as in Java's signed overflow test.
        while True:
            self.state = (self.state * self.multiplier + 11) & self.mask
            bits = self.state >> 17
            if bound & (bound - 1) == 0:
                return (bound * bits) >> 31
            value = bits % bound
            if bits - value + bound - 1 < (1 << 31):
                return value

    def shuffle(self, indices):
        for i in range(len(indices) - 1, 0, -1):
            j = self.next_int(i + 1)
            indices[i], indices[j] = indices[j], indices[i]


def apportion(total, weights):
    """Largest remainders with ties in the supplied order."""
    if total == 0:
        return [0] * len(weights)
    denom = sum(weights)
    parts = [divmod(total * weight, denom) for weight in weights]
    quotas = [q for q, _ in parts]
    order = sorted(range(len(parts)), key=lambda i: (-parts[i][1], i))
    for i in order[:total - sum(quotas)]:
        quotas[i] += 1
    return quotas


def read_source(path):
    compressed = path.read_bytes()
    text = gzip.decompress(compressed)
    if sha256(text) != SOURCE_VCF:
        raise ValueError("Unexpected source VCF. Check the file and its SHA-256 in the README.")
    if sha256(compressed) != SOURCE_GZ:
        print("Source gzip differs, but the decompressed VCF matches.", file=sys.stderr)
    header, records = [], []
    groups = {chrom: {} for chrom in CHROMS}
    for line in text.splitlines(keepends=True):
        if line.startswith(b"#"):
            header.append(line)
            continue
        row = len(records)  # All data records count, including excluded contigs.
        records.append(line)
        fields = line.split(b"\t", 8)
        chrom = fields[0].decode("ascii")
        if chrom in groups:
            svtype = next(item[7:] for item in fields[7].split(b";")
                          if item.startswith(b"SVTYPE=") and len(item) > 7)
            groups[chrom].setdefault(svtype.decode("ascii"), []).append(row)
    return b"".join(header), records, groups


def select(groups, out):
    rng = JavaRandom(SEED)
    chosen = {n: set() for n in SIZES}
    weights = [sum(map(len, groups[c].values())) for c in CHROMS]
    chrom_quotas = {n: apportion(n, weights) for n in SIZES}
    counts = ["contig\tSVTYPE\tsource_count" + "".join(f"\tsample_{n}" for n in SIZES)]
    index = ["contig\tSVTYPE\trecord_indices_zero_based"]
    for c, chrom in enumerate(CHROMS):
        types = sorted(groups[chrom])
        sizes = [len(groups[chrom][t]) for t in types]
        quotas = {n: apportion(chrom_quotas[n][c], sizes) for n in SIZES}
        for t, svtype in enumerate(types):
            rows = groups[chrom][svtype]
            key = f"{chrom}\t{svtype}\t"
            index.append(key + ",".join(map(str, rows)))
            counts.append(key + str(len(rows)) + "".join(f"\t{quotas[n][t]}" for n in SIZES))
            rng.shuffle(rows)  # A single permutation shared by all five sizes.
            for n in SIZES:
                chosen[n].update(rows[:quotas[n][t]])
    for name, lines in (("sampling-counts.tsv", counts), ("source-row-index.tsv", index)):
        (out / name).write_bytes(("\n".join(lines) + "\n").encode("ascii"))
    print(f"Eligible records {sum(weights):,}, strata {len(index) - 1}, seed {SEED}")
    return chosen


def generate(source, destination):
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Please choose a new output directory. {destination} already exists.")
    header, records, groups = read_source(source)
    print(f"SVLink HG002 sampler {VERSION}, Python {sys.version.split()[0]}, "
          f"zlib {zlib.ZLIB_RUNTIME_VERSION}, source records {len(records):,}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        out = Path(temp) / "samples"
        out.mkdir()
        previous = set()
        for n, selected in select(groups, out).items():
            if len(selected) != n or not previous < selected:
                raise ValueError(f"Unexpected size or nesting for {n} records")
            previous = selected
            name = f"HG002_{n}_SV_test.vcf.gz"
            path = out / name
            with path.open("wb") as raw, gzip.GzipFile(
                filename="", fileobj=raw, mode="wb", compresslevel=6, mtime=0
            ) as stream:
                stream.write(header)
                for row in sorted(selected):
                    stream.write(records[row])
            if sha256(gzip.decompress(path.read_bytes())) != VCF_SHA256[n]:
                raise ValueError(f"Decompressed VCF mismatch for {name}")
            print(f"{name}  {n:,} records, VCF SHA-256 verified")

        manifest = []
        for name, expected in sorted(FILE_SHA256.items()):
            digest = sha256((out / name).read_bytes())
            if digest != expected:
                if not name.endswith(".gz"):
                    raise ValueError(f"TSV mismatch for {name}")
                print(f"{name} has different gzip bytes but identical VCF content.", file=sys.stderr)
            manifest.append(f"{digest}  {name}\n")
        (out / "SHA256SUMS").write_bytes("".join(manifest).encode("ascii"))
        out.rename(destination)
    print(f"Verified five VCFs and two TSVs in {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("source", type=Path, help="HG002 ONT/minimap2 cuteSV 2.0.3 .vcf.gz")
    parser.add_argument("destination", type=Path, help="new directory under an existing parent")
    args = parser.parse_args()
    try:
        generate(args.source, args.destination)
    except (OSError, EOFError, ValueError, zlib.error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
