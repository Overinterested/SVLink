"""Local GTF transcript/locus indexing for SVLINK reports."""
from __future__ import annotations

import gzip
import contextlib
import re
from collections import defaultdict
from pathlib import Path

_ATTR = re.compile(r'([A-Za-z0-9_.:-]+)\s+"([^"]*)"|([A-Za-z0-9_.:-]+)=([^;\s]+)')


def _attrs(value):
    result = {}
    for match in _ATTR.finditer(value or ""):
        key = match.group(1) or match.group(3)
        val = match.group(2) if match.group(1) else match.group(4)
        result[key] = val
    return result


def _open(path):
    return gzip.open(path, "rt", encoding="utf-8", errors="replace") if str(path).endswith((".gz", ".bgz")) else open(path, encoding="utf-8", errors="replace")


def _key(value):
    return re.sub(r"\.\d+$", "", str(value or ""))


def _segment_kind(start, end, strand, utrs, cds_start, cds_end):
    overlaps = []
    for item in utrs:
        overlap_start = max(start, item["start"])
        overlap_end = min(end, item["end"])
        if overlap_start > overlap_end:
            continue
        explicit = item.get("kind", "").upper()
        if explicit in ("UTR5", "UTR3"):
            kind = explicit
        elif cds_start is None:
            continue
        elif strand == "-":
            kind = "UTR5" if overlap_start > cds_end else "UTR3"
        else:
            kind = "UTR5" if overlap_end < cds_start else "UTR3"
        overlaps.append((overlap_start, overlap_end, kind))
    if cds_start is not None:
        for left, right, kind in ((start, min(end, cds_start - 1), "UTR3" if strand == "-" else "UTR5"),
                                  (max(start, cds_end + 1), end, "UTR5" if strand == "-" else "UTR3")):
            if left <= right:
                overlaps.append((left, right, kind))
    points = {start, end + 1}
    for left, right, _ in overlaps:
        points.update((left, right + 1))
    ordered = sorted(points)
    segments = []
    for left, right in zip(ordered, ordered[1:]):
        if left >= right:
            continue
        kind = "EXON"
        for utr_start, utr_end, utr_kind in overlaps:
            if left >= utr_start and right - 1 <= utr_end:
                kind = utr_kind
                break
        segments.append({"kind": kind, "start": left, "end": right - 1, "length": right - left})
    return segments


def load_gtf(path, source="GENCODE", gene_ids=None):
    """Read a GTF path or a streaming iterable of feature lines."""
    genes = {}
    transcripts = {}
    with _open(Path(path)) if isinstance(path, (str, Path)) else contextlib.nullcontext(path) as stream:
        for line in stream:
            if not line or line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 9:
                continue
            chrom, _, feature, start, end, _, strand, _, attr_text = fields
            try:
                start, end = int(start), int(end)
            except ValueError:
                continue
            attr = _attrs(attr_text)
            gene_id = _key(attr.get("gene_id") or attr.get("gene") or attr.get("gene_name"))
            if gene_ids is not None and gene_id not in gene_ids and attr.get('gene_name') not in gene_ids and attr.get('gene') not in gene_ids:
                continue
            transcript_id = _key(attr.get("transcript_id") or attr.get("transcript"))
            if not gene_id and transcript_id:
                gene_id = transcript_id
            if not gene_id:
                continue
            gene = genes.setdefault(gene_id, {
                "geneId": gene_id, "symbol": attr.get("gene_name") or gene_id,
                "chrom": chrom, "start": start, "end": end, "strand": strand or ".",
                "source": source, "transcripts": []
            })
            gene["start"] = min(gene["start"], start)
            gene["end"] = max(gene["end"], end)
            gene["chrom"] = chrom
            if feature == "gene":
                gene["symbol"] = attr.get("gene_name") or attr.get("gene_symbol") or gene["symbol"]
                gene["strand"] = strand or gene["strand"]
                continue
            if not transcript_id:
                continue
            transcript = transcripts.setdefault(transcript_id, {
                "transcriptId": transcript_id,
                "transcriptName": attr.get("transcript_name") or transcript_id,
                "geneId": gene_id, "chrom": chrom, "start": start, "end": end,
                "strand": strand or ".", "exons": [], "utrs": [], "cds": []
            })
            transcript["start"] = min(transcript["start"], start)
            transcript["end"] = max(transcript["end"], end)
            if feature == "transcript":
                transcript["transcriptName"] = attr.get("transcript_name") or transcript["transcriptName"]
            elif feature == "exon":
                number = attr.get("exon_number")
                transcript["exons"].append({"start": start, "end": end, "number": number})
            elif feature.lower() in ("utr", "five_prime_utr", "three_prime_utr", "5utr", "3utr"):
                kind = {"five_prime_utr": "UTR5", "three_prime_utr": "UTR3", "5utr": "UTR5", "3utr": "UTR3"}.get(feature.lower(), attr.get("utr_type", ""))
                transcript["utrs"].append({"start": start, "end": end, "kind": kind})
            elif feature == "CDS":
                transcript["cds"].append((start, end))
    for transcript_id, transcript in transcripts.items():
        gene = genes.get(transcript["geneId"])
        if not gene:
            continue
        transcript["exons"] = list({(item["start"], item["end"]): item for item in transcript["exons"]}.values())
        transcript["exons"].sort(key=lambda item: (item["start"], item["end"]), reverse=transcript["strand"] == "-")
        cds_start = min((item[0] for item in transcript["cds"]), default=None)
        cds_end = max((item[1] for item in transcript["cds"]), default=None)
        segments = []
        for index, exon in enumerate(transcript["exons"], 1):
            number = exon["number"] or str(index)
            for segment in _segment_kind(exon["start"], exon["end"], transcript["strand"], transcript["utrs"], cds_start, cds_end):
                segment["exonNumber"] = number
                segments.append(segment)
        transcript["segments"] = segments
        transcript.pop("exons", None)
        transcript.pop("utrs", None)
        transcript.pop("cds", None)
        gene["transcripts"].append(transcript)
    for gene in genes.values():
        gene["transcripts"].sort(key=lambda item: (item["start"], item["end"], item["transcriptId"]))
    return genes


def build_indexes(gtf_paths, gene_ids=None):
    result = {}
    for source, path in gtf_paths.items():
        if path and Path(path).is_file():
            result[source] = load_gtf(path, source, set(gene_ids) if gene_ids is not None else None)
    return result


def locus_payload(indexes, gene_id, source="GENCODE", variant=None):
    source_index = indexes.get(source, {})
    key = _key(gene_id)
    gene = source_index.get(key)
    if gene is None:
        for item in source_index.values():
            if item["symbol"] == gene_id:
                gene = item
                break
    if gene is None:
        return None
    payload = dict(gene)
    payload["transcripts"] = [dict(item, segments=[dict(segment) for segment in item["segments"]]) for item in gene["transcripts"]]
    starts = [gene["start"], *(segment["start"] for item in payload["transcripts"] for segment in item["segments"])]
    ends = [gene["end"], *(segment["end"] for item in payload["transcripts"] for segment in item["segments"])]
    if variant:
        same_chrom = str(variant["chrom"]).removeprefix("chr") == str(gene["chrom"]).removeprefix("chr")
        if same_chrom:
            starts += [variant["start"]]
            ends += [variant["end"]]
        payload["selectedSv"] = {
            "id": variant["id"], "chrom": variant["chrom"], "start": variant["start"],
            "end": variant["end"], "type": variant["type"], "length": variant["length"],
            "filter": variant.get("filter"), "af": variant.get("af")
        }
    span = max(1, max(ends) - min(starts) + 1)
    pad = max(1, round(span * 0.05))
    payload["region"] = {"chrom": gene["chrom"], "start": max(1, min(starts) - pad), "end": max(ends) + pad}
    return payload
