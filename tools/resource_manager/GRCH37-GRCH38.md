# SVLink：补齐 GRCh37 与 GRCh38 注释资源

实施日期：2026-11-05。GRCh37 对应 hg19，GRCh38 对应 hg38；NCBI36 对应 hg18。
GRCh37 → GRCh38 使用 `hg19ToHg38`，反方向使用 `hg38ToHg19`。不要使用 `hg18ToHg19`，也不要仅更改 ECC 的 assembly 标签。

## 本次服务器检查结果

已通过 `web.example.org` 在 web01 重新扫描资源，快照时间为 **2026-11-05 08:58:41 UTC**。共观察到 727 个文件，扫描错误为 0。对观察到的资源子集分别检查 GRCh37/GRCh38，得到 50 个检查项：6 项需要官方下载，5 项需要评估 LiftOver，39 项已经有 ECC、但此快照缺少可接受的逐条审计证据。39 项不代表 39 个损坏文件，也不要求无条件重建。

| 需要补齐的目标 | 首选处理 |
| --- | --- |
| dbVar nstd102、nstd186：GRCh37 | 下载官方 variant_region VCF，区分既往 variant_call 等子集 |
| gnomAD SV：GRCh37 | 官方 r2.1；与 GRCh38 v4.1 是不同 callset |
| FANTOM5：GRCh37 | 官方 hg19 phase 1/2 BED；与 hg38 reprocessed release 分别记录 |
| phyloP100way、phastCons100way：GRCh37 | 官方 hg19 bigWig，使用评分资源转换器 |
| 1000G SV、CoLoRS、HGSVC INSDEL/INV、SCREEN cCRE：GRCh37 | 先复核来源是否有合适版本；否则明确源文件，生成严格坐标投影候选 |

本次服务器计划已保存在：

```text
/srv/svlink/resources/management/assembly-completion-20261105-plan
```

旧 HGSVC INV 的真实小文件预检未通过坐标制式准入检查：虽然有 sites-only 标记，其 attributes 实际为四列区间前缀加八列 VCF，缺少明确的 `resource.coordinate_system`。该标记只能证明删除了基因型，不能证明坐标是 1-based。**不能通过手工补标签绕过检查**。需要查明原始 VCF 到旧 ECC 的坐标处理过程；如无法确认，应从官方源文件重新构建带明确坐标声明的源 ECC，再转换。此次没有发布该旧文件的目标组装版本。

web01 的直接下载发生过网络超时，失败历史已保留。随后从本地传入经 SHA-256 核对的官方原文件和字典，通过 adopt 记录来源后，FANTOM5、dbVar nstd102/nstd186 的 GRCh37 ECC 已成功生成：分别为 65,423、79,129、92,934 条。它们经过 ECCSort、范围和百万 bp 双索引验证，但尚未切换活动 catalog。

这三个转换曾错误地在登录节点 web01 执行，现均已结束。**后续转换、排序、索引和逐条审计统一在 compute01 计算节点运行。** v4 工具加入运行节点检查：web01、web.example.org 和 login 开头的节点拒绝转换；配置默认仅允许 compute01。现有三个成功构建会被复用，无需再次转换；gnomAD 与两个保守性评分的 GRCh37 下载/转换，以及五个坐标投影候选仍未完成。

## 处理规则

1. 只对本次扫描确实观察到 ECC 的资源进行两组装覆盖检查。没有收集的研究目录不自动触发下载。
2. 按资源、组装、子集分别核对。dbVar nstd102/nstd186、HGSVC INSDEL/INV、ClinGen region/recurrent 分开。
3. 另一组装已有 ECC：先核对现有文件及审计证据，不重复转换；审计缺失不等于资源缺失。
4. 已配置官方目标组装文件：先重复检查链接，再下载、转换、排序和索引。
5. 没有经过核查的官方下载入口：进入 LiftOver 候选，不将“本项目尚未收录链接”当作“全球没有该版本”。
6. dbNSFP 暂时排除；Independent 无需复制成两个组装；本批不处理 CHM13。

**不同版本不能冒充同一个 callset。** 例如计划中的 gnomAD GRCh37 为 r2.1，而 GRCh38 为 v4.1；它们可以分别服务两种输入，但不能声称是同一批变异的两个坐标版本。GENCODE GRCh37 的 v44lift37 也是提供者映射产品，不是原生 v50。需要相同版本比较时应另建明确标记的派生版本。

## 一、安装工具、重新扫描与生成计划

本地打包（仓库根目录）：

```bash
bash tools/resource_manager/package_resource_manager.sh \
  "$PWD/data/resource-management/svlink-assembly-completion-20261105-v4.tar.gz"
scp data/resource-management/svlink-assembly-completion-20261105-v4.tar.gz \
  web.example.org:/srv/svlink/resources/
```

在 compute01 的终端解压新工具（共享目录中的压缩包可以经 web.example.org 上传；新工具放独立目录，不替换当前服务）：

```bash
export ROOT=/srv/svlink/resources
export RM="$ROOT/script/assembly-completion-20261105-v4"
mkdir -p "$RM"
tar -xzf "$ROOT/svlink-assembly-completion-20261105-v4.tar.gz" -C "$RM"
export PYTHON_BIN=/opt/conda/bin/python3
export JAVA_BIN="$HOME/bin/java17"
export JAVAC_BIN="$HOME/bin/javac17"
export RESOURCE_ROOT="$ROOT"
export PLAN="$ROOT/management/assembly-completion-$(date +%Y%m%dT%H%M%S)"

# Python >=3.9；Java/javac 17。只扫描和读取头信息，不重新审计几十亿条记录。
"$PYTHON_BIN" "$RM/resource_inventory.py" --root "$ROOT" \
  --output "$ROOT/management/report" --hash none \
  --read-ecc-headers --java "$JAVA_BIN" --javac "$JAVAC_BIN"
"$PYTHON_BIN" "$RM/plan_assembly_completion.py" \
  --snapshot "$ROOT/management/report/snapshot.json" --output "$PLAN"
cat "$PLAN/completion-plan.tsv"
```

保存 `PLAN` 路径，换终端后按实际路径重新 export。输出每个资源的 sourceFiles、targetFiles、源快照时间、下载链接和原因，不猜选多个历史版本，也不改活动 catalog。

| action | 下一步 |
| --- | --- |
| PRESENT | 目标已有通过逐条审计的文件，继续版本、属性与真实注释查询验收 |
| AUDIT_EXISTING | 已有文件缺少本次可接受审计证据，执行现有 audit_resource_ecc.sh；不要当作缺文件重下 |
| OFFICIAL_DOWNLOAD | 按第二节处理；结果仍需版本与查询验收 |
| LIFTOVER_CANDIDATE | 先复查官网；如没有合适同版本文件，明确选择源 ECC 后按第三节生成派生候选 |
| SOURCE_REVIEW_REQUIRED | 处理人工导出或坐标约定等来源问题，未解决前不转换 |
| SPECIALIZED_MAPPING_REQUIRED | 基因模型/保守性评分采用专用方案，不使用普通平面区间转换器 |

## 二、下载官方目标版本，并生成带索引 ECC

若 web01 连接 Google Storage/UCSC 持续超时，使用 [本地下载与离线登记指南](OFFLINE-ASSEMBLY-DOWNLOAD.md)。该指南对应 v5 脚本包，保留原下载证据，并将转换留在 compute01；无需反复在登录节点重试同一超时。

先确认 `$PLAN/native-targets.json` 中的文件列表与版本。零项时跳过本节，现有通用 pipeline 会拒绝空计划。

```bash
# 网络节点，两轮 HEAD + bounded GET；不会下载整个大文件。
"$PYTHON_BIN" "$RM/check_collection_links.py" \
  --manifest "$PLAN/native-targets.json" --output "$PLAN/link-checks" --workers 2

# 上一命令成功后下载；默认核对并复用已有的成功下载。
nohup bash "$RM/complete_assembly_resources.sh" download "$PLAN" \
  --root "$ROOT" --run --refresh-inventory \
  > "$PLAN/download.log" 2>&1 < /dev/null &
```

下载退出并确认成功后，在有计算资源的节点执行，不能与仍在下载同一资源的任务重叠：

```bash
# 在计算节点使用；编辑此文件即可调整后续任务的参数。
source "$RM/assembly_completion.env"
# 默认 Java heap=80g、外部 sort buffer=4G、线程=4、ECCSort 每批 250000 条。
# 默认 ASSEMBLY_COMPUTE_HOSTS=compute01，先确认当前确为计算节点。
"$PYTHON_BIN" "$RM/assembly_runtime.py"
export ECC_JAR="$ROOT/runtime/ecc-alpha-5.1.jar"

nohup bash "$RM/complete_assembly_resources.sh" convert "$PLAN" \
  --root "$ROOT" --run --refresh-inventory \
  > "$PLAN/convert.log" 2>&1 < /dev/null &
```

如果只想立即转换已有成功下载的资源，可复用已保存的计划。在 **compute01** 新终端完整执行以下命令；未下载成功的项目会列为 NOT_READY，已有通过验证的构建会复用。它不会自动进行 LiftOver：

```bash
export ROOT=/srv/svlink/resources
export RM="$ROOT/script/assembly-completion-20261105-v4"
export PLAN="$ROOT/management/assembly-completion-20261105-plan"
export PYTHON_BIN=/opt/conda/bin/python3
export JAVA_BIN="$HOME/bin/java17"
export JAVAC_BIN="$HOME/bin/javac17"
export ECC_JAR="$ROOT/runtime/ecc-alpha-5.1.jar"
source "$RM/assembly_completion.env"
"$PYTHON_BIN" "$RM/assembly_runtime.py"

# 先查看计划，不执行转换。
bash "$RM/complete_assembly_resources.sh" convert "$PLAN" --root "$ROOT" --downloaded-only

# 再开始后台转换；日志使用新文件名，保留之前的日志。
export CONVERT_LOG="$ROOT/management/assembly-convert-$(date +%Y%m%dT%H%M%S).log"
nohup bash "$RM/complete_assembly_resources.sh" convert "$PLAN" \
  --root "$ROOT" --downloaded-only --run --refresh-inventory \
  > "$CONVERT_LOG" 2>&1 < /dev/null &
echo "PID: $!"
echo "Log: $CONVERT_LOG"
tail -f "$CONVERT_LOG"
```

`tail -f` 中按 Ctrl+C 只退出日志查看，后台转换继续。未下载的资源仍需先执行 download。若集群迁移到其他计算节点，可把 `assembly_completion.env` 中的 `ASSEMBLY_COMPUTE_HOSTS` 改为管理员分配的计算节点名；不要加入登录节点。

此处串行处理资源；Java heap 为每个 Java 子进程上限，sort 另有内存预算，不能将 heap 当作整机总限制。`80g` 是 Java 的 80 GiB 堆上限，实际 RSS 可更高；如果调度器只分配 80 GiB 总内存，请把 COLLECTION_HEAP 改为 64g 并给 sort/JVM 留余量。保守性 ECC 可包含几十亿条记录，转换、索引及验证可能耗时较长。不得在 web01 登录节点按此大内存参数转换；下载步骤可以在网络节点执行。

新版 converter 在最终 manifest 的哈希计算之前生成并验证：

- `RESOURCE_RECORD_RANGES`：contig 对应的连续记录范围。
- `Contig_Start_Index` / `Contig_End_Index`：默认每 1,000,000 bp 的记录定位索引，int64 行号。
- `COORDINATE_INDEX_META`：坐标制式、步长、记录数、签名。

发布顺序为：外部排序 → 写临时 ECC → **ECCSort（JAR 中类名 ECCSorter）** → 检查全局 contig/start/end 顺序与数量 → 重建 contig range 和双索引 → 逐条索引验证 → 计算最终 MD5/SHA-256。索引不能在 ECCSort 之前建立后直接沿用。contig 顺序采用目标字典的 contig_rank，同 rank 按 contig 名，之后 start、end 升序；相同坐标可按 source_record_id 补充排序。

ECCSorter 前有完整的全局预排序检查。默认每批最多 250,000 条记录，逐批 ECCSort 后流式写出，并检查批次边界；该实现不用于独立修复任意乱序旧文件，旧文件使用原有 RepairResourceEcc 完整排序流程。分批是为了避免数十亿条评分记录的排序键同时驻留内存。批大小控制记录数量，Java heap 仍需根据属性宽度单独设置。属性和字段保留；旧的坐标索引先清除，再从最终顺序构建。

旧构建不会自动重写，需明确 `--rebuild` 才会生成新构建；不要手工修改旧 ECC 后继续沿用旧 manifest 的哈希。需要确认本次使用 ECCSort 的构建，在 `metrics.json` / `manifest.json` 查看 `eccSort.implementation = ECCSorter`，操作日志应出现 `[ECCSORT_VERIFIED]`。

每个下载/构建保留独立的 `operations/*.json`、日志、metrics、manifest 和路径。日志中 SUCCEEDED 只说明对应操作成功；最终上线还要做注释查询测试。

## 三、没有合适官方版本时，用 ECC JAR 生成区间投影候选

网络节点先准备双向 chain 和两组装 chrom.sizes：

```bash
export CHAINS="$ROOT/management/liftover-dependencies-$(date +%Y%m%dT%H%M%S)"
"$PYTHON_BIN" "$RM/prepare_assembly_liftover.py" --output "$CHAINS" --run
```

计算节点选择一份已经确认版本、属性和 sites-only 内容的源 ECC。以下是命令模板，先将 SOURCE、SOURCE_RELEASE 与 RESOURCE_ID 填成计划中确认的实际值：

```bash
export SOURCE=/absolute/path/to/selected-GRCh38-resource.ecc
export SOURCE_RELEASE=confirmed-source-release
export RESOURCE_ID=confirmed_resource_id
export DERIVED="$ROOT/derived/assembly-projection/$RESOURCE_ID/GRCh37/$(date +%Y%m%dT%H%M%S)"
source "$RM/assembly_completion.env"

# 默认仅打印计划，补 --run 才执行；支持单个明确指定的平面区间资源。
"$PYTHON_BIN" "$RM/lift_interval_resource.py" \
  --root "$ROOT" --source "$SOURCE" --id "$RESOURCE_ID" --release "$SOURCE_RELEASE" \
  --source-assembly GRCh38 --target-assembly GRCh37 \
  --source-sizes "$CHAINS/hg38.chrom.sizes" --target-sizes "$CHAINS/hg19.chrom.sizes" \
  --forward-chain "$CHAINS/hg38ToHg19.over.chain.gz" \
  --reverse-chain "$CHAINS/hg19ToHg38.over.chain.gz" \
  --java "$JAVA_BIN" --javac "$JAVAC_BIN" --heap "$COLLECTION_HEAP" \
  --threads "$COLLECTION_THREADS" --sort-memory "$COLLECTION_SORT_MEMORY" \
  --eccsort-batch-records "$COLLECTION_ECCSORT_CHUNK_RECORDS" \
  --output "$DERIVED"
```

确认参数后对同一条命令补 `--run`，可放到集群作业脚本或 nohup 后台运行。反方向需要同时交换 assembly、chrom.sizes 与 forward/reverse chain。

当前 ECC JAR 中确有 `LiftOvers`、`UCSCChainLiftOver`、`UCSCChainProvider`。实现复用后两者，加载本地 chain，不使用内置 HTTP 默认地址。检查库实现后增加以下约束：

1. 输入必须明确声明组装与 1-based-inclusive 坐标；禁止假定坐标制式。
2. 双向链的 contig 长度必须与显式提供的源、目标字典一致，防止用错方向或 hg18 chain。
3. 原区间必须完全位于一个唯一匹配块中；存在竞争映射、跨块/跨缺口时拒绝，不采用最高分猜选或端点外推。
4. 映射长度保持一致，反向链也必须唯一，且返回原始坐标。这个严格策略会拒绝一部分其他工具可能接受的映射。
5. 接受的记录使用目标 contig 字典重新排序，再生成并逐条验证双索引、contig range。

不会将整个 ECC 的所有记录驻留内存。链索引和字典驻留内存，记录流式处理；外部 sort 建立全局顺序，写入临时 ECC 后执行分批 ECCSorter，并验证跨批次顺序，最后生成索引。临时 JSONL/TSV/ECC 需要额外磁盘。

结果包括 `resource.ecc`、`rejected.jsonl`、`metrics.json`、`audit.json`、`manifest.json`、operations 与 `catalog.candidate.json`。成功后移除本次临时排序文件；源 ECC 保持不变。源/chain/字典/runtime 的哈希、脚本哈希、记录数、耗时和各阶段子进程峰值 RSS 均保留。没有执行额外的 gzip -t。

**转换结果是坐标投影候选，默认 available=false。** 原始全部属性保留在 `sourceAttributes` 下，原始坐标及方向保留在 `liftover` 下；只提升 AF/AC/AN/SVTYPE/frequency 等摘要。不会将旧 START/END、strand、REF/ALT、BED12 exon/block、BND mate 等直接冒充目标组装字段。单碱基区间的映射方向标为 unknown-single-base。

SV 的等位基因和基因转录本模型语义仍需独立验证：严格坐标往返通过不等于变异等位基因或生物学解释等价。基因模型和保守性评分不能套用本平面区间入口；应优先使用目标组装的官方专用版本。

## 四、验收与更新管理网站

1. 核对每个目标版本的来源、callset/release 和坐标约定。下载原始文件不一定代表原生注释，提供者也可能发布映射版本。
2. 核对输入记录数 = 接受记录数 + 拒绝记录数，审查 rejected.jsonl 中的原因；不能静默丢弃。
3. 检查 contig/start/end 排序、contig range、双索引、实际字段及 SHA-256。
4. 用目标组装的小型正例、负例和边界 SV 做真实注释查询，检查属性及重叠长度；最后再选入活动 catalog。不要把 GRCh38 的 CN405 原坐标直接作为 GRCh37 测试。
5. 使用第一节的 resource_inventory.py 重新扫描并拉取 management/report 到本地；网站读取 manifest/operations，不需要把大 ECC 拉回本地。

没有自动切换服务器 catalog、覆盖旧资源或重新启动线上服务。原文件已经分别保存，无需为生成另一组装版本再复制一份 .backup。

## 本地验证证据

`python3 -m unittest discover -s tools/resource_manager -p test_assembly_completion.py -v` 覆盖缺口规划、dbVar 子集拆分、排除项、已有失败审计与缺文件的区别，以及真实 ECC 正链/反链/一位边界/多重映射/缺口、完整派生发布与源文件不变。另有官方 BED 流程测试，验证索引生成发生在最终哈希之前，重跑能正确核对并复用旧构建。

2026-11-05 已实际下载并转换 FANTOM5 官方 hg19 BED：65,423 条输入全部写入 ECC，无丢弃；新版使用每批 10,000 条，7 批 ECCSort 完成，百万 bp 双索引与完整排序/范围检查通过。该构建保存在本地 `data/resource-management/assembly-real-native-20261105/`，用于验证真实下载与转换流程，不替换服务器资源。含 ECCSort 的转换操作耗时约 5.99 秒，不含下载。

还使用这份带坐标声明的真实 ECC 和官方双向 chain 完成 GRCh37 → GRCh38 投影测试：65,301 条接受、122 条拒绝（119 条前向不唯一或跨匹配块，3 条反向不满足严格往返）。含 7 批 ECCSort 的完整流程耗时约 7.99 秒，最大单个子进程 RSS 为 338,034,688 bytes（约 322 MiB）；排序、contig range、百万 bp 双索引和完整扫描通过。结果保存在本地 `data/resource-management/fantom5-real-projection-20261105-eccsort/`，状态为 CANDIDATE_VALIDATED，available=false，不替代官方 hg38 文件；此性能不代表大型 SV 或评分资源。

2026-11-05，v4 资源管理完整测试集 61 项通过，耗时 65.367 秒。包括跨批次 ECCSort、未预排序输入拒绝、索引生成后最终哈希一致性、重跑复用、缺少坐标声明时拒绝转换，以及登录节点拒绝执行和计算节点白名单检查。Shell 语法检查通过。

2026-11-05 本地旧快照预览仅作演示，与上方新服务器快照分别保留。7 个目标/依赖 URL 已通过两轮 bounded HEAD/GET，完整证据在本地 `data/resource-management/assembly-completion-20261105-preview/link-checks/`。双向 chain 和两份 chrom.sizes 已实际下载并记录哈希，保存在本地 `data/resource-management/liftover-dependencies-20261105/`。

参考入口：UCSC assembly releases FAQ、hg19/hg38 liftOver 官方目录；NCBI dbVar by_study/vcf 官方目录；FANTOM5 latest/extra/Enhancers 与 reprocessed/hg38_latest/extra/enhancer；各下载直链和实际 HTTP 响应均记录在生成计划与 links.json 中。
