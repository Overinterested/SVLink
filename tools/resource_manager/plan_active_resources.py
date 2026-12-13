#!/usr/bin/env python3
"""Prepare reviewable candidates from captured server evidence; never activate resources."""
import argparse
import csv
import datetime as dt
import json
from pathlib import Path

from render_resource_snapshot import SnapshotParser
from resource_guidance import usable_release

HERE = Path(__file__).resolve().parent
LOOKUPS = {'mane', 'hgnc', 'gencc', 'gnomad_constraint'}


def component(rid, path):
    name = path.lower()
    if rid == 'dbvar_studies':
        for study in ('nstd102', 'nstd186'):
            if study in name: return study
        return Path(path).stem
    if rid == 'hgsvc_sv': return 'inv' if 'inv' in name else 'insdel'
    if rid == 'clingen_dosage_region': return 'recurrent_cnv' if 'recurrent' in name else 'region'
    return 'main'


def candidates(snapshot, prefer_repair_batch=None):
    if prefer_repair_batch and (Path(prefer_repair_batch).name != prefer_repair_batch or prefer_repair_batch in ('.','..')):
        raise ValueError('Repair batch must be an exact directory name')
    preference_matches = 0
    result = []
    for row in snapshot['resources']:
        if row['resourceId'] == 'dbnsfp': continue
        groups = {}
        for file in row['files']:
            if file['kind'] != 'ecc' or file.get('partial') or not file.get('bytes'):
                continue
            group = component(row['resourceId'], file['path'])
            groups.setdefault(group, []).append(file)
        for group, files in groups.items():
            passed = [f for f in files if f.get('streamAudit', {}).get('status') == 'PASSED']
            def rank(f):
                p = f['path']
                tier = 0 if '/managed/' in p else 1 if '/repairs/' in p else 2 if '/releases/' in p else 3 if '/exports/' in p else 4
                return tier, p
            ordered = sorted(passed, key=rank)
            # Multiple dated versions require explicit choice; no inference that last pathname is newest.
            tiers = [f for f in ordered if rank(f)[0] == rank(ordered[0])[0]] if ordered else []
            selected = tiers[0] if len(tiers) == 1 else None
            selection_reason = 'Unique passed candidate in preferred storage tier' if selected else None
            if prefer_repair_batch:
                preferred = [f for f in ordered if '/repairs/' + prefer_repair_batch + '/' in f['path']]
                if len(preferred)>1: raise ValueError('Multiple passed files in requested batch: '+row['key']+'@'+group)
                if preferred:
                    selected=preferred[0];preference_matches+=1
                    selection_reason='Explicit repair batch: '+prefer_repair_batch
            blockers = []
            if not ordered: blockers.append('NO_PASSED_ECC')
            elif selected is None: blockers.append('MULTIPLE_CANDIDATES_REQUIRE_VERSION_CHOICE')
            metadata = selected.get('metadata', {}) if selected else {}
            release = metadata.get('release')
            if not usable_release(release): blockers.append('SOURCE_RELEASE_UNVERIFIED')
            if row['resourceId']=='gnomad_sv': blockers.append('SOURCE_IDENTITY_REVIEW_REQUIRED')
            fields = set(metadata.get('fieldNames', []))
            rid = row['resourceId']
            if rid in LOOKUPS:
                mode = 'LOOKUP_AUXILIARY'
                blockers.append('RELATION_QUERY_NOT_VALIDATED')
            elif row['category'] == 'conservation':
                mode = 'SCORE_SEPARATE_QUERY'
                blockers.append('SCORE_QUERY_SMOKE_REQUIRED')
            elif row['category'] == 'gene_model':
                mode = 'GENE_MODEL'
                if not fields: blockers.append('GENE_SCHEMA_HEADER_REQUIRED')
                elif not {'feature_type', 'gene_id', 'strand'}.issubset(fields):
                    blockers.append('JSON_GENE_SCHEMA_NEEDS_LOCUS_READER_ADAPTER')
                blockers.append('GENE_MODEL_SCOPE_COMPARISON_REQUIRED')
            else:
                mode = 'INTERVAL'
                if not fields: blockers.append('INTERVAL_SCHEMA_HEADER_REQUIRED')
                elif not {'contig', 'start', 'end', 'attributes'}.issubset(fields) or not fields.intersection({'record_id', 'source_record_id'}):
                    blockers.append('INTERVAL_SCHEMA_INCOMPATIBLE')
            blockers.append('ANNOTATION_SMOKE_REQUIRED')
            result.append(dict(key=row['key']+'@'+group, resourceId=rid, assembly=row['assembly'], component=group,
                mode=mode, candidatePath=selected['path'] if selected else None,
                passedAlternatives=[f['path'] for f in ordered], historicalFailures=[f['path'] for f in files if f.get('streamAudit',{}).get('status')=='FAILED'],
                records=selected.get('streamAudit',{}).get('recordsRead') if selected else None,
                release=release if usable_release(release) else None,
                selectionReason=selection_reason, sourceIdentityVerified=False,
                blockers=blockers, sourceMetadataGaps=row.get('metadataGaps', []),
                auditEvidence=selected.get('streamAudit',{}).get('reportPath') if selected else None,
                activationAllowed=False, defaultSelected=False))
    if prefer_repair_batch and not preference_matches: raise ValueError('No passed files in requested repair batch')
    return dict(schema='sdfa-resource-candidate-plan/v1', generatedAt=dt.datetime.now(dt.timezone.utc).isoformat(),
        preferredRepairBatch=prefer_repair_batch,
        sourceSnapshotId=snapshot['snapshotId'], sourceSnapshotAt=snapshot['generatedAt'], sourceHost=snapshot['host'],
        resources=result, scope='Candidates only, no catalog change, no automatic activation; audit evidence belongs to original server snapshot.')


def write_plan(snapshot, output, prefer_repair_batch=None):
    plan = candidates(snapshot, prefer_repair_batch)
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    (output/'candidate-plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2)+'\n')
    with (output/'candidate-plan.tsv').open('w', newline='', encoding='utf-8') as stream:
        writer=csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(['key','mode','records','release','candidate_path','blockers','alternatives','historical_failures'])
        for row in plan['resources']:
            writer.writerow([row['key'],row['mode'],row['records'],row['release'],row['candidatePath'],
                ';'.join(row['blockers']),';'.join(row['passedAlternatives']),';'.join(row['historicalFailures'])])
    lines=['# 活动资源候选与接入前检查', '',
        '服务器证据时间：'+snapshot['generatedAt']+'；本次仅生成候选清单，没有修改任何活动 catalog。', '',
        '优先选择 managed，其次 repairs、releases；同一优先级出现多个文件时不自动猜版本。不同 dbVar study、HGSVC 类型、ClinGen 子集分别保留。', '',
        'MANE/HGNC/GenCC/constraint 为内部辅助，不作为默认 SV 区间查询资源；dbNSFP 排除。', '',
        '重要兼容性发现：当前 AnnotateEccProgram 的基因图使用 feature_type/gene_id/strand 或原始 GTF 文本；六字段、JSON attributes 的 managed 基因模型需要明确适配后再上线。排序通过不代表基因图兼容。', '',
        '没有 fields 的项只需补采 header，不需再次全量读取 records。所有候选均须实际查询验证，activationAllowed=false。', '',
        '| 资源×组装×子集 | 模式 | 候选记录数 | 待办 |', '| --- | --- | ---: | --- |']
    for row in plan['resources']:
        lines.append('| {} | {} | {} | {} |'.format(row['key'],row['mode'],row['records'] or '待核实', '; '.join(row['blockers'])))
    (output/'candidate-plan.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    return plan


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prefer-repair-batch', help='Explicit passed repair batch directory; never activates resources')
    args=parser.parse_args()
    if args.snapshot.stat().st_size > 64*1024*1024: parser.error('Snapshot exceeds 64 MiB')
    text=args.snapshot.read_text()
    if args.snapshot.suffix.lower()=='.html':
        reader=SnapshotParser(); reader.feed(text); text=''.join(reader.parts)
    value=json.loads(text)
    if value.get('schema')!='sdfa-resource-inventory/v1': parser.error('Unsupported snapshot')
    plan=write_plan(value,args.output,args.prefer_repair_batch)
    print('[CANDIDATES] {} resources; no active catalog changed: {}'.format(len(plan['resources']),args.output/'candidate-plan.tsv'))


if __name__=='__main__': main()
