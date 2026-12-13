#!/usr/bin/env python3
"""Normalize common annotation resources into contig/start/end TSV rows.

The script deliberately uses only the Python standard library. ECCSorter remains
the authoritative external sort step after this normalization stage.
"""

import argparse
import csv
import gzip
import re
import sys


def open_text(path):
    if path.endswith(".gz") or path.endswith(".bgz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def write_row(output, fields):
    output.write("\t".join(str(value).replace("\t", " ").replace("\n", " ") for value in fields))
    output.write("\n")


def gencode(args):
    attributes = re.compile(r'([A-Za-z0-9_]+) "([^"]*)"')
    output = open(args.output, "w", encoding="utf-8")
    try:
        output.write("contig\tstart\tend\tsource_record_id\tfeature\tgene_id\tgene_name\ttranscript_id\tgene_type\n")
        with open_text(args.input) as source:
            for line in source:
                if not line or line[0] == "#":
                    continue
                fields = line.rstrip("\n").split("\t")
                if len(fields) < 9:
                    continue
                if fields[0].startswith("KI"):
                    continue
                values = {}
                for match in attributes.finditer(fields[8]):
                    values[match.group(1)] = match.group(2)
                feature_id = values.get("exon_id") or values.get("transcript_id") or values.get("gene_id") or "line"
                write_row(output, [fields[0], fields[3], fields[4], feature_id,
                                   fields[2], values.get("gene_id", "."),
                                   values.get("gene_name", "."), values.get("transcript_id", "."),
                                   values.get("gene_type", ".")])
    finally:
        output.close()


def cyto_band(args):
    output = open(args.output, "w", encoding="utf-8")
    try:
        output.write("contig\tstart\tend\tsource_record_id\tband\tstain\n")
        with open_text(args.input) as source:
            for index, line in enumerate(source, 1):
                if not line or line[0] == "#":
                    continue
                fields = line.rstrip("\n").split("\t")
                if len(fields) < 4:
                    continue
                write_row(output, [fields[0], int(fields[1]) + 1, fields[2], index, fields[3], fields[4] if len(fields) > 4 else "."])
    finally:
        output.close()


def clinvar(args):
    output = open(args.output, "w", encoding="utf-8")
    try:
        header = None
        output.write("contig\tstart\tend\tsource_record_id\tvariant_type\tclinical_significance\treview_status\tcondition\traw\n")
        with open_text(args.input) as source:
            for line in source:
                if line.startswith("#"):
                    if line.startswith("#" + "".join([])) and "Chromosome" in line and "Start" in line:
                        header = line.rstrip("\n").lstrip("#").split("\t")
                    continue
                if header is None:
                    continue
                fields = line.rstrip("\n").split("\t")
                if len(fields) != len(header):
                    continue
                row = dict(zip(header, fields))
                assembly = row.get("Assembly", "")
                variant_type = row.get("Type", "")
                if "38" not in assembly and "GRCh38" not in assembly:
                    continue
                lower_type = variant_type.lower()
                if "copy number" not in lower_type and "structural" not in lower_type and "deletion" not in lower_type and "duplication" not in lower_type:
                    continue
                contig = row.get("Chromosome", "")
                start = row.get("Start", "")
                end = row.get("Stop", "") or start
                if not contig or not start or not end or not start.isdigit() or not end.isdigit():
                    continue
                write_row(output, [contig, start, end, row.get("VariationID", "."), variant_type,
                                   row.get("ClinicalSignificance", "."), row.get("ReviewStatus", "."),
                                   row.get("Condition(s)", "."), line.rstrip("\n")])
    finally:
        output.close()


def generic(args):
    output = open(args.output, "w", encoding="utf-8")
    try:
        with open_text(args.input) as source:
            for line_number, line in enumerate(source, 1):
                if not line or line[0] == "#":
                    continue
                fields = line.rstrip("\n").split("\t")
                if max(args.contig, args.start, args.end) >= len(fields):
                    continue
                start = int(fields[args.start]) + (1 if args.zero_based else 0)
                end = int(fields[args.end])
                if end < start:
                    continue
                identifier = fields[args.identifier] if args.identifier >= 0 and args.identifier < len(fields) else line_number
                write_row(output, [fields[args.contig], start, end, identifier, line.rstrip("\n")])
    finally:
        output.close()


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name, function in (("gencode", gencode), ("cytoband", cyto_band), ("clinvar", clinvar), ("generic", generic)):
        item = sub.add_parser(name)
        item.add_argument("--input", required=True)
        item.add_argument("--output", required=True)
        if name == "generic":
            item.add_argument("--contig", type=int, required=True)
            item.add_argument("--start", type=int, required=True)
            item.add_argument("--end", type=int, required=True)
            item.add_argument("--identifier", type=int, default=-1)
            item.add_argument("--zero-based", action="store_true")
    args = parser.parse_args()
    if args.command == "gencode":
        gencode(args)
    elif args.command == "cytoband":
        cyto_band(args)
    elif args.command == "clinvar":
        clinvar(args)
    else:
        generic(args)


if __name__ == "__main__":
    main()
