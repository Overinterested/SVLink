"""Validate a bounded runtime summary and atomically publish its small SQLite index."""
import argparse
import csv
import gzip
import math
import os
from pathlib import Path
import sqlite3

COUNTS = ("source_records", "unique_sites", "scored_records", "missing_records",
          "finite_elements", "nan_elements", "infinite_elements")
FLOATS = ("element_min", "element_mean", "element_max")


def build(source, target, generation, max_bytes=256 * 1024 * 1024):
    source, target = Path(source), Path(target)
    if target.exists():
        raise ValueError("Summary already exists")
    temporary = target.with_name(target.name + ".partial")
    temporary.unlink(missing_ok=True)
    conn = sqlite3.connect(temporary)
    try:
        conn.execute("PRAGMA cache_size=-4096")
        conn.execute("""CREATE TABLE summary (
          variant_key TEXT NOT NULL, sub_event TEXT NOT NULL, ordinal INTEGER UNIQUE NOT NULL, chrom TEXT NOT NULL,
          start INTEGER NOT NULL, end INTEGER NOT NULL, type TEXT NOT NULL, region_kind TEXT NOT NULL,
          source_records INTEGER, unique_sites INTEGER, scored_records INTEGER, missing_records INTEGER,
          finite_elements INTEGER, nan_elements INTEGER, infinite_elements INTEGER,
          element_min REAL, element_mean REAL, element_max REAL, PRIMARY KEY(variant_key,sub_event))""")
        conn.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.executemany("INSERT INTO metadata VALUES (?,?)", [
            ("generation", generation), ("schema", "dbnsfp-context/v2"),
            ("field", "CADD_raw"), ("numericSource", "ecc_projection")])
        rows = 0
        with gzip.open(source, "rt") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                rows += 1
                if rows > 1000000 or int(row["ordinal"]) != rows:
                    raise ValueError("Invalid or oversized input ordinal sequence")
                counts = [int(row[k]) for k in COUNTS]
                if min(counts) < 0 or counts[1] > counts[0] or counts[2] + counts[3] != counts[0]:
                    raise ValueError("Invalid summary counts")
                values = [None if row[k] in ("NA", "null", "", ".") else float(row[k]) for k in FLOATS]
                if counts[4] == 0:
                    if values != [None, None, None]:
                        raise ValueError("Empty score set must have null aggregates")
                elif any(x is None or not math.isfinite(x) for x in values) or not values[0] <= values[1] <= values[2]:
                    raise ValueError("Invalid score aggregates")
                start, end = int(row["start"]), int(row["end"])
                if start < 1 or end < start or len(row["variant_key"]) > 256 or len(row.get("sub_event") or "") > 128:
                    raise ValueError("Invalid query identity or coordinates")
                conn.execute("INSERT INTO summary VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    row["variant_key"], row.get("sub_event") or "", rows, row["chrom"], start, end, row["type"], row["region_kind"],
                    *counts, *values))
                if rows % 1000 == 0:
                    pages = conn.execute("PRAGMA page_count").fetchone()[0]
                    page_size = conn.execute("PRAGMA page_size").fetchone()[0]
                    if pages * page_size > max_bytes:
                        raise ValueError("Summary disk budget exceeded")
        if rows == 0:
            raise ValueError("Empty summary")
        conn.execute("INSERT INTO metadata VALUES ('inputRows',?)", (str(rows),))
        conn.commit()
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Summary integrity check failed")
        conn.close()
        if temporary.stat().st_size > max_bytes:
            raise ValueError("Summary disk budget exceeded")
        os.replace(temporary, target)
    except BaseException:
        conn.close()
        temporary.unlink(missing_ok=True)
        temporary.with_name(temporary.name + "-journal").unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--generation", required=True)
    parser.add_argument("--max-bytes", type=int, default=256 * 1024 * 1024)
    args = parser.parse_args()
    build(args.input, args.output, args.generation, args.max_bytes)
