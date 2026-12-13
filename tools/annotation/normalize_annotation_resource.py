#!/usr/bin/env python3
"""Normalize VCF/BED/tabular annotation resources for SDFA resource-build."""
import argparse
import gzip
import re
import sys
from pathlib import Path

def open_text(path):
    return gzip.open(path, "rt", encoding="utf-8", errors="replace") if str(path).endswith((".gz", ".bgz")) else open(path, encoding="utf-8", errors="replace")

def info_map(value):
    out = {}
    for item in value.split(";"):
        if not item:
            continue
        key, sep, val = item.partition("=")
        out[key] = val if sep else "true"
    return out

def clean(value):
    return str(value).replace("\t", " ").replace("\n", " ").replace("\r", " ")

def emit(out, contig, start, end, identifier, raw):
    try:
        start, end = int(start), int(end)
    except (TypeError, ValueError):
        return False
    if not contig or start < 1 or end < start:
        return False
    out.write("\t".join(map(clean, (contig, start, end, identifier or ".", raw))) + "\n")
    return True

def vcf(args):
    written = skipped = 0
    with open_text(args.input) as source, open(args.output, "w", encoding="utf-8") as out:
        for line in source:
            if not line or line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 8:
                skipped += 1
                continue
            contig, pos, identifier, ref, alts = fields[:5]
            info = fields[7]
            info_values = info_map(info)
            for alt_index, alt in enumerate(alts.split(","), 1):
                if getattr(args, "sv_only", False) and not is_structural(info_values, alt):
                    skipped += 1
                    continue
                end = info_values.get("END")
                if not end:
                    svlen = info_values.get("SVLEN", "").split(",")[0]
                    try:
                        end = int(pos) + max(1, abs(int(svlen))) - 1
                    except ValueError:
                        end = pos
                rid = (identifier if identifier and identifier != "." else f"line_{written + skipped + 1}") + f":ALT{alt_index}"
                if emit(out, contig, pos, end, rid, line.rstrip("\n")):
                    written += 1
                else:
                    skipped += 1
    print(f"[normalize-vcf] records={written} skipped={skipped}", file=sys.stderr)

def is_structural(info_values, alt):
    normalized = {str(key).upper(): str(value).lower() for key, value in info_values.items()}
    info_text = " ".join(normalized.values())
    structural_words = ("copy_number", "structural_variant", "deletion", "duplication",
                        "inversion", "insertion", "cnv", "large_deletion", "large_duplication")
    return (alt.startswith("<") or "[" in alt or "]" in alt or
            any(key in normalized for key in ("SVTYPE", "SVLEN", "END")) or
            any(word in info_text for word in structural_words))

def filter_vcf(args):
    kept = skipped = 0
    with open_text(args.input) as source, open(args.output, "w", encoding="utf-8") as out:
        for line in source:
            if line.startswith("#"):
                out.write(line)
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 8:
                skipped += 1
                continue
            info_values = info_map(fields[7])
            if any(is_structural(info_values, alt) for alt in fields[4].split(",")):
                out.write(line)
                kept += 1
            else:
                skipped += 1
    print(f"[filter-vcf-sv] records={kept} skipped={skipped}", file=sys.stderr)

def bed(args):
    written = skipped = 0
    with open_text(args.input) as source, open(args.output, "w", encoding="utf-8") as out:
        for line_number, line in enumerate(source, 1):
            if not line.strip() or line.startswith(("#", "track", "browser")):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) <= max(args.contig_col, args.start_col, args.end_col):
                skipped += 1
                continue
            identifier = fields[args.id_col] if args.id_col >= 0 and len(fields) > args.id_col else f"line_{line_number}"
            start = int(fields[args.start_col]) + 1 if fields[args.start_col].isdigit() else None
            if emit(out, fields[args.contig_col], start, fields[args.end_col], identifier, line.rstrip("\n")):
                written += 1
            else:
                skipped += 1
    print(f"[normalize-bed] records={written} skipped={skipped}", file=sys.stderr)

def tabular(args):
    written = skipped = 0
    header = None
    with open_text(args.input) as source, open(args.output, "w", encoding="utf-8") as out:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            fields = line.rstrip("\n").split("\t")
            if header is None:
                candidate = line.lstrip("#").rstrip("\n").split("\t")
                lower = [re.sub(r"[^a-z0-9]", "", x.lower()) for x in candidate]
                if any(x in lower for x in ("chromosome", "chrom", "contig", "seqname")) and any(x in lower for x in ("start", "startposition")):
                    header = lower
                    continue
                if line.startswith("#"):
                    continue
                header = []
            if header:
                lower = header
                def find(names):
                    for name in names:
                        if name in lower:
                            return lower.index(name)
                    return -1
                c = find(("chromosome", "chrom", "contig", "seqname", "chr"))
                s = find(("start", "startposition", "chromosomestart", "pos"))
                e = find(("end", "stop", "endposition", "chromosomeend"))
                i = find(("id", "accession", "variantid", "regionid", "geneid"))
                if min(c, s, e) < 0:
                    skipped += 1
                    continue
                identifier = fields[i] if i >= 0 and i < len(fields) else f"line_{line_number}"
                if emit(out, fields[c], fields[s], fields[e], identifier, line.rstrip("\n")):
                    written += 1
                else:
                    skipped += 1
            else:
                skipped += 1
    print(f"[normalize-table] records={written} skipped={skipped}", file=sys.stderr)

def main():
    parser = argparse.ArgumentParser()
    # Python 3.6 does not support required=True on subparsers.
    sub = parser.add_subparsers(dest="kind")
    for name, fn in (("vcf", vcf), ("filter-vcf", filter_vcf), ("bed", bed), ("table", tabular)):
        p = sub.add_parser(name)
        p.add_argument("--input", required=True)
        p.add_argument("--output", required=True)
        if name == "bed":
            p.add_argument("--id-col", type=int, default=3)
            p.add_argument("--contig-col", type=int, default=0)
            p.add_argument("--start-col", type=int, default=1)
            p.add_argument("--end-col", type=int, default=2)
        if name == "vcf":
            p.add_argument("--sv-only", action="store_true")
        p.set_defaults(fn=fn)
    args = parser.parse_args()
    if not args.kind:
        parser.error("a resource kind is required: vcf, filter-vcf, bed, or table")
    args.fn(args)

if __name__ == "__main__":
    main()
