"""Audit the AnnotSV 3.5.10 AnyOverlap component on all normalised Case 3 queries.

Run with the converted BED, original GCST007517 harmonised TSV.gz, a directory containing the
two pinned AnnotSV Tcl modules, and an output directory. Requires tclsh/bedtools.
"""
import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from bisect import bisect_left
import sys

COMMIT = "2e80f00620d64ed7f58b68ff4c6c92d833246b7e"
QUERIES = ("GCST90933433_DEL_050885", "GCST90933433_DUP_152916")
SOURCES = {
    "AnnotSV-general.tcl": "3c5a448a4ba5abac38e73a4b5f911dc00c6338c8f76d40ec5fddd110b2fe2aaa",
    "AnnotSV-userBED.tcl": "ab7ffe98322d52ae82513faaaa3b4b66a30007231c5aa33f72fd86d4de299147"
}
SNP_SHA = "40d78c9a1f59fb7526758d69532ce71dbbf2c692414e7925df9d99211481b831"
BED_SHA = "57ad4db62b790ee300efe8830590d87df4d3b1e22f71f48e544204a8ae4ef95f"


TCL = r'''source AnnotSV-general.tcl
source AnnotSV-userBED.tcl
set g_AnnotSV(outputDir) [pwd]
set g_AnnotSV(bedFile) [file join [pwd] queries.formatted.sorted.bed]
set g_AnnotSV(fullAndSplitBedFile) $g_AnnotSV(bedFile)
set g_AnnotSV(bedtools) [lindex $argv 0]
set resource [file join [pwd] AnyOverlap points.formatted.sorted.bed]
set g_numberOfAnnotationCol($resource) 2
set fp [open queries.tsv]
while {[gets $fp line] >= 0} {
    lassign [split $line "\t"] chrom start end id kind
    set result [userBEDannotation $resource $chrom $start $end {*}[lrange $argv 1 end]]
    puts "$id\t$result"
}
close $fp
'''


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tsv(rows):
    return "".join("\t".join(map(str, row)) + "\n" for row in rows)


def load_export(exports):
    with gzip.open(exports / "variants.tsv.gz", "rt") as f:
        query = {r["variantKey"]: r["id"] for r in csv.DictReader(f, delimiter="\t")}
    with gzip.open(exports / "matched-source-records.jsonl.gz", "rt") as f:
        source = {r["recordKey"]: int(r["parsedAttributes"]["sourceLine"]) for r in map(json.loads, f)}
    pairs = defaultdict(set)
    with gzip.open(exports / "associations.tsv.gz", "rt") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            assert r["retained"] == "1"
            q, s = query[r["variantKey"]], source[r["recordKey"]]
            assert s not in pairs[q]
            pairs[q].add(s)
    return set(query.values()), pairs


def study_page_pairs(catalog, snp_path, pairs):
    records = json.loads(catalog.read_text())["_embedded"]["associations"]
    keys = set()
    for row in records:
        assert row["accessionId"] == "GCST007517"
        allele, = row["riskAllele"]
        location, = row["locations"]
        chrom, pos = location.split(":")
        keys.add((allele["key"], chrom.removeprefix("chr"), int(pos)))
    if hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest() != "5343a7ad106aba8fb3e05fb5965465e537c6b4706bdcbd7e42d4e0e40eceba45":
        raise ValueError("Study-page keys differ from the 32 records of 12 December 2026")
    with gzip.open(snp_path, "rt") as f:
        selected = {i for i, r in enumerate(csv.DictReader(f, delimiter="\t"), 2)
                    if (r["hm_rsid"], r["hm_chrom"].removeprefix("chr"), int(r["hm_pos"])) in keys}
    hits = sorted((q, i) for q, rows in pairs.items() for i in rows & selected)
    assert len(hits) == 10 and len({q for q, _ in hits}) == 9
    return hits


def compare(bed, snp_path, sources, output, exports, catalog):
    assert sha256(snp_path) == SNP_SHA and sha256(bed) == BED_SHA
    with bed.open() as f:
        queries = sorted((c.removeprefix("chr"), int(s), int(e), q, kind) for c, s, e, q, kind
                         in csv.reader(f, delimiter="\t"))
    assert len(queries) == len({x[3] for x in queries}) == 181761
    with gzip.open(snp_path, "rt") as f:
        points = sorted((r["hm_chrom"].removeprefix("chr"), int(r["hm_pos"]) - 1, int(r["hm_pos"]), i, r["p_value"])
                        for i, r in enumerate(csv.DictReader(f, delimiter="\t"), 2))
    assert len(points) == 131218
    pvalues = {r[3]: r[4] for r in points}
    # Compute an independent coordinate reference. Coordinates are 0-based, end-exclusive.
    by_chrom = defaultdict(list)
    for c, start, end, line, _ in points:
        by_chrom[c].append((start, line))
    pairs = {}
    for c, start, end, query, _ in queries:
        rows = by_chrom[c]
        hits = rows[bisect_left(rows, (start,)):bisect_left(rows, (end,))]
        if hits:
            pairs[query] = {line for _, line in hits}
    if exports:
        ids, observed = load_export(exports)
        assert ids == {x[3] for x in queries} and pairs == observed
    with TemporaryDirectory(prefix="svlink-annotsv-full-") as tmp:
        path = Path(tmp)
        (path / "AnyOverlap").mkdir()
        (path / "AnyOverlap/points.formatted.sorted.bed").write_text(tsv(points))
        # The component caches intervals by their coordinate triple; repeated
        # footprints share results. Map these back to each query ID separately.
        (path / "queries.formatted.sorted.bed").write_text(tsv(sorted({r[:3] for r in queries})))
        (path / "queries.tsv").write_text(tsv(queries))
        (path / "compare.tcl").write_text(TCL)
        for name, digest in SOURCES.items():
            assert sha256(sources / name) == digest
            shutil.copyfile(sources / name, path / name)
        cmd = [shutil.which("tclsh"), "compare.tcl", shutil.which("bedtools")]
        default, uncapped = [list(csv.reader(subprocess.check_output(cmd + opt, cwd=path, text=True).splitlines(),
                                             delimiter="\t")) for opt in ([], ["0"])]
    assert len(default) == len(uncapped) == len(queries)
    summary = defaultdict(Counter)
    omitted, retained = set(), set()
    affected, high_counts = [], Counter()
    repeated_examples = []
    sig = {i for i, p in pvalues.items() if Decimal(p) < Decimal("5e-8")}
    fixtures = {"default": [], "uncapped": []}
    notable = set()
    for (chrom, start, end, q, kind), d, u in zip(queries, default, uncapped):
        assert d[0] == u[0] == q and len(d) == len(u) == 3, (d, u)
        di, dp = [(v.split(";") if v else []) for v in d[1:]]
        ui, up = [(v.split(";") if v else []) for v in u[1:]]
        ids = list(map(int, ui))
        visible = list(map(int, filter(str.isdecimal, di)))
        assert len(set(ids)) == len(ids) and set(ids) == pairs.get(q, set()), q
        assert visible == ids[:51] and ("..." in di) == (len(ui) >= 51)
        assert up == list(dict.fromkeys(pvalues[i] for i in ids))
        assert dp == (up[:51] + ["..."] if len(up) >= 51 else up)
        if len(up) < len(ids) <= 8:
            repeated_examples.append((len(ids), len(up), q, ids, [pvalues[i] for i in ids], up))
        lost = ids[len(visible):]
        for label in ("all", kind):
            s = summary[label]
            s.update({"input_queries": 1, "matched_queries": bool(ids), "pairs": len(ids),
                      "default_reported_ids": len(visible), "default_omitted_ids": len(lost),
                      "queries_with_actual_truncation": bool(lost), "queries_with_ellipsis_no_id_loss": len(ids) == 51,
                      "uncapped_queries_with_fewer_distinct_p_values_than_ids": len(up) < len(ids),
                      "significant_pairs": len(set(ids) & sig), "significant_pairs_omitted": len(set(lost) & sig)})
        high_counts[len(ids)] += 1
        if q in QUERIES:
            notable.add(q)
            for name, row in [("default", d), ("uncapped", u)]:
                fixtures[name].append((q, chrom, start, end, end-start, kind, "full", ".", "NA", row[1]))
        omitted.update(lost)
        retained.update(visible)
        if lost:
            assert len(ids) > 51
            affected.append((q, kind, chrom, start, end, len(ids), len(visible), len(lost), len(set(lost) & sig),
                             ";".join(map(str, lost))))
    assert notable == set(QUERIES)
    totals = summary["all"]
    assert (totals["pairs"], totals["matched_queries"]) == (36096, 7609)
    assert (totals["default_omitted_ids"], totals["queries_with_actual_truncation"]) == (990, 52)
    assert totals["uncapped_queries_with_fewer_distinct_p_values_than_ids"] == 45
    output.mkdir(parents=True, exist_ok=False)
    header = ("AnnotSV_ID", "SV_chrom", "SV_start", "SV_end", "SV_length", "SV_type",
              "Annotation_mode", "Gene_name", "ACMG_class", "GCST007517_source_rows")
    for name, rows in fixtures.items():
        (output / (name + ".tsv")).write_text(tsv([header, *sorted(rows, key=lambda r: QUERIES.index(r[0]))]))
    _, _, example_id, example_rows, example_p, p_field = min(repeated_examples)
    result = {"annotsv_commit": COMMIT, "source_sha256": SOURCES,
              "bedtools_version": subprocess.check_output(["bedtools", "--version"], text=True).strip(),
              "reference_sha256": SNP_SHA, "reference_fields": ["unique source row", "p_value"],
              "coordinate_pairs_verified": True, "svlink_exports_checked": bool(exports), "by_sv_type": summary,
              "distinct_omitted_source_rows": len(omitted), "source_rows_absent_from_all_default_results": len(omitted - retained),
              "affected_queries_min_span_bp": min(r[4] - r[3] for r in affected),
              "affected_queries_median_span_bp": median(r[4] - r[3] for r in affected),
              "affected_queries_max_span_bp": max(r[4] - r[3] for r in affected),
              "max_matches_per_query": max(high_counts),
              "example_of_independent_column_deduplication": {"query_id": example_id, "row_ids": example_rows,
              "p_values_in_row_order": example_p, "uncapped_p_field": p_field}}
    if catalog:
        study_pairs = study_page_pairs(catalog, snp_path, pairs)
        result["study_page_pairs"] = len(study_pairs)
        result["study_page_queries"] = len({q for q, _ in study_pairs})
        (output / "study-page-pairs.tsv").write_text(tsv([("query_id", "source_line"), *study_pairs]))
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    (output / "truncated-queries.tsv").write_text(tsv([("query_id", "type", "chrom", "start0", "end0", "matches",
        "default_ids", "omitted_ids", "omitted_p_lt_5e-8", "omitted_reference_source_lines"),
        *sorted(affected, key=lambda r: (-r[7], r[0]))]))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    if not __debug__:
        sys.exit("Run without -O to enable verification.")
    parser.add_argument("bed", type=Path)
    parser.add_argument("--catalog", type=Path, help="Optional study-page API JSON; checks dated study keys")
    parser.add_argument("--exports", type=Path, help="Optional directory of SVLink exports")
    parser.add_argument("snp_path", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compare(args.bed, args.snp_path, args.sources, args.output, args.exports, args.catalog)
