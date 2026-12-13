#!/usr/bin/env python3
"""Review bounded ECC samples; no ECC mutation and no full-data acceptance."""
import argparse
import collections
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'result_export'))
from report_quality import parse_reference


def inspect(path):
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    counts = collections.Counter()
    info_keys = set()
    formats = collections.Counter()
    sample_columns = []
    examples = []
    original_chars = trimmed_chars = 0
    for row in rows:
        fields = {k.rsplit('.', 1)[-1]: v for k, v in row['fields'].items()}
        raw = fields['attributes']
        wrapper = raw.split('\t', 4)
        if len(wrapper) != 5:
            raise ValueError('Unrecognized embedded source wrapper: '+str(path))
        chrom, start, end, rid, source = wrapper
        if (chrom, int(start), int(end), rid) != (
                fields['contig'], fields['start'], fields['end'], fields['source_record_id']):
            counts['wrapperCoordinateOrIdentityMismatch'] += 1
        original_chars += len(raw)
        parts = source.split()
        is_bed = len(parts) == 10 and parts[1].isdigit() and parts[2].isdigit() and parts[3] == rid
        if is_bed:
            counts['bedRecords'] += 1
            counts['bed0ToInclusiveMatches'] += int(int(parts[1])+1 == int(start) and int(parts[2]) == int(end))
            counts['cCREClassPresent'] += int(bool(parts[9]))
            parsed, ref = parse_reference(raw, rid)
            counts['legacyParserEmptyAttributes'] += int(not parsed)
            info_keys.update(('bedName', 'score', 'strand', 'thickStart', 'thickEnd', 'itemRgb', 'cCREClass'))
            trimmed_chars += len(raw)
            examples.append(dict(recordIndex=row['recordIndex'],recordId=rid,chrom=chrom,start=int(start),end=int(end),
                                 sourceFormat='BED9+1',cCREClass=parts[9]))
            continue
        if len(parts) < 8 or not parts[1].isdigit() or parts[0] != chrom:
            raise ValueError('Unrecognized embedded VCF: '+str(path))
        counts['vcfRecords'] += 1
        counts['embeddedVcfPosMatchesEccStart'] += int(int(parts[1]) == int(start))
        info = dict(token.split('=', 1) if '=' in token else (token, True)
                    for token in parts[7].split(';') if token and token != '.')
        info_keys.update(info)
        for key in ('AF', 'AC', 'AN', 'END', 'SVTYPE', 'SAMPLE'):
            counts['recordsWith'+key] += int(key in info)
        if str(rid).startswith('gnomAD-SV_v3_'):
            counts['gnomadV3StyleIds'] += 1
        if len(parts)>8:
            counts['recordsWithFormat'] += 1
            formats[parts[8]] += 1
            sample_columns.append(max(0, len(parts)-9))
        trimmed_chars += len('\t'.join(wrapper[:4]))+1+len('\t'.join(parts[:8]))
        parsed, reference = parse_reference(raw, rid)
        counts['legacyParserRecognizedReference'] += int(reference is not None)
        final_key = parts[7].split(';')[-1].split('=', 1)[0]
        if final_key in info:
            if final_key not in parsed:
                counts['legacyParserDroppedLastInfo'] += 1
            elif str(parsed[final_key]) != str(info[final_key]):
                counts['legacyParserContaminatedLastInfo'] += 1
        if info.get('SVTYPE') == 'INS':
            counts['insertions'] += 1
            counts['insertionsWithSpanLongerThanAnchor'] += int(int(end)>int(start))
        examples.append(dict(recordIndex=row['recordIndex'],recordId=rid,chrom=chrom,start=int(start),end=int(end),
                             sourceFormat='VCF',type=info.get('SVTYPE'),AF=info.get('AF'),AC=info.get('AC'),
                             AN=info.get('AN'),END=info.get('END'),SVLEN=info.get('SVLEN'),
                             formatPresent=len(parts)>8,sampleColumns=max(0,len(parts)-9)))
    return dict(file=path.name,sampledRecords=len(rows),counts=dict(counts),attributeKeys=sorted(info_keys),
                formats=dict(formats),sampleColumnRange=[min(sample_columns),max(sample_columns)] if sample_columns else None,
                sampleAttributeChars=original_chars,firstEightVcfColumnsChars=trimmed_chars,
                estimatedSampleCharsRemoved=max(0,original_chars-trimmed_chars),examples=examples)


def review(root, output):
    plan = json.loads((root/'candidates/candidate-plan.json').read_text())
    chosen = [r for r in plan['resources'] if r.get('selectionReason', '').startswith('Explicit repair batch:')]
    if len(chosen) != 7:
        raise ValueError('Expected seven explicitly selected repair candidates')
    resources = [inspect(p) for p in sorted(root.glob('*.samples.jsonl'))]
    if len(resources) != 7 or sum(r['sampledRecords'] for r in resources) != 84:
        raise ValueError('Expected seven resources / 84 provided samples')
    for r in chosen:
        if '/repairs/audit-sort-20261020T010031Z-32365de7/' not in r['candidatePath'] or r['activationAllowed']:
            raise ValueError('Unexpected candidate selection or activation')
    output.mkdir(parents=True, exist_ok=True)
    result = dict(schema='sdfa-attribute-sample-review/v1',sourceDirectory=str(root.resolve()),
                  sourceSnapshotAt=plan['sourceSnapshotAt'],sourceHost=plan['sourceHost'],
                  scope='84 deterministic first/middle/last/contig-boundary samples; not random or full-data validation',
                  explicitlySelectedCandidates=chosen,resources=resources)
    (output/'sample-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    lines=['# ECC 属性样本审核', '', '仅审核提供的 84 条确定性样本，不证明全量属性无损、发布身份或查询正确。', '',
           '| 资源样本 | 条数 | 含 FORMAT | 样本列范围 | 旧解析器污染最后 INFO 值 | 丢失最后 INFO | 空属性 |',
           '| --- | ---: | ---: | --- | ---: | ---: | ---: |']
    for r in resources:
        c=r['counts']
        lines.append('| {} | {} | {} | {} | {} | {} | {} |'.format(
            r['file'],r['sampledRecords'],c.get('recordsWithFormat',0),r['sampleColumnRange'] or '无',
            c.get('legacyParserContaminatedLastInfo',0),c.get('legacyParserDroppedLastInfo',0),
            c.get('legacyParserEmptyAttributes',0)))
    lines += ['', '数据与逐样本概要在 sample-review.json；未在报告复写 GT 或样本标识内容。', '']
    (output/'sample-review.md').write_text('\n'.join(lines))
    print('[REVIEWED] resources={} samples={} report={}'.format(len(resources),sum(r['sampledRecords'] for r in resources),output/'sample-review.md'))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();review(args.input,args.output)


if __name__=='__main__':main()
