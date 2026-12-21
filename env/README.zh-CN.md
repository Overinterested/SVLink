# SVLink 本地 CLI 与资源管理器

`svlink-local 1.0.4` · [项目主页](https://github.com/Overinterested/SVLink) · [English tutorial](README.en.md)

## 1. 选择适合的工作流程

本教程用于在自己的计算机上，使用本地资源注释 **sites-only SV 位点集**。你将选择一种安装方式，导入人工合成 BED 资源，注释两个 SV，再打开报告。示例不包含患者数据，也不需要下载注释数据库。

本地 Python 引擎接受八列 VCF（`.vcf`、`.vcf.gz`、`.vcf.bgz`）或 BED（`.bed`、`.bed.gz`）。VCF 支持的 SV 类型为 `DEL`、`DUP`、`INV`、`CNV`、`INS`；当前本地版本不接受 multi-ALT、BND、TRA。BED 输入的类型为 `UNKNOWN`。INS 表示为 POS 上的点事件，不适用区间覆盖比例。本地流程不提供基因型、携带者、家系溯源、de novo、GWAS 或 dbNSFP 分析。命中表示坐标证据，不能直接证明等位事件相同或具有致病性。

| 入口 | 用途 |
| --- | --- |
| `svlink-local` | 资源导入、注释、导出的命令行工具 |
| `svlink-web-local` | 单用户本地资源管理页及基础任务查看 |
| 完整 SVLink 网站 | 参见 [Conda 教程](local_site.zh-CN.md) 或 [Docker 教程](local_site.docker.zh-CN.md)，后者用 `env/docker/compose.local.yml` 在本机构建前后端 |

在 macOS、Linux 或 Windows 的 WSL2 Linux 环境中使用 Bash。可选 Conda 环境或本地构建的 Docker 镜像。两种方式使用同一份 1.0.4 源码包。首次安装需要网络、可写的工作目录以及 Conda 或运行中的 Docker 引擎。安装后注释读取本地文件。使用真实资源时，还要为原件、索引、任务和导出文件预留空间。

## 2. 下载并校验源码包，选择一种安装方式

请在同一终端继续。`svlink` 是以下示例定义的 Bash 函数，变量和函数仅在本次会话有效。已按整站教程解压并校验相同版本时，可从该目录执行 `export SVLINK_SOURCE="$PWD"`，直接从下面的工作目录设置开始。

在空的私有目录中打开 Bash，使用 `curl`、`tar` 和 `shasum` 或 `sha256sum` 下载并校验。先用同名 `.sha256` 文件核对压缩包，再进入解压目录核对 `manifest.sha256` 中的全部文件。校验失败时停止，保留压缩包、校验文件和日志。

```bash
set -euo pipefail
umask 077
export SVLINK_ARCHIVE=svlink-local-site-1.0.4.tar.gz
curl --fail --location --retry 3 --output "$SVLINK_ARCHIVE" \
  https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz
curl --fail --location --retry 3 --output "$SVLINK_ARCHIVE.sha256" \
  https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz.sha256

if command -v shasum >/dev/null; then
  shasum -a 256 -c "$SVLINK_ARCHIVE.sha256"
else
  sha256sum -c "$SVLINK_ARCHIVE.sha256"
fi
test ! -e svlink-local-site-1.0.4 || { printf 'Choose an empty directory.\n'; exit 1; }
(
  umask 022
  tar -xzf "$SVLINK_ARCHIVE"
)
cd svlink-local-site-1.0.4
if command -v shasum >/dev/null; then
  shasum -a 256 -c manifest.sha256
else
  sha256sum -c manifest.sha256
fi
export SVLINK_SOURCE="$PWD"
ls -lh backend/libs/SDFA5.0.jar backend/libs/ecc-alpha-5.1.jar backend/libs/ecc-alpha-5.1-web.jar
```

后续命令从 `$SVLINK_SOURCE`（`svlink-local-site-1.0.4/`）执行。安装包包含源码、教程和上述三个 JAR，不含注释数据库或私有任务数据。请保留解压目录。

```bash
umask 077
export SVLINK_WORK="$HOME/svlink-tutorial"
mkdir -p "$SVLINK_WORK"/{input,schemas,repo,exports}
```

`SVLINK_WORK` 是存放私有数据的工作目录。需要更换位置时，在创建前修改路径；路径含空格时保留引号。输入和注释资源应存放在软件包/镜像之外。

### 方式 A：Conda

先确认 `conda --version` 可用，然后执行：

```bash
cd "$SVLINK_SOURCE"
conda env create -f env/conda/environment.yml
conda run -n svlink-local python -m pip install --no-deps .
conda run -n svlink-local python -m pip show svlink-local
conda run -n svlink-local svlink-web-local --help

svlink() {
  conda run --no-capture-output -n svlink-local svlink-local \
    --repo "$SVLINK_WORK/repo" "$@"
}
cd "$SVLINK_WORK"
svlink doctor
```

`env/conda/environment.yml` 创建名为 `svlink-local` 的环境，包含 Python 3.11 和 OpenJDK 17。pip 从当前目录的 `pyproject.toml` 安装随包项目，检查 `pip show` 输出的版本为 `1.0.4`。CLI 没有第三方 Python 运行时依赖，构建时仍可能下载 `setuptools>=68`。SVLink Format 转换需要 `java`、`javac` 和第 6 节中的 JAR。签名和 replay 需要支持 Ed25519 的 OpenSSL 3。`doctor` 不检查这些可选工具。

### 方式 B：Docker

先用 `docker version` 确认 Docker daemon 已启动，再从项目根目录执行：

```bash
cd "$SVLINK_SOURCE"
docker build -f env/docker/Dockerfile -t svlink-local:1.0.4 .
export SVLINK_IMAGE=svlink-local:1.0.4
SVLINK_GROUP=$(id -g)
if [ "$(uname -s)" = Darwin ]; then SVLINK_GROUP=0; fi

svlink() {
  docker run --rm --pull never --user "$(id -u):$SVLINK_GROUP" \
    -v "$SVLINK_WORK:/work" -w /work \
    "$SVLINK_IMAGE" --repo /work/repo "$@"
}
cd "$SVLINK_WORK"
svlink doctor
```

此命令用随包的 `env/docker/Dockerfile` 为本机构建 CLI 与资源管理器镜像，使用 Debian Bookworm、Python 3.11 和 OpenJDK 17。`svlink-local:1.0.4` 是本地镜像标签。构建上下文只包含程序所需文件。宿主机工作目录挂载到 `/work`，需要额外的 JAR 时按第 6 节复制。

| 宿主机路径 | 容器路径 | 用途 |
| --- | --- | --- |
| `$SVLINK_WORK` | `/work` | 持久化工作目录 |
| `$SVLINK_WORK/repo` | `/work/repo` | registry、资源包、管理页上传及任务 |
| `$SVLINK_WORK/input` | `/work/input` | 原始输入 |
| `$SVLINK_WORK/exports` | `/work/exports` | 导出文件 |

辅助函数始终传入 `--repo /work/repo`。`--rm` 删除容器，挂载的工作目录会保留。`--output` 等 CLI 参数使用容器内路径；后面的相对路径均从 `/work` 解析。组 ID 设置兼顾常见的 Docker Desktop/macOS 挂载，Linux 则使用当前 UID/GID。权限失败时应检查宿主目录所有权，而不是改用 root 完成全部分析。

### 确认安装入口

`doctor` 应输出 JSON，包含 `repository`、`packages`、`sqlite: "ready"`、`excluded: ["FAM", "PED", "dbNSFP"]`。新仓库的 `packages` 为 0；已有仓库可能更多。它检查基本仓库初始化，不核验参考基因组的科学正确性、Java 可用性或部署性能。

不使用辅助函数时，已安装 CLI 的默认仓库为 `~/.local/share/svlink`。可以在子命令前传入 `--repo`，或设置环境变量 `SVLINK_LOCAL_REPOSITORY`。命令及变量均区分大小写，请保持原样。

## 3. 注释人工合成示例

此时应位于 `$SVLINK_WORK`。示例资源**只覆盖 chr1**，声明 GRCh38，仅用于教学，并非真实增强子数据库。`redistribution: allowed` 只针对这里编造的记录，不代表真实资源获得了再分发许可。以下 `printf` 命令会生成真正以 Tab 分隔的文件。

```bash
printf '%s\n' \
  '##fileformat=VCFv4.2' \
  '##contig=<ID=chr1,length=248956422>' \
  '##INFO=<ID=SVTYPE,Number=1,Type=String,Description="SV type">' \
  '##INFO=<ID=END,Number=1,Type=Integer,Description="End position">' \
  > input/examples.vcf
printf '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n' >> input/examples.vcf
printf 'chr1\t1000\texample-1\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=2000\n' >> input/examples.vcf
printf 'chr1\t5000\texample-2\tN\t<DUP>\t.\tPASS\tSVTYPE=DUP;END=6500\n' >> input/examples.vcf
printf 'chr1\t900\t2100\texample_enhancer_1\nchr1\t5200\t6400\texample_enhancer_2\n' \
  > input/enhancers.bed

cat > schemas/enhancers.json <<'JSON'
{
  "id": "tutorial-enhancers",
  "coordinate": "local:tutorial-enhancers:1",
  "label": "Synthetic tutorial enhancers",
  "model": "interval",
  "domain": "regulatory",
  "format": "bed",
  "assembly": "GRCh38",
  "coordinateSystem": "0-based-half-open",
  "contigs": {"chr1": 248956422},
  "aliases": {"1": "chr1"},
  "columns": {"chrom": 0, "start": 1, "end": 2, "id": 3},
  "license": {"redistribution": "allowed"}
}
JSON

svlink import input/enhancers.bed --schema schemas/enhancers.json
REFERENCE=local:tutorial-enhancers:1
svlink list
svlink verify "$REFERENCE"
svlink annotate input/examples.vcf \
  --output repo/tasks/demo --resources "$REFERENCE" \
  --assembly GRCh38 --owner tutorial-demo
```

导入返回包含 64 位十六进制包摘要的 JSON 字符串。`REFERENCE` 通过不可变坐标 `local:tutorial-enhancers:1` 精确指定版本，不依赖列表顺序；`verify` 检查已安装文件的校验和。CLI 可显式选择未激活的已安装资源；管理页的 “Run with active resources” 则依赖激活状态。

**根据源码和坐标推导的预期结果（不是本轮实测结果）：** 输入变异数 2、命中的独立输入变异数 2、保留的输入/参考关系数 2。合成资源的 `resource-runs.json` 应为 `SUCCEEDED`，`rawHitCount: 2`，`matchedRecordCount: 2`。

| 输入 ID | 输入区间，1-based inclusive | BED 转换后的参考区间 | 重叠长度 |
| --- | --- | --- | ---: |
| `example-1` | `chr1:1000–2000` | `chr1:901–2100` | 1,001 bp |
| `example-2` | `chr1:5000–6500` | `chr1:5201–6400` | 1,200 bp |

闭区间重叠长度为 `min(end1,end2) - max(start1,start2) + 1`，BED 起点转换时加一。这些区间命中不能用于直接判断 SV 致病性。

任务应包含：

```text
svlink-tutorial/
  input/                         # 原始输入文件
  schemas/                       # 资源声明
  repo/
    registry.sqlite
    packages/<digest>/           # 不可变共享参考资源
    tasks/demo/
      results.sqlite
      analysis.lock
      engine-manifest.json
      resource-runs.json
      export/index.html
  exports/
```

注释完成后打印 JSON manifest。检查 `export/data/overview.json` 的 `variantCount` 及 `resource-runs.json` 的 `status`，不能只凭存在 HTML 就认定任务成功。本教程不承诺运行时间。`SUCCEEDED_ZERO_HITS` 表示该资源执行完成且零命中，不是执行失败，也不是变异良性的证据。

## 4. 打开和导出结果

### 先查看生成的摘要

用浏览器“打开文件”功能打开 `$SVLINK_WORK/repo/tasks/demo/export/index.html`。macOS 也可以运行：

```bash
open "$SVLINK_WORK/repo/tasks/demo/export/index.html"
```

本地引擎生成的报告始终标记 `offlineScope: summary_only`、`offlineExplorerAvailable: false`，这个小示例也一样。摘要和紧凑输入索引可以离线查看，完整共享参考属性则依赖 registry 解析。单独复制 `index.html` 不能得到完整报告，应保留旁边的资源文件及整个任务目录。

### 导出表格和便携报告

对本教程合成资源，在同一终端/工作目录执行：

```bash
svlink export-table repo/tasks/demo --output exports/summary.tsv.gz --scope summary
svlink export-table repo/tasks/demo --output exports/evidence.tsv.gz --scope evidence
svlink export-portable repo/tasks/demo --output exports/demo-report.zip
```

表格为 gzip 压缩 TSV，配套 `.manifest.json` 记录范围、行数和校验和。示例摘要表应有两条数据行，证据表也有两条，重叠长度分别为 1001、1200。证据导出包含候选关系及 `retained` 字段，因此真实过滤任务的表中可能包含被拒绝的候选。

**`demo-report.zip` 是 ZIP 压缩包，不是 HTML 文件。** 用文件管理器解压到新目录后，打开其中的 `index.html`，并保留其他配套文件。CLI 便携导出处理整个任务，没有筛选参数；默认限制为 20,000 条输入、500,000 条注释关系及 512 MiB 压缩参考详情。超过限制时保留原任务并使用表格导出，不能认为改用 ZIP 就能绕过详情/报告上限。

所有选中资源均须允许对应导出范围。`local-only`、`recipe-only` 资源可以本地注释，但会被这些表格、便携报告及 replay 导出门控拒绝，摘要表也一样。详情报告服务还会检查 `detail` 范围。不要仅为绕过限制而更改资源许可声明。

### 可选：使用本地报告服务

对允许 `detail` 范围的资源，Conda 可运行内置报告模块进行在线报告交互：

```bash
conda run --no-capture-output -n svlink-local \
  python -m svlink_report_export.serve_report \
  --report "$SVLINK_WORK/repo/tasks/demo/export" \
  --database "$SVLINK_WORK/repo/tasks/demo/results.sqlite" \
  --repository "$SVLINK_WORK/repo" --port 8895
```

打开终端实际打印的 `[REPORT] http://127.0.0.1:PORT/` 地址。8895 被占用时可能自动选择其他空闲端口。保持该进程运行，结束后按 Ctrl+C 停止。

该服务当前不会把所有 `sharedRef` 解析成完整 registry 属性：记录处理器读取任务内详情，而本地引擎把完整详情存放在共享资源包。因此不要把它视为本流程的完整参考详情浏览器。需要许可允许的完整离线详情时，使用上面的便携 ZIP。本地核查资源可先执行 `svlink query "$REFERENCE" chr1 1000 2000` 列出紧凑匹配记录，再复制某条记录的精确 `recordKey`，通过 `svlink detail "$REFERENCE" RECORD_KEY` 读取已保存属性；其中 `RECORD_KEY` 必须替换为实际键值。

报告服务只监听运行环境内部的 loopback，没有修改监听地址的参数；普通 Docker `-p` 映射无法访问，因此本教程的 Docker 报告查看采用便携 ZIP。下面的资源管理页是另一个服务，支持普通端口映射。

## 5. 使用本地浏览器管理页

根据已安装的环境选择对应命令。变量沿用第 2 节；另开终端时需先恢复变量。

Conda：

```bash
conda run --no-capture-output -n svlink-local svlink-web-local \
  --repo "$SVLINK_WORK/repo" --host 127.0.0.1 --port 8765
```

Docker：

```bash
docker run --rm --pull never --user "$(id -u):$SVLINK_GROUP" \
  -p 127.0.0.1:8765:8765 -v "$SVLINK_WORK:/work" \
  --entrypoint svlink-web-local "$SVLINK_IMAGE" \
  --repo /work/repo --host 0.0.0.0 --port 8765
```

打开启动时打印的完整 `http://127.0.0.1:8765/#token=...` 地址。使用 `127.0.0.1`，不要换成 `localhost`，因为 Host/Origin 检查要求该地址。token 在该管理进程存活期间有效，并非一次性链接。页面把它保存到浏览器 session storage 后移除地址栏中的 token；服务重启会生成新 token，需重新打开新的完整 URL。不要分享 token。

1. 在 **Installed resources** 激活目标版本，并在运行前停用无关资源；管理页会选择所有已激活资源。
2. 导入资源时，在 **Import custom annotation data** 选择文件、粘贴对应 schema，再点击 **Validate and convert**。
3. 在 **Annotate locally** 选择输入和匹配的 assembly，点击 **Run with active resources**。
4. 点击 **Refresh** 更新进度。导入完成为 `READY`，注释完成为 `COMPLETED`；出现 `FAILED` 时检查错误。
5. 在 **Tasks and job progress** 打开任务及变异，可进行基础 JSON 查看。目前页面只展示前 25 条输入变异，单条变异最多显示 100 条注释，并非完整的分页报告浏览器。需要更全面查看时，按许可使用上面的报告或表格流程。

上传文件存放在 `repo/uploads`，管理页生成的任务位于 `repo/tasks/<jobId>`。挂载平级的 `/data/uploads`、`/data/tasks` 不会持久化这些实际路径。CLI 示例任务也放在 `repo/tasks`，因此可被管理页发现。

管理页单文件上传上限为 500 MiB，worker 每次执行一个任务，有一小时超时及其他进程限制；CLI 的运行路径不同。较大任务应配置足够资源后使用 CLI。关闭浏览器不会停止任务。Ctrl+C 会停止管理服务，重启后未完成任务标记为失败，需重新提交；重试前先检查残留任务目录。

没有运维者配置签名目录时，**Official catalog** 为空是正常情况，镜像也不附带注释数据库。Sync/install 需要由运维者配置可信目录 URL、公钥、key ID 和下载主机白名单，不应使用来源不明的密钥或主机。

## 6. 导入自定义资源

保存原始来源文件，并记录提供方、release、assembly、校验和、许可条款。导入会校验文件结构并计算摘要，但不能独立证明文件确实属于所声明的来源版本或基因组组装。激活前检查 `packages/<digest>/manifest.json`、`schema.json`、`build-report.json`。

| 资源类型 | 必要声明及检查 |
| --- | --- |
| BED | `model: interval`、`format: bed`、`coordinateSystem: 0-based-half-open`，列索引从 0 开始，参照示例 |
| TSV | `format: tsv`，首行列名唯一，`columns` 可使用列名或从 0 开始的索引；声明坐标体系，可用 `fields` 指定 `string`、`integer`、`decimal`、`boolean` |
| GTF | `model: gene_feature`、`format: gtf`、`coordinateSystem: 1-based-inclusive`，基因/转录本/子特征层级、ID、链方向及区间包含关系一致 |
| 已知 SV VCF | `model: sv_event`、`format: vcf`、`coordinateSystem: 1-based-inclusive`，八列 sites-only，SV 类型必须受支持 |
| SVLink Format | 随包的 `ecc-alpha-5.1.jar`、JDK 和匹配的模型/schema，使用 `import-ecc` |

GTF 可从示例 schema 修改 `id`、`coordinate`、`label`、`model`、`format`、`coordinateSystem`、`contigs`、`aliases`、`license`，并删除 BED 专属 `columns`。文件须保留父级 gene/transcript 记录，不能仅含 exon。已知 SV VCF 的 chr1-only schema 模板如下：

```json
{
  "id": "study-known-sv",
  "coordinate": "local:study-known-sv:1",
  "label": "Study known SV",
  "model": "sv_event",
  "format": "vcf",
  "assembly": "GRCh38",
  "coordinateSystem": "1-based-inclusive",
  "contigs": {"chr1": 248956422},
  "aliases": {"1": "chr1"},
  "license": {"redistribution": "local-only"}
}
```

保存为 `schemas/known-sv.json`，把兼容的 sites-only 来源文件放在 `input/known-sv.vcf.gz`，然后运行 `svlink import input/known-sv.vcf.gz --schema schemas/known-sv.json`。准备好 GTF schema 后，可运行 `svlink import input/genes.gtf.gz --schema schemas/genes.json`。这些文件需由用户提供，不是内置示例。

导入兼容的 SVLink Format 文件时，先把自己的文件和 schema 分别放到工作目录下的 `input/resource.ecc` 和 `schemas/resource.json`。将随包的基础 JAR 复制到工作目录，确保 Conda 和 Docker 均能读取。`import-ecc` 和 `--ecc-jar` 是 CLI 的实际参数名。

```bash
cd "$SVLINK_WORK"
cp "$SVLINK_SOURCE/backend/libs/ecc-alpha-5.1.jar" input/ecc-alpha-5.1.jar
svlink import-ecc input/resource.ecc --schema schemas/resource.json --ecc-jar input/ecc-alpha-5.1.jar
```

真实分析应使用完整、权威的 contig 字典。所有选中资源必须使用完全相同的 contig 字典摘要及匹配的 assembly。`aliases` 将 `1` 映射到 `chr1` 只是命名转换，不是 liftover；输入染色体通过第一个资源的别名规则规范化。`unknownContigPolicy: exclude` 可以在导入**资源**时跳过未知 contig，不能作为跳过注释输入未知染色体的受支持方案。优先使用严格校验，显式协调输入与参考字典。

版本坐标采用 `namespace:name:version`。内容改变后复用原坐标会被拒绝，应升级版本再导入。导入不会自动激活；`svlink verify "$REFERENCE"` 校验文件完整性，`svlink activate "$REFERENCE"` 选择管理页使用的资源版本。既有任务继续固定到原始摘要。

## 7. 匹配语义和可复现性

准备并导入第 6 节文件后，真实已知 SV 分析的命令示例为：

```bash
svlink annotate input/study.vcf.gz \
  --output repo/tasks/study-v1 --resources local:study-known-sv:1 \
  --assembly GRCh38 --owner study-v1 --plan auto \
  --filters-json '{"require_type_match":true,"min_reciprocal_overlap":0.5}'
```

`input/study.vcf.gz` 需由用户提供。合成 BED 示例不需要这些配置。

- `--filters-json` 的匹配阈值及 `require_type_match` 仅作用于 `sv_event` 资源；不会用这些已知 SV 参数过滤 BED/GTF 重叠关系。默认不增加类型或覆盖比例阈值。
- 区间 reciprocal overlap 是输入覆盖比例与参考覆盖比例中的较小值。点状 INS 不适用区间比例，比例阈值不会把它当成区间证据进行判断，也不能据此推断插入序列一致。
- `--plan auto|indexed|scan` 控制查询执行方式，不改变生物学匹配定义。
- `--max-records N` 只处理前 N 条记录，不是随机抽样。完整分析时省略，并在解释统计量前检查 `analysisScope`、`maxRecords`。
- 解析器信任输入的 assembly 参数及 contig 声明，不会自动识别或转换基因组版本；含基因型/FORMAT、家系元数据的输入会被拒绝。从群体 VCF 开始时需另行生成并验证 sites-only 派生文件，该过程会丢失携带者和家系信息。

应保存原始输入及校验和、资源原件及来源记录、schema、完整 registry、完整任务目录、源码修订版本、运行时版本/镜像身份。`analysis.lock` 记录输入/引擎摘要、资源摘要、过滤参数、计划及范围；`engine-manifest.json`、`resource-runs.json` 记录执行/报告信息及各资源结果。共享参考详情位于被 pin 的 registry 包中，任务目录单独备份并不完整。复制 registry 前停止任务及管理服务，并完整保存 SQLite 状态。Conda 和 Dockerfile 的版本约束不能单独保证逐字节重现某个运行环境。

不同计数的含义不同：annotation hits 是保留的输入/参考关系数，annotated variants 是至少有一条保留关系的独立输入数，known-SV 数指参考记录数。多个资源命中不代表多个独立生物学确认。

### 可选：签名 replay

需要支持 Ed25519 的 OpenSSL 3 可执行程序，并且资源允许 `replay`、`locus` 范围。下面是在同一仓库内恢复的可选示例：

```bash
svlink keygen --private exports/replay-private.pem --public exports/replay-public.pem
svlink export-replay repo/tasks/demo --output exports/demo-replay.zip \
  --private-key exports/replay-private.pem --key-id tutorial-key
svlink import-replay exports/demo-replay.zip --output repo/tasks/restored-demo \
  --public-key exports/replay-public.pem --key-id tutorial-key --owner restored-demo
```

输出目录须为新目录或空目录，不要对已有密钥重复生成。私钥必须保密。Replay 恢复保存的候选关系，不会重新注释、打包已安装的参考资源，或认证上游来源真实性。换仓库时，目标仓库须预先安装锁定的全部资源摘要，并通过独立渠道信任签名公钥。

## 8. 常见问题与维护

| 现象 | 下一步 |
| --- | --- |
| `svlink: command not found` | 在当前终端重新定义第 2 节辅助函数；它不是安装命令。若缺失的是已安装可执行程序，从源码根目录重新安装。 |
| 找不到 Conda / Docker daemon 不可用 | 先安装或配置前置工具，再检查 `conda --version` / `docker version`。 |
| 仓库为空或位置不对 | 检查 `svlink doctor`、`svlink list`，导入/注释/导出使用同一显式仓库及 Docker 挂载。 |
| 八列/sites-only 错误 | 验证派生 VCF 只含八个固定字段，且没有 FORMAT/样本/家系声明，再用新任务路径重试。 |
| Multi-ALT/BND/不支持的类型 | 使用经过验证、适合该事件模型的流程，不要直接删去 ALT 或 breakend 表达来强行通过。 |
| 未知 contig / 超出范围 / 字典不一致 | 核对 assembly、权威长度和别名，重新构建兼容版本，经 `svlink list` 确认后重试。 |
| `Existing result cannot be overwritten` | 保留旧任务，改用新 `--output repo/tasks/demo-2` 和新 `--owner tutorial-demo-2`。 |
| `Immutable coordinate already points to different content` | 升级 schema 中的版本坐标后重新导入，对所选版本执行 `svlink verify`。 |
| Resource license forbids export/detail | 检查已安装包策略，继续许可允许的本地查看，或取得适当许可后构建正确版本。 |
| 管理页 403/token 错误 | 使用 `127.0.0.1` 重新打开本次启动的新完整 URL；本教程示例的映射端口与容器端口均保持 8765。 |
| 零命中 | 确认 `SUCCEEDED_ZERO_HITS`、assembly、坐标体系及过滤条件；执行成功且零命中不是临床结论。 |
| Docker 权限错误 | 检查 `$SVLINK_WORK/repo` 可写性、UID/GID 映射和 Docker Desktop 文件共享，再运行 `svlink doctor`。 |
| 缺少 `java`/`javac` 或 SVLink Format 转换失败 | 检查实际运行环境及兼容 JAR；`doctor` 不核验工具链兼容性。 |
| 便携导出超过上限 | 使用压缩表格或经过验证的更小任务；当前 CLI 的 `export-portable` 没有筛选参数。 |

Ctrl+C 或 CLI 失败后，先检查错误并保留诊断文件。残留 `analysis.lock` 不代表结果完成；修正原因后使用新任务路径重试。失败导出也可能留下不完整文件，应使用新导出名，并在使用表格前核对配套 manifest。

清理前应备份完整任务及其固定的 registry 包。仅删除任务目录不会释放 pin。只有明确退役该任务时，才能用记录中的 `taskId` 执行 `svlink release OWNER`，仍用于 replay/详情的任务不可释放。资源只有在不活跃且没有任何任务 pin 时才能删除：对明确引用使用 `deactivate`，再使用 `remove`，不要手动删除包目录。`input/` 中的原始文件与 registry 包分开保存。
