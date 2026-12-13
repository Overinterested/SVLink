"""Derive next actions from observed files; catalog claims are never live evidence."""
import csv
import json
from pathlib import Path

EXCLUDED_IDS = set()
EXCLUSION_REASON = '用户暂时移出活动注释目录、下载计划和 ECC 审计；保留原文件及历史记录。'
PURPOSE = {
    'population_sv': '提供已报告 SV、来源群体和频率证据；按类型及区间匹配，不能把重叠直接解释为同一等位变异。',
    'population_clinical_sv': '查询研究或临床来源的既有 SV；保留 study、原始 ID 和来源，避免重复计数。',
    'clinical_sv': '提供临床变异断言；关联原始记录、审核等级及证据日期，不以重叠直接判定致病。',
    'dosage': '评估基因或区域的单倍剂量不足、三倍剂量敏感证据；缺失与重复分别解释。',
    'gene_model': '定位基因、转录本、外显子和 CDS；保留组装、版本、链方向及转录本身份。',
    'gene_disease': '以规范化基因 ID 关联疾病、遗传方式和证据，不伪造基因组坐标。',
    'gene_constraint': '将基因或转录本约束指标关联到被 SV 影响的基因；约束不是该 SV 的临床分类。',
    'regulatory': '评估 SV 与调控区域的重叠；靶基因关系和组织信息仅作为候选机制证据。',
    'conservation': '按重叠碱基数加权汇总保守性分数，记录覆盖率；缺失分数不能当作零。',
    'sequence_context': '标记重复、组装缺口等序列背景，辅助解释可比对性及断点不确定性。',
    'sequence_qc': '按读长、单读段或多读段口径解释可比对性；不能据此直接否定变异。',
    'reference': '提供精确的组装序列与 contig 字典；FASTA 保持原生格式，不强制转换为区间 ECC。',
    'gene_dosage': '评估基因的单倍剂量不足和三倍剂量敏感证据；区分缺失/重复、策展证据与预测，保留评分 0/1/2/3/30/40 和未评估状态。',
    'region_dosage': '按重叠区间关联策展的剂量敏感区域及 recurrent CNV；保留病种、证据、原始位置，不能把部分重叠当作完整致病区域。',
    'transcript_mapping': '以 RefSeq/Ensembl 转录本 ID 关联优选转录本，保留版本和适用组装；这是一张关系表。',
    'gene_mapping': '统一基因符号、HGNC 和其他稳定 ID；保留别名和历史名称，防止错误跨库关联。',
    'phenotype': '通过基因、疾病与表型术语关联辅助候选解释；需要匹配具体患者表型，非直接的区间致病标签。',
    'regional_constraint': '按基因组区域关联约束证据，保留训练/来源组装及适用的变异类型。',
    'clinical_snv': '提供区间内已策展的小变异背景；包含致病 SNV 不表示包围它的 SV 致病。',
    'association': '关联统计学证据用于下游研究；当前 GWAS 功能隐藏，关联结果不等同于 SV 因果机制或临床分类。',
}
SPECIAL = {
    'dbnsfp': '使用专用 dbNSFP grouped-v4 读取器，不注册为普通 SV 区间库。GRCh37 明确取 hg19_chr/hg19_pos(1-based)，GRCh38 取 #chr/pos(1-based)；分别审计并生成各自的 ECC context 绑定。绑定 ECC 的 Options 保存代次元数据和坐标块索引，不另需 context manifest/index TSV。参考区域 SNV 背景不等于样本 SNP 或 SV 致病评分，许可须单独确认。',
    'pgg_sv': '尚无已核实的静态全量下载入口。需从官方 Table Browser 导出并保留 freq_*、原始 ID、组装与导出日期，确认坐标制式及频率定义后导入；不能将网页地址当成下载文件。',
    'dgv': '当前转换计划中的坐标制式仍待官方说明确认。可以下载；确认起点和终点语义并保存证据后才能启用转换，不能猜测或自动减一。研究内样本计数不是统一群体 AF。',
    'gnomad_sv': '核对源文件头和校验码：历史 GRCh38 数据中出现 v3 ID，而目录曾写 v4.1。原有文件不能直接改版本标签；GRCh37 r2.1 与 GRCh38 v4.1 也不能当作同一发布。',
    'svafotate_core': '保留 SOURCE、SV_ID 和原始频率字段；与单独的 gnomAD/1000G 存在来源重叠，不能累加为独立证据。',
    'colors_sv': 'CHM13 与 GRCh38 必须分别获取、分别注册；不可将 CHM13 文件混入 GRCh37/GRCh38 注释。',
    'phylop': '旧 releases 已报告 GRCh38 成品，先扫描复用候选；GRCh37 需对应原始数据。十亿级记录逐条审计耗时取决于磁盘吞吐，不能用抽样代替全量结论。',
    'phastcons': '旧 releases 已报告 GRCh38 成品，先扫描复用候选；GRCh37 需对应原始数据。按区间长度加权，不能对压缩段做不加权平均。',
    'gencc': '保留 sgc_id、version_number、提交机构、疾病和遗传方式；与 ClinGen 重叠的断言不能重复计权。',
    'mane': '当前是 GRCh38 MANE 转录本对应表；Independent 表示按 ID 存储，不代表其基因组坐标可直接用于 GRCh37。',
    'gencode': 'GRCh37 使用发布方的 v44lift37 投射版本，GRCh38 使用 v50；需要明确投射来源和版本差异。',
    'enhancerdb2': '用户已确认 BED 0-based、右端不包含。hg19 对应 GRCh37；旧 GRCh38 成品为 liftOver 投射，需保留 chain 摘要、未映射条目和来源坐标。',
    'umap': '目前采集的是 k100 single-read 数据；不能标成任意读长通用 mappability，也不能冒充 multi-read 分数。',
}


def fingerprint(path):
    s = Path(path).stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def usable_release(value):
    return bool(value and value not in ('legacy-source-identity-unverified', 'unknown', 'latest'))


def summarize_metadata(snapshot):
    """Use captured evidence only, including when republishing a remote snapshot offline."""
    files = {f['path']: f for row in snapshot['resources'] for f in row['files']}
    files.update({f['path']: f for f in snapshot.get('unassigned', [])})
    for file in files.values():
        if file['kind'] == 'ecc' and file['name'].endswith(('.raw.ecc', '.unindexed.ecc')):
            file['kind'] = 'intermediate'
        if file['kind'] != 'ecc':
            continue
        meta = file.setdefault('metadata', {})
        audit = file.get('streamAudit', {})
        if audit.get('expectedRecords') is not None:
            meta['records'] = audit['expectedRecords']
            meta['recordsEvidence'] = dict(kind='ECC_HEADER_IN_STREAM_AUDIT', path=audit.get('reportPath'), checkedAt=audit.get('checkedAt'))
        if not usable_release(meta.get('release')) and meta.get('release'):
            meta['buildReleaseLabel'] = meta.pop('release')
    for row in snapshot['resources']:
        ecc = [f for f in row['files'] if f['kind'] == 'ecc']
        row['rawBytes'] = sum(f['bytes'] for f in row['files'] if f['kind'] == 'raw')
        row['eccBytes'] = sum(f['bytes'] for f in ecc)
        releases = sorted({str(f['metadata']['release']) for f in ecc if usable_release(f.get('metadata', {}).get('release'))})
        prior = row.get('observedRelease')
        row['observedRelease'] = releases[0] if len(releases) == 1 else '多版本 (' + str(len(releases)) + ')' if releases else prior if usable_release(prior) else None
        dates = []
        source = row.get('sourceMetadata', {})
        for key in ('sourcePublishedAt', 'releaseDate'):
            if source.get(key): dates.append(dict(value=source[key], kind=key, evidence=row.get('metadataEvidence', [])))
        for f in ecc:
            for key in ('sourcePublishedAt', 'releaseDate'):
                if f.get('metadata', {}).get(key):
                    dates.append(dict(value=f['metadata'][key], kind=key, file=f['path'], evidence=f['metadata'].get('publicationEvidence') or f.get('evidence')))
        row['publicationEvidence'] = dates
        row['publishedAtDisplay'] = '; '.join(sorted({str(x['value']) for x in dates})) or None
        row['metadataGaps'] = []
        if ecc and not all(f.get('metadata', {}).get('records') is not None for f in ecc):
            row['metadataGaps'].append('部分 ECC 没有捕获表头计数；运行 --read-ecc-headers 补采，不必重跑全量审计。')
        if not row['observedRelease']:
            row['metadataGaps'].append('没有可核实的源发布版本；构建批次、文件名和修复标签不能当作已确认源版本。')
        if not dates:
            row['metadataGaps'].append('未捕获官方发布时间；下载时间、HTTP Last-Modified、文件 mtime 和审计时间均单独保留，不代填发布日期。')
    kinds = {}
    for file in files.values():
        item = kinds.setdefault(file['kind'], dict(bytes=0, files=0))
        item['bytes'] += file['bytes']; item['files'] += 1
    snapshot['storageTotals'] = dict(byKind=kinds, totalBytes=sum(f['bytes'] for f in files.values()),
        rawBytes=kinds.get('raw', {}).get('bytes', 0), eccBytes=kinds.get('ecc', {}).get('bytes', 0),
        archiveBytes=sum(f['bytes'] for f in files.values() if f['kind'] == 'raw' and f['name'].endswith(('.tar.gz', '.zip'))),
        partialBytes=sum(f['bytes'] for f in files.values() if f.get('partial')),
        scope='本次扫描范围，按唯一路径汇总；含历史版本、导出副本和未完成文件，原始文件含下载/打包归档；不按内容或硬链接去重，不是活动资源大小。')


def enrich(snapshot, manifest):
    from collection_pipeline import entries
    planned = entries(Path(manifest))
    summarize_metadata(snapshot)
    for row in snapshot['resources']:
        candidates = [p for p in planned if p['id'] == row['resourceId'] and p['assembly'] == row['assembly']]
        row['collectionPlans'] = [dict(release=p['release'], variant=p.get('variant', 'main'),
            url=p['url'], adapter=p['adapter'], coordinates=p['coordinates'],
            blockedReason=p.get('blockedReason'), license=p.get('license')) for p in candidates]
        ecc = [f for f in row['files'] if f['kind'] == 'ecc' and not f['partial'] and not f['empty']]
        audits = [f.get('streamAudit', {}).get('status', 'NOT_AUDITED') for f in ecc]
        row['streamAuditStatus'] = ('FAILED' if 'FAILED' in audits else 'PASSED' if audits and all(s == 'PASSED' for s in audits)
            else 'PENDING' if ecc else 'NO_PUBLISHED_ECC')
        if ecc:
            reason = '发现 {} 个已落盘 ECC；历史成功记录与本次逐条审计是不同证据。'.format(len(ecc))
            action = ('排序或 Options 检查失败：检查逐文件 JSON 的 issues/examples；修复转换后发布新版本，再审计。'
                if 'FAILED' in audits else '全部已发现成品通过当前文件指纹对应的流式审计；再选择活动版本，做组装匹配与 SV 注释冒烟测试。'
                if row['streamAuditStatus'] == 'PASSED' else '先运行 audit_resource_ecc.sh --run；含旧 releases 的候选无需先重复下载。')
        elif row['status'] == 'RAW_PRESENT':
            reason = '发现原始文件，但未发现可审计的已发布 ECC；文件存在本身不能证明下载完整。'
            action = '核对完整下载的 manifest、校验、组装和转换前提后转换；保留已有失败日志。'
        elif row['status'] == 'PARTIAL':
            reason = '发现未完成或空文件；尚不能当作可用注释资源。'
            action = '查看最新下载/转换 operation 日志及进程状态，针对失败原因重试，不覆盖旧记录。'
        else:
            reason = '本次扫描未发现可用 ECC；目录研究记录不等于服务器已下载。'
            action = '先检查旧 releases 和其他已知路径；没有可复用版本时，再获取对应组装的原始文件。'
        if not candidates and not ecc:
            action += ' 当前没有此资源×组装的自动采集适配项，需确认官方文件、许可、坐标/关联键并补适配器；不能直接批量转换。'
        if candidates and any(p.get('blockedReason') or p['coordinates'].startswith('pending') for p in candidates) and not ecc:
            action = SPECIAL.get(row['resourceId'], '') + ' ' + action
        if row['priority'].startswith('DEFERRED'):
            action = '当前暂缓启用；保留计划和历史证据。' + action
        if row['status'] in ('CHECKSUM_MISMATCH', 'ECC_HEADER_FAILED'):
            action = '先解决文件校验或 ECC 表头读取失败；不可发布为可用资源。' + action
        recent = {}
        for operation in sorted(row.get('builds', []), key=lambda o: o.get('startedAt', ''), reverse=True):
            kind = operation.get('kind', 'unknown')
            if kind not in recent:
                recent[kind] = {k: operation.get(k) for k in ('status', 'startedAt', 'exitCode', 'logPath', 'evidencePath', 'error', 'processObservation')}
        row['latestOperationEvidence'] = recent
        passed = sum(s == 'PASSED' for s in audits)
        row['passedEccCount'] = passed
        row['failedEccCount'] = sum(s == 'FAILED' for s in audits)
        if passed and row['failedEccCount']:
            reason += ' 其中 {} 个已通过，{} 个失败；历史失败不否定通过候选。'.format(passed, row['failedEccCount'])
            action = '选择来源明确、组装匹配的已通过成品；失败旧版保留为历史，不重复修复。仍需完成版本与 Web reader 语义验收。'
        row['usageRole'] = '转录本选择辅助' if row['resourceId'] == 'mane' else '基因标识辅助' if row['resourceId'] == 'hgnc' else '基因解释辅助' if row['resourceId'] in ('gencc', 'gnomad_constraint') else '按科学范围选择'
        if row['resourceId'] == 'dbnsfp':
            action = '运行 reenable_dbnsfp.sh：计算节点逐条投影审计、验证 ECCOptions 双索引，并生成自含元数据和坐标索引的 context ECC；缺少 GRCh37 ECC 时从 hg19 坐标列新建。不能使用普通 interval 审计代替。'
            row['usageRole'] = '参考区域 SNV 背景（专用读取器）'
        row['guidance'] = dict(reason=reason, nextAction=action,
            scientificUse=PURPOSE.get(row['category'], '依据此资源的注释层级使用：区间重叠、基因/转录本关联或独立关系表；原始证据含义见收集备注。'),
            caveat=SPECIAL.get(row['resourceId'], row['notes']), catalogNotes=row['notes'],
            implementation='采集适配项已存在' if candidates else '无此资源×组装采集适配项；可能存在历史成品',
            evidence='当前文件系统快照及匹配文件指纹的审计；来源目录说明与历史日志另列，未推测实时远端可达性。')
    return snapshot


def write_report(snapshot, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    columns = ['resource', 'assembly', 'observed_status', 'stream_audit', 'reason', 'scientific_use', 'caveat', 'next_action', 'source_urls', 'license', 'ecc_paths', 'evidence', 'latest_operations']
    rows = []
    for r in snapshot['resources']:
        g = r['guidance']
        rows.append([r['name'], r['assembly'], r['status'], r['streamAuditStatus'], g['reason'], g['scientificUse'],
            g['caveat'], g['nextAction'], '; '.join(p['url'] for p in r['collectionPlans']) or r['sourceUrl'],
            r['licenseStatus'], '; '.join(f['path'] for f in r['files'] if f['kind'] == 'ecc'), str(r.get('metadataEvidence', [])), json.dumps(r['latestOperationEvidence'], ensure_ascii=False)])
    with (output / 'resource-actions.tsv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(columns); writer.writerows(rows)
    lines = ['# 资源状态与下一步', '', '快照时间：' + snapshot['generatedAt'], '',
        '主机：' + snapshot['host'], '', 'dbNSFP：已恢复管理，使用专用 grouped-v4 审计与按组装安装流程。', '',
        'NOT_OBSERVED 是本次扫描未观察到；不等于远端资源不存在。PASSED 只证明所声明的列投影、顺序、记录数和 Options 检查通过，不证明全部属性列无损或注释语义正确。', '']
    for r, values in zip(snapshot['resources'], rows):
        lines += ['## ' + r['key'], '']
        for label, value in zip(columns[2:], values[2:]):
            lines += ['- **' + label + '**：' + str(value)]
        lines.append('')
    (output / 'resource-actions.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
