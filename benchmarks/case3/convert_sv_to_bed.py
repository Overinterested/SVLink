"""Convert the checksum-verified GCST90933433 source to SVLink's typed BED dialect."""
import csv
import gzip
import hashlib
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

if not __debug__ or len(sys.argv) != 3:
    sys.exit("Run without -O: python convert_sv_to_bed.py GCST90933433.tsv.gz NEW_OUTPUT_DIR")
upstream, ev = map(Path, sys.argv[1:])
ev.mkdir(parents=True, exist_ok=False)
source = ev / "GCST90933433.tsv"
if hashlib.sha256(upstream.read_bytes()).hexdigest() != "7926b49204e3f0f702868fd4a9f978e47ef7b8b5f57749e4228e1d0b7c49d88a":
    sys.exit("Unexpected GCST90933433 archive checksum")
source.write_bytes(gzip.decompress(upstream.read_bytes()))
limits = {chrom.removeprefix("chr"): int(n) for chrom, n in (line.split() for line in
          Path(__file__).with_name("GRCh38-autosome.sizes").read_text().splitlines())}

groups, rejected, row_models, row_types, group_models = {}, [], Counter(), Counter(), Counter()
min_p = Decimal(1)
with source.open(newline="") as stream:
    reader = csv.DictReader(stream, delimiter="\t")
    expected = ("chromosome base_pair_start base_pair_end p_value odds_ratio confidence_interval_lower "
                "confidence_interval_upper statistical_model_type sv_type").split()
    if reader.fieldnames != expected:
        raise ValueError(f"Unexpected header: {reader.fieldnames}")
    for line, row in enumerate(reader, 2):
        chrom, kind, model = (row[k] for k in ("chromosome", "sv_type", "statistical_model_type"))
        row_models[model] += 1
        row_types[kind] += 1
        p = Decimal(row["p_value"])
        assert 0 <= p <= 1 and model in ("dominant", "recessive"), (line, row)
        min_p = min(min_p, p)
        start, end = int(row["base_pair_start"]), int(row["base_pair_end"])
        if chrom not in limits or not 1 <= start <= end <= limits[chrom] or kind not in ("DEL", "DUP", "INS"):
            rejected.append((line, chrom, start, end, kind))
            continue
        groups.setdefault((int(chrom), start, end, kind), []).append((line, row))

bed = ev / "GCST90933433.grch38.svlink.bed"
seen, endpoint_same_order, query_types = set(), Counter(), Counter()
with bed.open("w") as outf, (ev / "GCST90933433.query-source-map.tsv.gz").open("wb") as backup, \
     gzip.GzipFile(fileobj=backup, mode="wb", mtime=0) as comp:
    comp.write(("\t".join(["query_id", "source_line"] + expected) + "\n").encode())
    for i, ((chrom, start, end, kind), source_rows) in enumerate(sorted(groups.items()), 1):
        name = f"GCST90933433_{kind}_{i:06d}"
        bed_end = start if kind == "INS" else end
        interval = (chrom, start, bed_end, kind)
        if interval in seen:
            endpoint_same_order[kind] += 1
        seen.add(interval)
        query_types[kind] += 1
        group_models["+".join(sorted(r["statistical_model_type"] for _, r in source_rows))] += 1
        outf.write(f"chr{chrom}\t{start - 1}\t{bed_end}\t{name}\t{kind}\n")
        for line, row in source_rows:
            comp.write(("\t".join([name, str(line), *(row[k] for k in expected)]) + "\n").encode())
with (ev / "excluded-source-rows.tsv").open("w") as f:
    f.write("source_line\tchromosome\tstart\tend\tsv_type\n")
    for row in rejected:
        f.write("\t".join(map(str, row)) + "\n")

audit = dict(sourceSha256=hashlib.sha256(source.read_bytes()).hexdigest(),
             archiveSha256=hashlib.sha256(upstream.read_bytes()).hexdigest(),
             bedSha256=hashlib.sha256(bed.read_bytes()).hexdigest(),
             originalRows=sum(row_models.values()), originalRowsByType=row_types, originalRowsByModel=row_models,
             excludedRows=len(rejected), queryRecords=len(groups), queriesByType=query_types,
             distinctTypedQueryFootprints=len(seen), repeatedFootprintsByType=endpoint_same_order,
             queryModelCombinations=group_models, smallestSourceP=str(min_p),
             maxQuerySpanBp=max(end - start + 1 for _, start, end, _ in seen))
(ev / "conversion-audit.json").write_text(json.dumps(audit, indent=2) + "\n")
print(json.dumps(audit, indent=2))
assert audit["bedSha256"] == "57ad4db62b790ee300efe8830590d87df4d3b1e22f71f48e544204a8ae4ef95f"
