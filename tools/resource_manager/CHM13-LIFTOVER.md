# SVLink: 按资源类型建立 CHM13v2.0 ECC 候选库

本流程处理服务器上已经存在的资源，先清点，再按类别执行。计算仅在 compute01 进行；不会通过 SSH 自动启动服务器任务，不覆盖原 ECC，不修改线上 catalog。dbNSFP 在本批次计划中排除。

## 1. 处理顺序与边界

| 顺序 / phase | 资源 | 处理方法 |
| --- | --- | --- |
| 00-existing | 已存在 CHM13 的同资源、同组件 | 跳过 liftOver；核实 v2.0、发布版本、来源及逐条审计。只有 raw 时先按原格式转 ECC |
| 01-native | GENCODE、RefSeq、HGSVC、CoLoRS、repeat/segdup、cytoband、gap、Umap 等 | 优先采用提供方 CHM13 数据或在目标参考上重新计算；不以旧参考属性冒充 CHM13 原生属性 |
| 02-regulatory | EnhancerDB2、FANTOM5、SCREEN cCRE | 普通区间坐标投影；保留实验、组织和原属性 |
| 03-dosage | ClinGen gene、region、recurrent CNV | 剂量区间证据投影；gene 这里只是基因区间，不是新转录本模型 |
| 04-sv | gnomAD SV、1000G SV、dbVar、PGG.SV、DGV、ClinVar SV、SVAFotate | 严格区间投影候选；不是完整的 VCF 等位变异 liftover |
| 05-scores | phyloP、phastCons 等 | 单独设计保守性分数流式映射，当前普通区间命令不会处理 |
| 06-other | HGNC、GenCC、gnomAD constraint、MANE、未知类型 | 前三者通过 ID 共享；MANE 需核对 CHM13 转录本关系；未知类型先确认策略 |

“存在 CHM13”有两层含义：服务器上发现目标文件时不重复投影；提供方已发布相应 CHM13 数据时也优先获取该版本。HGSVC、CoLoRS 和基因模型被列为原生/提供方数据优先。原生版本和投影版本不自动当作相同发布。

T2T 官方 CHM13 README 提供参考、基因/重复注释及双向 chain：
https://github.com/marbl/CHM13

修正此前建议：本包采用该项目明确列出的 `chain/v1_nflo` 四个 chain，不依赖未核实的 `hg38ToHs1.over.chain.gz`。hg19 是 GRCh37，hg38 是 GRCh38，hs1 对应 CHM13v2.0；不是 hg18。hs1 的目标 contig 长度字典从 UCSC 获取。

## 2. 本地上传脚本包

在 Mac 终端运行。这里只传脚本和说明，不包含注释大文件或 Java runtime。

```bash
cd '/path/to/SVLink'
scp data/resource-management/svlink-chm13-liftover-20261107.tar.gz data/resource-management/svlink-chm13-liftover-20261107.tar.gz.sha256 web.example.org:/srv/svlink/resources/
```

## 3. compute01：解压与固定路径

切换到 compute01 后运行。Python 至少 3.9（资源清点代码使用了 3.9 的路径 API）；避免使用之前的 `/bin/python3` 3.6.8。Java 和 javac 都显式使用 17。

```bash
export ROOT=/srv/svlink/resources
cd "$ROOT"
sha256sum -c svlink-chm13-liftover-20261107.tar.gz.sha256
export CHM="$ROOT/script/resource_manager/chm13-20261107"
mkdir -p "$CHM"
tar -xzf svlink-chm13-liftover-20261107.tar.gz -C "$CHM"
export PYTHON_BIN=/opt/conda/bin/python3
export JAVA_BIN="$HOME/bin/java17"
export JAVAC_BIN="$HOME/bin/javac17"
export ASSEMBLY_COMPUTE_HOSTS=compute01
export COLLECTION_HEAP=80g
export COLLECTION_THREADS=4
"$PYTHON_BIN" --version
"$JAVA_BIN" --version
"$JAVAC_BIN" --version
test -f "$ROOT/runtime/ecc-alpha-5.1.jar"
export WORK="$ROOT/management/chm13-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$WORK"
printf '%s\n' "$WORK" > "$ROOT/management/latest-chm13-work.txt"
export SNAPSHOT="$WORK/inventory"
export PLAN="$WORK/plan"
export DEPS="$WORK/dependencies"
```

80g 是每个 JVM 的堆上限，不是进程树内存的硬上限。这里逐资源执行，GNU sort 另有默认 4G buffer。4 是 Java 可见处理器和排序线程上限；逐条坐标映射本身仍是顺序扫描。

重新登录后恢复变量：先重新执行上面的 ROOT、CHM、Python/Java 和计算限制设置，再运行：

```bash
export WORK="$(cat "$ROOT/management/latest-chm13-work.txt")"
export SNAPSHOT="$WORK/inventory"
export PLAN="$WORK/plan"
export DEPS="$WORK/dependencies"
```

## 4. 清点现有资源，生成处理计划

```bash
"$PYTHON_BIN" "$CHM/resource_inventory.py" --root "$ROOT" --output "$SNAPSHOT" --hash none --read-ecc-headers --java "$JAVA_BIN" --javac "$JAVAC_BIN" --jar "$ROOT/runtime/ecc-alpha-5.1.jar"
bash "$CHM/chm13_resources.sh" plan --snapshot "$SNAPSHOT/snapshot.json" --output "$PLAN"
less -S "$PLAN/plan.tsv"
```

此步骤读取文件清单和 ECC header，复用与未变化文件绑定的审计证据，不重新扫描几十亿条保守性记录。读到 ECC header 不等于逐条审计通过；没有 passed 源证据的资源会标记 `SOURCE_AUDIT_REQUIRED`。

先查看以下三类：

- `EXISTING_CHM13_ECC`：已有目标 ECC，跳过转换，但确认确实为 v2.0。`CHM13` 的库存简称不能证明它不是旧版本。
- `CONVERT_EXISTING_CHM13_RAW` / `01-native`：不应进入普通 liftover，优先完成对应目标资源获取、转换或复核。
- `SOURCE_SELECTION_REQUIRED`：有多个通过审计的源版本，不能自动按路径猜“最新”。

有多个源版本时，查看 `plan.json` 中该条的 `sourceAlternatives`，创建 JSON 对象选择精确路径。例如：

```json
{
  "enhancerdb2@main": "/srv/svlink/resources/managed/enhancerdb2/GRCh37/2.0-hg19-snapshot-20261017/builds/20261019T121358Z-09956691/resource.ecc"
}
```

保存为 `$WORK/selection.json`，仅保留要覆盖选择的键，不能保留模板的 null。路径必须在本次快照中且已有 passed 审计。对于原始 hg19 EnhancerDB，可主动选择 GRCh37 原始成品，避免连续投影 GRCh37→GRCh38→CHM13。重新生成到新目录：

```bash
bash "$CHM/chm13_resources.sh" plan --snapshot "$SNAPSHOT/snapshot.json" --selection "$WORK/selection.json" --output "$WORK/plan-selected"
export PLAN="$WORK/plan-selected"
```

默认来源规则：优先 GRCh38，否则直接使用 GRCh37；同组装优先 derived、repairs、managed、releases、exports 的唯一 passed 候选。同一优先级多版本时必须明确选择；这不是对科学版本优劣的判断。源发布信息仍须复核，特别是历史 gnomAD 版本标签。

## 5. 下载并记录转换依赖

可以先省略 `--run` 查看链接。正式执行会对每个链接进行两轮探测，并记录下载信息、MD5、SHA-256、完成状态。依赖目录必须是新目录；中断后换新目录，不覆盖未完成批次。

```bash
bash "$CHM/chm13_resources.sh" dependencies --output "$DEPS"
nohup bash "$CHM/chm13_resources.sh" dependencies --output "$DEPS" --run > "$WORK/dependencies.log" 2>&1 < /dev/null &
tail -f "$WORK/dependencies.log"
```

只有确认下载任务退出且 `$DEPS/manifest.json` 中 `status` 为 `SUCCEEDED` 后再运行转换。`Ctrl+C` 退出 tail 不代表后台任务成功或失败。

```bash
"$PYTHON_BIN" -c 'import json,os; print(json.load(open(os.environ["DEPS"]+"/manifest.json"))["status"])'
```

四个 chain 分别为 GRCh38↔CHM13、GRCh37↔CHM13；另外下载 hg19、hg38、hs1 的 chrom.sizes。链内源/目标 contig 名称及长度会与字典核对，不会从映射范围猜染色体全长。未做目标 FASTA REF/ALT 校验。

## 6. 02-regulatory：先转换调控区间

先看计划命令；省略 `--run` 不执行计算。

```bash
bash "$CHM/chm13_resources.sh" run --plan "$PLAN/plan.json" --phase 02-regulatory --dependencies "$DEPS" --output "$WORK/02-regulatory" --root "$ROOT"
nohup bash "$CHM/chm13_resources.sh" run --plan "$PLAN/plan.json" --phase 02-regulatory --dependencies "$DEPS" --output "$WORK/02-regulatory" --root "$ROOT" --run > "$WORK/02-regulatory.log" 2>&1 < /dev/null &
tail -f "$WORK/02-regulatory.log"
```

等此批结束，检查 `$WORK/02-regulatory/batch.json`，以及每项输出目录的 `metrics.json`、`audit.json` 和 `manifest.json`。不要同时启动下一批。如果 `ready=0`，不需要正式执行该批；按 action 处理缺失证据，或者该类资源已存在目标文件。

## 7. 03-dosage：再转换 ClinGen 区间

在上一批完成并检查后运行：

```bash
nohup bash "$CHM/chm13_resources.sh" run --plan "$PLAN/plan.json" --phase 03-dosage --dependencies "$DEPS" --output "$WORK/03-dosage" --root "$ROOT" --run > "$WORK/03-dosage.log" 2>&1 < /dev/null &
tail -f "$WORK/03-dosage.log"
```

gene 区间的投影不改变 ClinGen 策展证据，也不替代 CHM13 基因模型；后续需核对稳定基因 ID 与原生模型的对应关系。region 与 recurrent CNV 分为不同组件处理。

## 8. 04-sv：最后生成已知 SV 坐标投影候选

在 ClinGen 批次结束并检查后运行：

```bash
nohup bash "$CHM/chm13_resources.sh" run --plan "$PLAN/plan.json" --phase 04-sv --dependencies "$DEPS" --output "$WORK/04-sv" --root "$ROOT" --run > "$WORK/04-sv.log" 2>&1 < /dev/null &
tail -f "$WORK/04-sv.log"
```

PGG.SV 只有服务器存在可读取并通过审计的源 ECC 时才会执行；本脚本不会虚构下载入口，也不把网页当作数据库文件。存在对应 CHM13 文件的同组件已在阶段 00 排除。

重要：这一步没有生成可直接发布的“CHM13 原生 SV 库”。脚本保留 `variantSemanticsValidated=false`：不重写 VCF REF/ALT、BND 配对断点、CIPOS/CIEND 等语义，也不重新计算群体 AF。所有原属性放在 `sourceAttributes` 中；只有 AF/AC/AN/SVTYPE/frequency 摘要提升为便于查询的字段。INS、INV、BND、复杂 SV 需逐类型补充语义验收；未完成前不可启用为等位匹配资源。

## 9. 每一批如何判读结果

每个普通区间采用：完整单 alignment block、唯一映射、长度不变、反向精确恢复原坐标。跨 gap、多重映射、不可恢复的记录进入 `rejected.jsonl`，不静默丢弃。单块策略保守，长区间可能拒绝较多；不能以提高成功率为由直接放宽。

每项会执行：

```text
ECCReader 读源记录 → 正向/反向 chain 检查
→ 目标 contig 字典与坐标边界检查 → 外部排序
→ ECCSorter 有界批次排序 → 重建百万 bp 索引
→ 全记录索引内容验证 → 全记录排序与 contig range 审计
```

ECCOptions 包含 `RESOURCE_RECORD_RANGES`、`Contig_Start_Index`、`Contig_End_Index`。不会复用排序之前的旧索引。源 ECC 不变，无须移动到 .backup。

批次 `batch.json`：

- `CANDIDATES_VALIDATED`：本阶段所有计划项均执行完成，技术验证通过，仍未启用。
- `PARTIAL_REVIEW_REQUIRED`：可执行项完成，但仍有源版本选择/审计等待办；进程退出码为 2。
- `FAILED`：至少一个资源转换失败；检查 batch 中 log 路径，退出码为 1。

每项 `manifest.json` 保存源与依赖文件哈希、代码哈希、转换记录数与拒绝原因、输出文件大小/哈希、耗时和内存统计；每条 Java 操作另有 operations JSON/log。`peakChildRssBytes` 是单个子进程 RSS 最大值，不是整个批次同时运行进程树的内存总和。全拒绝时任务失败，不发布空库。

失败重试使用新的 `--output` 目录，例如 `$WORK/02-regulatory-retry1`，以免混淆历史。可以根据新的源选择重新生成 plan；源文件在扫描后改变时，应重新扫描。

## 10. 保守性、原生资源与最后启用

不要对 `05-scores` 或 `01-native` 加 `--run` 期望强行转换；当前入口只会列出所需动作。phyloP/phastCons 的专门流式投影尚未实现。原生资源下载/转换不属于本包，本包也不会把旧参考的 gap/blacklist 当作目标参考事实。

下一轮验收需要：每个 contig 边界、小区间、长区间、反向映射与失败区域；基因 ID 对应；SV 分类型断点；CHM13 输入的正负查询；可视化与 TSV 的来源标签。GRCh38 CN405 不能直接与 CHM13 资源相交，转换后的 CN405 只能作为技术测试之一。

将 `plan.tsv`、三批 `batch.json`、每项 `metrics.json` 与 `audit.json` 拉到本地后，才能逐项判断哪些可以接入。`catalog.candidate.json` 默认 `available=false`、`defaultSelected=false`，且 `activationAllowed=false`；本包没有“批量直接上线”命令。
