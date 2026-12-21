# 可追溯下载、ECC 转换与资源台账

## 后台转换全部已下载资源（2026-10-18）

新版增加 `convert_all_downloaded.sh`，需更新工具包后使用。范围是本包 manifest 中已登记成功下载且坐标明确的资源，包含 GRCh37、GRCh38、CHM13 和 Independent；不是递归猜测所有旧文件格式。PGG/DGV 未确认坐标或尚无成功下载的项会列为 NOT_READY，不冒充转换失败或成功。

在计算节点、之前的任务已结束后：

```bash
cd /srv/svlink/resources
export JAVA_BIN=java17
export JAVAC_BIN=javac
export ECC_JAR="$PWD/runtime/ecc-alpha-5.1.jar"
export COLLECTION_HEAP=4g
export COLLECTION_SORT_MEMORY=2G
export COLLECTION_THREADS=2

# 先查看范围，不启动转换。
bash script/resource_manager/convert_all_downloaded.sh --plan

# 默认串行；已成功的资源核对后跳过。
LOG="$PWD/managed-convert-all-$(date +%Y%m%d-%H%M%S).log"
nohup bash script/resource_manager/convert_all_downloaded.sh --run \
  > "$LOG" 2>&1 < /dev/null &
PID=$!
printf 'PID=%s\nLOG=%s\n' "$PID" "$LOG"
tail -f "$LOG"
```

需要重新转换所有成功项以产生新性能测量时，在上述后台命令增加 `--rebuild`；不要同时启动默认批处理和重建批处理。`Ctrl-C` 退出 `tail -f` 不会停止 nohup 的后台任务。nohup 只脱离终端，不代替集群作业调度；如计算节点规定必须通过 Slurm/PBS，请在作业脚本中运行相同入口。

每资源仍写独立 operations/metrics/manifest；整批摘要另在 `management/conversion-batches/<run>.json`，含未就绪原因、成功、跳过、失败及起止时间，日志末尾输出 BATCH_FINISHED。整批锁阻止另一个同入口批次；每资源另有锁。转换完全离线，缺依赖会明确报错，需要先在下载节点执行 prepare-dependencies。

旧 `releases/` 里不在 managed manifest 中的资源（包括之前完成的 dbNSFP）不会自动纳入或重建。需要先按本文 adopt 步骤登记适配器支持的源；dbNSFP仍沿用专用转换器，不能用普通 interval adapter替代。只下载过core时，此命令大概率只核对并跳过已有19项，不表示其余研究目录已经收集完成。

计算节点无网络的部署现已严格分离：补充依赖用`prepare-dependencies`在下载节点执行，转换缺依赖只提示、不联网。最后gap37/blacklist38的离线恢复见随包`RECOVERY-20261018.md`及`recover_core_remaining.sh`。下文历史示例若涉及转换补下载，应以此更新为准。

首次服务器批次的失败修复及定向重试见随包 `RECOVERY-20261017.md`。新版支持NCBI checksum行中的绝对路径、HTTP实际下载限流退避、大小写contig别名和hg19 patch字典补充。

实施日期：2026-10-17。两份 Shell 入口分别负责下载、转换，默认仅打印计划，`--run` 才执行。它们调用随包 Python 标准库代码和现有 Java ECC writer/validator；每个资源目录内保存运行记录，资源管理台只读索引这些目录。

## 一、此次可执行范围

固定清单 `collection-manifest.json` 有 **45 项资源/组装/子集组合、25 个资源 ID**，包括 **43 个直接数据文件**及 PGG.SV 的两个人工导入目标。GRCh37、GRCh38 分开；CoLoRS 还含 CHM13 可选项。主文件和辅助文件共 50 个 URL 经过重复 HEAD + bounded GET；GenCC 曾限流，放慢请求后另行两轮通过。链接状态是本次观测，服务器仍需再次核查。

| Profile | 文件范围 | 默认执行 |
|---|---|---|
| `core` | 两组装 ClinVar、ClinGen gene/region/recurrent、cytoBand、gap、blacklist；CoLoRS GRCh38；HGNC、MANE summary、GenCC、gnomAD constraint | 是；CHM13 仍需 assembly 显式选中 |
| `genes` | GENCODE、RefSeq，两组装 | 否 |
| `population` | gnomAD37/38、SVAFotate core38、DGV37/38 | 否；DGV 下载可选，未确认坐标不能转换 |
| `context` | UCSC segdup/rmsk/simpleRepeat、Umap k100，两组装 | 否 |
| `regulatory` | FANTOM5 hg38 enhancer、EnhancerDB2 原生 hg19 | 否 |
| `scores` | phyloP100way、phastCons100way，两组装 | 否；四个源 bigWig 合计约 31 GB，ECC/外部排序另占空间 |
| `manual` | PGG.SV37/38 官方导出文件 | 仅导入，不伪造批量下载地址 |

上一轮 100 项研究目录仍作为 `resource-plan.tsv` 保留；**它不是 100 个可自动下载的直链**。GeneHancer/OMIM/COSMIC/受控 DECIPHER 要授权；SEdb、ENCODE、TAD 等还要选组织和实验；HPO/部分旧入口需确认当前发布契约；不把这些静默算成功。本包不启用 dbSNP/dbNSFP/GWAS，也不重新下载用户已暂缓的超大资源。额外资源需要明确 adapter/schema 后扩展 manifest。

本轮修正了真实链接差异：

- ClinVar `20261004` 使用 `archive_2.0/2026/` 固定归档，不悄悄替换现有版本。
- ClinGen recurrent CNV GRCh37 实际文件名是 `hg37.bed`，不是 `hg19.bed`。
- GENCODE GRCh37 为 `v44lift37`，标为提供者升版资源，不声称原生 v50。
- hg19 的两条 conservation 文件名含 `.100way.`，与 hg38 不同。
- gnomAD37 用 r2.1 BED；gnomAD38 用 v4.1 sites VCF，解析器不同。
- DGV 是自有 TSV，未确认其 start/end 约定，不能凭字段名当 BED。

## 二、上传部署包

本地：

```bash
cd /path/to/SVLink
bash tools/resource_manager/package_resource_manager.sh
scp data/resource-management/sdfa-resource-manager.tar.gz \
  user@web01:/srv/svlink/resources/
```

服务器：

```bash
cd /srv/svlink/resources
mkdir -p script/resource_manager
tar -xzf sdfa-resource-manager.tar.gz -C script/resource_manager
cd script/resource_manager
python3 --version
java17 --version
javac --version
```

要求 Python 3.9+、Java/Javac 兼容的 JDK、Unix sort；ECC JAR 沿用服务器已有 `runtime/ecc-alpha-5.1.jar`。仅 `scores` 需要已安装的 `bigWigInfo/bigWigToBedGraph`。不要把 `resources/tools` 中旧 GLIBC 不兼容二进制排在 conda 版本之前。

## 三、先检查计划及链接

```bash
cd /srv/svlink/resources

# 默认 core，包含 GRCh37、GRCh38，以及不依赖组装的关联表；不启动下载。
bash script/resource_manager/download_managed_resources.sh --plan

# 所有直接文件再做两轮 HTTP 检查，只读取每次前 4096 bytes。
python3 script/resource_manager/check_collection_links.py \
  --output "$PWD/management/link-checks/20261017-server" --workers 3
```

检查器保存每轮 HEAD/GET 状态、重定向、大小、ETag/Last-Modified、文件前缀摘要和错误。返回非零时看 `link-checks.tsv/json`，区分 404、网络/TLS、限流、HTML 登录页和 gzip/bigWig 签名不符。HEAD 不支持但 GET 正常会保留 HEAD 错误；不会将“HTTP 200”一律认作成功。GenCC 有独立放慢间隔和限流退避。

## 四、下载

```bash
cd /srv/svlink/resources

# 先用小文件熟悉流程；两组装分别保存，不覆盖原目录。
nohup bash script/resource_manager/download_managed_resources.sh \
  --only encode_blacklist,clingen_dosage_gene,cytoband \
  --assemblies GRCh37,GRCh38 --run --refresh-inventory \
  > managed-download-small.log 2>&1 &

# 小批次完成后，可下载默认 core。
nohup bash script/resource_manager/download_managed_resources.sh \
  --profiles core --run --refresh-inventory \
  > managed-download-core.log 2>&1 &
```

这两条不要同时启动同一批资源。每资源使用独占锁，重复运行默认核对已有下载后跳过。大批次逐资源串行，单资源失败保留现场、继续其他资源，最终非零退出。

下载先写 `.part`，成功后才更名；同一任务内最多重试三次。只有保存的 ETag/Last-Modified 允许且服务端正确返回 Range/If-Range 时追加；服务端返回 200 则重写，绝不把完整内容接到旧半文件后。HTTP 长度、已知官方大小/MD5、本地 MD5/SHA-256、文件前缀分别校验；没有官方校验则明确记为未发布/未固定。没有额外运行 `gzip -t`；转换完整流式读取时仍会捕获损坏。

`snapshot-20261017` 是计划批次名，动态源后来重跑可能已更新；每次响应的下载日期、HTTP 元数据、源 header 和 checksum 独立保存，不能将计划名当作源文件科学发布日期。官方 release 固定的文件仍使用真实 release。源数据未获确认的许可状态原样记录，下载成功不表示可公开发布。

## 五、转换

下载完成后在合适计算节点运行；不要在 web01 登录节点直接运行大 conservation 构建。

```bash
cd /srv/svlink/resources
export JAVA_BIN=java17
export JAVAC_BIN=javac
export ECC_JAR="$PWD/runtime/ecc-alpha-5.1.jar"
export COLLECTION_HEAP=4g
export COLLECTION_SORT_MEMORY=2G
export COLLECTION_THREADS=2

nohup bash script/resource_manager/convert_managed_resources.sh \
  --only encode_blacklist,clingen_dosage_gene,cytoband \
  --assemblies GRCh37,GRCh38 --run --refresh-inventory \
  > managed-convert-small.log 2>&1 &
```

默认 core 全转换：`--profiles core --run --refresh-inventory`。其他批次分别使用同样的 `--profiles genes`、`population`、`context`、`regulatory`、`scores` 参数下载、再转换；不要默认 `all`，它还包含人工/坐标未解决项，会明确失败。

区间类完整保留源属性 JSON，外部排序后写 ECC，再增加并验证 `RESOURCE_RECORD_RANGES`、`RESOURCE_BLOCK_RANGES`、`RESOURCE_RECORD_COUNT`。范围是 **0-based、两端包含**，记录序号 64 位。索引字典使用下载的 assembly chrom sizes 和 NCBI assembly report，保存两者 hash；排序为主染色体字典序、其余 contig 稳定顺序、start、end、源身份。不能只按 chr 字符串排序。range Options 用于定位，后续区间查询仍需要正确处理长跨度 overlap。

cytoBand hg38 的两条旧 patch `chr11_KQ759759v1_fix`、`chr22_KQ759762v1_fix` 不在选定 p14 report 中，而 v2 存在；清单明确允许排除这两条、写入 `excluded.jsonl` 和计数。其他未知 contig 仍失败，不静默丢弃。GRCh37 的 UCSC 与 NCBI 线粒体序列可能不同长，不能把 NCBI accession 强行改标到不匹配的 chrM；区别保留在字典与源属性中。

GTF 的每条 feature、gene/transcript ID、strand/frame 及重复属性保留在 JSON；本包采用与 interval reader 兼容的六列 ECC 投影，**不是原专用 13-field GTF ECC 的无差别替代品，也不自动发布至现有 annotation catalog**。如正式网页需要既有专用基因模型契约，应继续使用相应 converter 或做明确的 catalog/reader 适配。

HGNC/GenCC/constraint/MANE summary 生成 `Identity(key,source_row)` 与 `Source(attributes)` 两组 lookup ECC，不伪造 contig/start/end。保留每条源 occurrence，即使 key 相同也不合并。它是按源 key 标识的 ECC 明细，不宣称已创建任意基因图查询索引；正式接入关系查询可以另外建索引。

conservation 复用现有数值 writer，支持显式 GRCh37/GRCh38，保持 float64 与连续区间，不生成巨量 JSON score 属性；完整检查 covered bases、排序/count、Options 和边界 seeks。需要大外部排序空间，不因为 heap=4g 就认为总作业只占 4 GiB。RSS 记录是进程最大值，不是多个并行管线进程的同时内存总和。

## 六、文件与运行信息放在哪里

```text
resources/
  managed/
    clingen_dosage_gene/
      GRCh37/
        snapshot-20261017/
          resource-plan.json
          latest-download.json      指向最近成功下载 manifest
          latest-build.json         指向最近成功构建 manifest
          downloads/<run>/
            plan.json
            ClinGen_gene_curation_list_GRCh37.tsv
            chrom.sizes
            assembly-report.txt
            links.json
            *.transfer.json         HTTP/重试/MD5/SHA256
            manifest.json
            operations/<operation>.json / .log / .usage.txt
          builds/<run>/
            plan.json
            work.building/          失败/未完成时保留
            resource.ecc            验证通过后才放在这里
            resource.ecc.ranges.tsv
            reference-dictionary.json
            excluded.jsonl
            metrics.json
            manifest.json
            operations/<operation>.json / .log / .usage.txt
  management/report/index.html
```

ClinGen recurrent 子集目录额外加 `--recurrent_cnv`，避免与 region 文件混淆。每份 manifest 有明确资源/组装/release、源/产物路径、MD5/SHA256、下载条件、源元数据、完整转换 metrics、脚本/JAR 摘要及工具版本。operation 记录开始/结束/耗时、CPU、峰值 RSS、Java 版本、堆、线程、sort buffer、退出码。最大属性数由转换器流式统计，不把 ECC schema fields 总数当作原始属性数。

## 七、如何更新资源管理网页

更新下载/转换包后无需手动编辑 HTML。

```bash
cd /srv/svlink/resources
bash script/resource_manager/update_resource_inventory.sh
```

该命令递归只读扫描资源根目录，包括每个 `managed/.../downloads`、`builds` 下的 manifest/metrics/operation，以及旧 `releases/` 文件。文件 hash 可直接显示来源运行记录中测得且 stat 未变化的值，标为 `RECORDED_UNCHANGED`，不假装本次重新读取文件。需要重算可使用 `--hash missing` 或 `--hash all`。`--refresh-inventory` 在批次每一项结束后自动执行同样采集；失败也更新。

持续更新：

```bash
nohup bash script/resource_manager/update_resource_inventory.sh --watch 300 \
  > inventory-watch.log 2>&1 &
```

无需和 `--refresh-inventory` 同时使用；若并发扫描碰锁，任务输出 warning，后续 watch 会更新。只读快照页面不会执行服务器命令。

本地同步一个 HTML：

```bash
bash /path/to/SVLink/tools/resource_manager/pull_resource_inventory.sh
open "$HOME/Desktop/SDFA-resource-management/index.html"
```

需实时查看时按 `README.md` 建立 loopback HTTP + SSH 隧道。离线文件展示最后同步时间；勾选刷新不会自动跨 SSH 拉取服务器。日志与绝对路径仅供私人使用。

## 八、重下载、重转换与已有文件

### 重新实测下载成本

```bash
bash script/resource_manager/download_managed_resources.sh \
  --only clingen_dosage_gene --assemblies GRCh37,GRCh38 \
  --redownload --run --refresh-inventory
```

新建下载 run，保留旧文件与日志，不覆盖早期 `releases/`。单资源失败不切换 latest 指针。旧下载已完成但缺历史耗时，不能由旧文件准确补测；只有新下载可产生新测量。

### 重新实测转换成本

```bash
bash script/resource_manager/convert_managed_resources.sh \
  --only clingen_dosage_gene --assemblies GRCh37,GRCh38 \
  --rebuild --run --refresh-inventory
```

新建构建 run，成功后切 latest-build；失败保留旧的成功指针、新失败现场与日志。默认跳过时检查已有产物摘要与源绑定，发现变化拒绝继续静默复用。新下载内容变化后须 `--rebuild`，不能把旧 ECC 算作新源已转换。

### 只重转换旧源，不重复下载

```bash
python3 script/resource_manager/collection_pipeline.py adopt \
  --only clinvar_sv --assemblies GRCh38 \
  --existing "$PWD/releases/2026-10-09/GRCh38/raw/clinical/clinvar/clinvar_20261004.vcf.gz" \
  --dictionary /absolute/path/to/hg38.chrom.sizes \
  --assembly-report /absolute/path/to/GRCh38.p14_assembly_report.txt \
  --run

bash script/resource_manager/convert_managed_resources.sh \
  --only clinvar_sv --assemblies GRCh38 --rebuild --run --refresh-inventory
```

`adopt` 不移动/修改文件，记录实测摘要；历史下载时间/耗时保持未知。要保证文件实际版本与所选 plan 匹配，不能只按文件名认定。对于 RefSeq，assembly report 不能省；无坐标 lookup 文件无需 dictionary。旧 ECC 可继续由管理台扫描，重建仍必须有原始源及可匹配 schema。

## 九、PGG.SV 和 DGV

PGG.SV 首先通过官方 Table Browser Export All 得到对应组装的 TSV，包含所有需要的 `freq_*` 列。公开 fetch 不等于完整族群文件；本包不会对逐记录 API 发起巨量请求。转换前用可引用说明确认坐标制，建立例如 `coordinate-confirmations.json`：

```json
{
  "pgg_sv@GRCh38@main": {
    "coordinates": "1-based-inclusive",
    "evidence": "替换为实际作者回复或可引用的官方说明；这里仅为结构示例"
  }
}
```

**不要原样使用这个示例当作已确认事实。** 实际确认后，导入和转换都传同一文件：

```bash
python3 script/resource_manager/collection_pipeline.py adopt \
  --only pgg_sv --assemblies GRCh38 --existing /absolute/path/to/pggsv-export.tsv \
  --dictionary /absolute/path/to/hg38.chrom.sizes \
  --coordinate-confirmations "$PWD/management/coordinate-confirmations.json" --run

bash script/resource_manager/convert_managed_resources.sh \
  --only pgg_sv --assemblies GRCh38 \
  --coordinate-confirmations "$PWD/management/coordinate-confirmations.json" \
  --run --refresh-inventory
```

该 adapter 接受带 `chr/chrom, start, end, svId/name, svType` 的制表符文件；如果官方导出字段名/格式不同，应先适配，不能随意重命名掩盖语义。INS 保留 `reportedSourceEnd`、`svSize`，检索位置用 anchor；频率原文、缺失与零保留，不推 AN。

DGV 可先下载保存源：`--only dgv --allow-pending-coordinates --run`；待其坐标说明明确后，以 `dgv@GRCh37@main` / `dgv@GRCh38@main` 建立真实 confirmation 再转换。没有 confirmation 时明确失败，不输出似是而非的 ECC。

## 十、验收边界

已测试的真实小型数据、具体数字与失败历史以随包验证记录为准，不能把这些测试称作全部数据库的全量迁移验收。现有 gene/known-SV 大库需在服务器逐资源完成实际读取验证。下载文件若无公开官方 checksum，会明确记录为仅本地摘要/格式验证；目录发布许可未知时不自动加入公开服务。
