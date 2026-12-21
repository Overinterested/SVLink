# ECC 全量流式审计与逐资源行动清单

## 在服务器运行

解压工具包到 `/srv/svlink/resources/script/resource_manager/` 后，在 resources 目录执行：

```bash
nohup bash script/resource_manager/audit_resource_ecc.sh \
  --root /srv/svlink/resources \
  --java java17 --javac javac --heap 512m --run \
  > managed-ecc-audit.log 2>&1 &
```

默认 jar 为 `resources/runtime/ecc-alpha-5.1.jar`；可使用 `--jar /absolute/path/ecc-alpha-5.1.jar` 指定。需要匹配的 Java/Javac 17；不需要 conda、网络、bigWigInfo 或 gzip -t。删除 `--run` 则仅生成计划和管理快照，不扫描 record。

默认逐个审计 root 下所有发布路径中的 ECC，包括旧 releases 和 managed 的不同历史成品，并非只看 latest-build.json。跳过 `.building`、空文件、work 目录、`.raw.ecc`、`.unindexed.ecc` 和 dbNSFP；文件均保留在原处。历史失败/临时文件仍在管理页显示。可以用 `--only clinvar_sv,gnomad_sv` 限定资源，但没有限定才会包含未能自动识别的 ECC。未识别的坐标 schema 会报错，不会被当作通过。

## 检查含义

1. 使用 ECCInputOption 仅选择唯一的 contig/start/end，以及可选 contig_rank，然后 ECCReader 逐条读取。其他属性列不解码、不存入内存。
2. contig 不能在离开其分组后再次出现；同一 contig 按 `(start,end)` 升序，允许完全相同坐标的多条记录。
3. 如有 contig_rank，要求同 contig 恒定，跨 contig 按 `(rank,contig)` 非降序，与现有转换器一致；无 rank 时不凭名称猜测 chr1/chr10 的顺序。
4. 计数使用 long。比对表头 numOfRecords，以及存在时的 RESOURCE_RECORD_COUNT。
5. 必须在 **ECC Options 内部**找到 RESOURCE_RECORD_RANGES，不能以旁边的 TSV 代替。内容必须精确等于观测到的每个 contig 的 `first-last`（记录索引从 0 开始，两端包含）。验证每个范围首尾的 seek。
6. lookup-source-json-v1 类型的 HGNC/GenCC/MANE/constraint 等关系表逐条检查非空 key 和记录数；坐标顺序、contig ranges 标为 NOT_APPLICABLE。

每条问题累计数量，错误例子最多保留 20 条；常驻状态为前一条坐标、contig 集合及每个 contig 两个 long 索引，加上 ECC 库的块缓存和 schema。512 MiB 为 Java 堆上限，进程 RSS 包含非堆内存，不能把二者等同。运行条件、耗时、CPU 和峰值 RSS 通过原有 record_operation.py 记录（Linux 使用 GNU time）。十亿级保守性记录依然全部读取，运行时间取决于服务器磁盘吞吐，不能从少量本地测试推算总时长。

PASSED 证明列投影、顺序、记录计数和范围检查通过，不代表全部属性列无损、来源许可已确认、科学语义已验证，或已被 Web server 自动启用。审计不改写 ECC 或补写缺失 Options；失败后应修复转换流程、发布新成品并重新检查，保留旧版证据。

## 输出与管理页

- `management/ecc-audits/<run>/summary.json`：运行状态和逐文件报告索引；中断标记 INTERRUPTED。
- `management/ecc-audits/<run>/0000.json` 等：文件指纹、选读字段、实读记录数、排序/范围结果、错误数量和示例。
- `management/ecc-audits/<run>/0000-operations/`：日志、进程内存及运行条件。
- `management/report/index.html`：更新的独立管理页面，资源详情展示状态原因、科学用途、限制、源地址和下一步；文件详情展示全量审计。
- `management/report/resource-actions.tsv` 和 `resource-actions.md`：所有活动资源×组装的详细清单，包括当前尚无适配器的研究资源。

每个文件完成即保存 JSON；审计结束或中断时更新页面。不要用 kill -9 结束主进程，强制终止无法写入最终状态；未产生报告的文件始终视为未审计。相同 root 禁止并发审计，但仍应避免其他任务改写 ECC；前后文件指纹发生改变则判失败，后续扫描也不会复用变化前的通过结论。指纹不是新的 MD5/SHA256；可另运行 update_resource_inventory.sh --hash missing 计算尚缺摘要。

主日志会写出当前正在审计的文件及 `log-directory`。大文件的每千万条进度在该目录的 `*.log` 中；可以用 `tail -f` 查看。审计出错也会继续检查后续文件，最后汇总并返回非零退出码。

需要独立刷新页面时：

```bash
bash script/resource_manager/update_resource_inventory.sh
```

在 Mac 本地运行，替换 HOST 为你已配置的服务器 SSH 主机名：

```bash
scp HOST:/srv/svlink/resources/management/report/index.html ~/Desktop/resource-inventory.html
scp HOST:/srv/svlink/resources/management/report/resource-actions.tsv ~/Desktop/resource-actions.tsv
```

页面是该采集时间的完整离线快照，可直接浏览器打开；实时服务器状态需服务器再次扫描后重新拉取，或沿用 pull_resource_inventory.sh 的同步方式。

## 当前已知情况与下一步

这些是用户截至 2026-10-19 提供的运行日志，尚不是本次服务器审计实测：core 19 项、genes 4 项、context 8 项、regulatory 2 项，共 33 个转换项已经报告成功。此次先做流式审计，再决定活动版本，不必先重跑所有转换。

| 待处理项 | 已知原因与下一步 |
| --- | --- |
| PGG.SV GRCh37 / GRCh38 | 两个 managed 下载尚无成功记录；没有经过核实的静态全量文件。官方 Table Browser 导出、确认坐标和许可、保留所有 freq_* 与原始身份后再接入。 |
| gnomAD GRCh37 / GRCh38 | 两个 managed 下载尚无成功指针，不代表旧 releases 无文件。先审计旧成品和原始 VCF header，解决 v3 ID/v4.1 目录标签差异；GRCh37 r2.1 单独处理。 |
| CoLoRS CHM13 | GRCh38 已成功不代表 CHM13 已完成。获取 CHM13 对应文件；只用于 CHM13 输入。 |
| SVAFotate GRCh38 | 尚无 managed 成功下载指针；核对原始文件或完成该项下载，转换时保留 SOURCE，避免与 gnomAD 等重复计权。 |
| DGV GRCh37 / GRCh38 | 尚无 managed 成功下载指针，且计划坐标仍 pending。获取官方坐标说明并记录后才允许转换，不猜坐标。 |
| phyloP/phastCons GRCh38 | 旧 releases 已报告成功，先扫描旧成品而非再次制造数十亿记录。与 managed 计划快照是否同版本另核实。 |
| phyloP/phastCons GRCh37 | GRCh38 成品不能代替。查有无旧版可复用；没有则下载 hg19 原始 bigWig、离线转换、全量审计。 |
| 其他研究目录资源 | 目录有资源不等于已实现所有下载/转换器；页面逐项标明适配项、许可/坐标/关联键前提与来源，不自动将缺少原生 GRCh37 的数据投射。 |
| dbNSFP | 按用户要求暂时移出活动目录、扫描与审计。保留源文件、ECC 和历史记录；不删除大文件、不重新下载。 |

页面反映最新扫描证据，完整行动清单中的研究备注保留其原文和证据路径；没有新的远端连接时，不将历史 URL 检查描述成当前可达性验证。
