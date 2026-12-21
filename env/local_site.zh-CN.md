# 使用 Conda 部署完整 SVLink 1.0.4 本机网站

本教程从同一个源码包安装命令行工具、资源管理器和完整网站。先用 Conda 准备工具链，再在该环境中用 pip 安装随包的 `svlink-local` 项目。第 3 至 5 节使用 `env/local_site.sh` 构建并启动 React 前端和 Spring/Java 后端，生成七类合成资源，验证注释、详情和导出。只需要 CLI 或资源管理器时，请看 [CLI 教程](README.zh-CN.md)。

在 macOS 或 Linux 上使用 Bash。Windows 用户请在 WSL2 的 Linux 环境中安装 Conda 并运行 Bash。全程使用指定的 Conda 前缀，无须激活环境。首次运行 Conda、pip、Maven 和 npm 需要网络。先用小样例检查磁盘与内存，16 GiB 内存仅为入门建议。网站默认只监听本机，Conda 与 Docker 部署应使用不同的数据目录。

从 Help 单独下载的 Markdown 中，相对链接指向解压后的源码。可在源码目录中打开 `env/local_site.zh-CN.md` 阅读。文末的历史排错记录不能代替对本次安装的验证。

## 1. 下载并校验源码包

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

三个 JAR 均为整站所需。`SDFA5.0.jar` 与 `ecc-alpha-5.1.jar` 用于构建注释运行时，`ecc-alpha-5.1-web.jar` 是独立的 Maven 依赖。第 8 节的可选 registry 网站注释还需要单独提供的 `backend/libs/annotate-ecc.jar`，请按 `backend/src/main/java/com/fudan/sdfa/service/LocalInputParser.java` 核对摘要和接口。构建生成的 `annotate-ecc-svlink.jar` 不能替代它。

## 2. 选择数据目录并创建 Conda 环境

先通过本单位支持的发行方式或管理员安装 Conda。本教程从 `conda --version` 可用开始。项目配方提供 Python 3.11、OpenJDK 17、Maven 3.9、Node.js 22（含 npm）和 pip；无须预装宿主 Maven/Node。

下列默认路径会展开为登录用户目录下的真实绝对路径。需要其他磁盘时现在修改。科研数据放在源码目录外；首次安装验收使用新前缀，重启则始终使用同一数据目录。新环境不等于清空 Maven/npm 缓存。

```bash
# Run in Bash, from the extracted source root.
export SVLINK_HOME="$HOME/SVLink-data"
export SVLINK_CONDA_PREFIX="$HOME/SVLink-conda-1.0.4"
umask 077
mkdir -p "$SVLINK_HOME/logs"
conda --version
export CONDARC="$SVLINK_SOURCE/env/conda/condarc.yml"
export CONDA_CHANNEL_PRIORITY=strict
export CONDA_SSL_VERIFY=true
conda config --show-sources > "$SVLINK_HOME/logs/conda-sources.txt"
conda config --show channels channel_alias channel_priority ssl_verify \
  > "$SVLINK_HOME/logs/conda-config.txt"
cat "$SVLINK_HOME/logs/conda-config.txt"
cat env/conda/environment.yml
```

本地 `condarc.yml` 设置严格优先级和正常 TLS 校验，不修改全局 Conda 文件。Conda 仍可能合并其他配置来源，不能声称仅设置 `CONDARC` 即完全隔离。环境 YAML 使用官方 conda-forge 的完整 URL 和 `nodefaults` 指定求解源。既要查看保存的有效配置，也要检查创建日志的实际 Channels 列表；预期只使用 `conda-forge` 及其平台/noarch 子目录。如果实际访问镜像、defaults 或其他源，停止并保留日志交管理员检查，不应记作本配方成功。单独出现 defaults 通知不等于安装包来自该源，应核对 explicit 包 URL。配置诊断留作私有记录，分享前去除凭据和 token。

单独执行下一块。创建失败会退出当前 Bash，防止继续使用不存在的环境。解决问题后重新打开 Bash，恢复上面的变量。

```bash
if test -e "$SVLINK_CONDA_PREFIX"; then
  printf '%s\n' "Prefix already exists: choose a new SVLINK_CONDA_PREFIX for first-install testing."
  exit 1
fi
if conda env create --prefix "$SVLINK_CONDA_PREFIX" \
    --file "$SVLINK_SOURCE/env/conda/environment.yml" --no-default-packages \
    > "$SVLINK_HOME/logs/conda-create.log" 2>&1; then
  cat "$SVLINK_HOME/logs/conda-create.log"
else
  create_status=$?
  cat "$SVLINK_HOME/logs/conda-create.log"
  printf 'Environment creation failed, exit=%s. Stop here.\n' "$create_status"
  exit "$create_status"
fi
test -d "$SVLINK_CONDA_PREFIX/conda-meta" || exit 1
conda list --prefix "$SVLINK_CONDA_PREFIX" --explicit \
  > "$SVLINK_HOME/logs/conda-explicit.txt"
conda env export --prefix "$SVLINK_CONDA_PREFIX" \
  > "$SVLINK_HOME/logs/conda-resolved.yml"
```

TLS/SSL 错误表示安装失败，不是应用构建失败。检查单位代理、网络和证书信任；必要时在重试前将 `CONDA_SSL_VERIFY` 设置为管理员认可的 CA 证书包绝对路径，并记录这项变化。保留证书校验，不使用 `--insecure` 或 `ssl_verify: false`。保留失败的目录和日志，以新前缀重新验收。R1 练习在访问继承的 USTC 镜像时失败，尚未创建环境或启动网站。

证明每个工具均来自选定前缀。Conda OpenJDK 可能装在 lib/jvm，未提供 bin/java；须选择前缀中的实际 JDK，并把其 bin 与前缀 bin 放在 PATH 最前。R2 包安装成功，但原身份检查选到了宿主 Java/Node，不能仅凭包存在就继续。每次新开 shell 都要恢复路径变量及下面这块工具选择。

```bash
export SVLINK_PYTHON="$SVLINK_CONDA_PREFIX/bin/python"
export SVLINK_JAVA_HOME="$(conda run --prefix "$SVLINK_CONDA_PREFIX" \
  "$SVLINK_PYTHON" -c 'import pathlib,sys
p = pathlib.Path(sys.argv[1]).resolve()
candidates = [p / "lib/jvm", p / "lib/jvm/Contents/Home", p]
for home in candidates:
    java = home / "bin/java"
    if java.is_file() and java.resolve().is_relative_to(p):
        print(java.resolve().parent.parent)
        break
else:
    raise SystemExit("No JDK inside chosen prefix")' "$SVLINK_CONDA_PREFIX")"
test -n "$SVLINK_JAVA_HOME" || exit 1
export JAVA_BIN="$SVLINK_JAVA_HOME/bin/java"
export JAVAC_BIN="$SVLINK_JAVA_HOME/bin/javac"
export JAR_BIN="$SVLINK_JAVA_HOME/bin/jar"
export PYTHON_BIN="$SVLINK_PYTHON"
export JAVA_HOME="$SVLINK_JAVA_HOME"
export PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_PYTHON" - "$SVLINK_CONDA_PREFIX" <<'PY'
import pathlib, shutil, subprocess, sys
prefix = pathlib.Path(sys.argv[1]).resolve()
print("Python:", sys.executable, sys.version)
for name, option in [("java","-version"), ("javac","-version"),
                     ("jar","--version"), ("mvn","-version"),
                     ("node","--version"), ("npm","--version")]:
    path = pathlib.Path(shutil.which(name) or "/missing").resolve()
    assert path.is_relative_to(prefix), (name, "outside chosen prefix", path)
    print(name, path, flush=True)
    subprocess.run([str(path), option], check=True)
PY
```

要求 Python 3.11、Java/javac/jar 17、Maven 3.9、Node 22；记录随 Node 安装的 npm 版本。命令缺失、版本不符、可执行路径在前缀外时停止。验收时保存输出及实际环境导出文件。

### 在 Conda 环境中安装随包 CLI 和资源管理器

回到已校验的源码根目录。`.` 指向含 `pyproject.toml` 的当前目录。pip 构建时可能需要下载 `setuptools>=68`。检查 `pip show` 中的版本是否为 `1.0.4`，安装位置是否在所选前缀下，并确认两个入口都能显示帮助。

```bash
cd "$SVLINK_SOURCE"
conda run --prefix "$SVLINK_CONDA_PREFIX" python -m pip install --no-deps .
conda run --prefix "$SVLINK_CONDA_PREFIX" python -m pip show svlink-local
conda run --prefix "$SVLINK_CONDA_PREFIX" svlink-local --help
conda run --prefix "$SVLINK_CONDA_PREFIX" svlink-web-local --help
```

`svlink-web-local` 启动的是本地资源管理页。继续执行第 3 节来部署完整网站。网站构建脚本会将同一项目和报告依赖装入 `$SVLINK_HOME/python`，后文的私有资源脚本使用这个独立环境。

## 3. 配置、构建并生成参考资源

任何命令失败都应停止。configure 在 `"$SVLINK_HOME"` 下生成 `local.yml`、`resources.yml`、`site.json` 和私有目录。默认后端/前端端口为 8083/5176；启动前可在 configure 命令后添加 `--backend-port 8085 --frontend-port 5178` 选择空闲端口。记录实际端口，使用 start/check 打印的地址。

当前构建工具会将前端源码复制到新构建代，排除原有 node_modules/dist，并在副本中运行 npm ci，不修改源码目录的前端依赖。Conda、npm、Maven 使用缓存时应如实记录，新前缀不能证明从零下载。旧构建仍可能引用源码前端，退役前请保留其路径。

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh configure --home "$SVLINK_HOME"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh preflight --home "$SVLINK_HOME"
df -h "$SVLINK_HOME"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh build --home "$SVLINK_HOME"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh demo --home "$SVLINK_HOME"
cat "$SVLINK_HOME/private-demo/verification.json"
cat "$SVLINK_HOME/private-demo/deployment.json"
cat "$SVLINK_HOME/resources.yml"
```

preflight 检查工具存在、SQLite RTree 和 JDK，不代替完整版本核实，也不证明任务能够进入队列。它检查源码所在卷；数据所在文件系统也要检查。默认使用率达到 80% 暂停任务启动，90% 视为临界。真实分析前先释放空间或选择合适磁盘；受控 QA 的特殊处理见第 9 节。

build 在 `"$SVLINK_HOME/python"` 创建私有 Python venv、安装报告依赖，构建 Java 注释运行时、后端 JAR 和前端。npm ci 及其他构建日志保存在 `"$SVLINK_HOME/logs"`，文件在 `"$SVLINK_HOME/builds"`，并更新 runtime 链接。前端副本为 frontend-source，具有独立 node_modules，旁边保存相同版本教程 Markdown。Maven 打包跳过单元测试。共享 Python venv 和部分脚本仍依赖源码，请保留解压后的源码目录。

demo 的 `"$SVLINK_HOME/private-demo/verification.json"` 必须显示 `status: PASSED`。这验证生成的 SVLink Format、坐标、SV 筛选、基因模型以及独立 lookup/保守性工具；不启动 HTTP、不提交网站任务、不验证浏览器导出。demo 将七资源 catalog 和真实绝对路径写入 `"$SVLINK_HOME/resources.yml"`。成功和失败的生成目录都保留；不要向同一目录重跑 demo。先查日志，再为重试选择新 home/output。

查看 `"$SVLINK_HOME/private-demo/deployment.json"` 和 `"$SVLINK_HOME/resources.yml"`。普通 SVLink Format 模式使用 `sdfa.annotation-resource-root`、`sdfa.annotation-catalog` 和 `svlink.gene-locus-root`；registry/package 和 dbNSFP 设置保持空值。修改已有键，不追加重复 YAML 节。`local.yml` 在 `resources.yml` 之后加载；如果旧配置包含冲突资源路径，在停止服务时删除或更新相应键。

### 独立调整本地 Web 的 VCF 行数和长度上限

初始化完成后，在服务启动前或停止时编辑 `$SVLINK_HOME/local.yml` 下的 `svlink.limits`。该文件在 `resources.yml` 后加载。按下方结构编辑已有 YAML 键，保留配置中的其他键。

```yaml
svlink:
  limits:
    max-input-records: 100000
    max-sv-length-bp: 3000000000
```

默认上限分别是 50,000 行和 1,000,000 bp。修改或省略一项不影响另一项；省略采用默认值，不会关闭上限。不要用 0 或负数表示无限。下例覆盖 89,520 行的 HG002 测试输入，并把长度上限设为 3 Gb；这两项仍为有限上限。上传先校验完整文件，任务只取前 N 条数据行，依次检查无效坐标和长度；被筛掉的行不从后续补齐。无效坐标筛查没有关闭开关，且不等同于按参考序列校验所有端点。

启动或重启后执行下列命令（如更改过端口，用实际端口），核对 `maxInputRecords` 和 `maxSvLengthBp`。任务完成后，用 Input Summary 或任务目录的 `input-filtering.json` 核对 `consideredRecords`、`skippedByRecordLimit`、`removedByInvalidInterval` 和 `removedByLength`。

```bash
curl -fsS http://127.0.0.1:8083/svlink/api/v1/system/config
```

## 4. 启动并检查 HTTP 就绪

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh start --home "$SVLINK_HOME"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh check --home "$SVLINK_HOME"
printf 'Upload this absolute file: %s\n' "$SVLINK_HOME/private-demo/sources/input.vcf"
```

默认页面为 `http://127.0.0.1:5176/svlink/submit/annotate`。后端配置接口为 `http://127.0.0.1:8083/svlink/api/v1/system/config`；Swagger 须直接访问后端 `http://127.0.0.1:8083/svlink/swagger-ui.html`。端口按实际配置替换。前端只代理 API，访问前端 Swagger 路径不是文档可用性检查。

start 等待就绪后返回，后台服务继续运行。check 检查前端 HTML、后端直接 API JSON、前端代理 API JSON 和 catalog；预期七个可用合成资源。HTTP 200、空资源列表或能打开页面均不能证明任务验收通过。诊断日志在 `"$SVLINK_HOME/logs/backend.log"`、`frontend.log`、`application.log`。任务元数据使用 H2，注释索引使用 SQLite，无须额外数据库服务。

## 5. 验收任务、详情与导出

在浏览器文件选择器中打开第 4 节打印的目录，选择 `input.vcf`。浏览器不会展开 `$SVLINK_HOME`，请使用已打印的真实绝对路径。选择 GRCh38 和全部七个合成资源，首次不启用额外匹配阈值。私下保存 Task ID。

网页接受 `.vcf`、`.vcf.gz`、`.vcf.bgz` 和未压缩的 `.bed`。VCF 中的样本列会被丢弃，不进行基因型分析。可解析的单 ALT BND 会按断点端点拆成多个点位子事件，但仍对应一条输入 SV；这些结果是坐标匹配，不是跨染色体区间重建，也不能证明重排已解析。多 ALT VCF 会被拒绝；特定 caller 的易位编码可能需要选择对应解析配置。

下表是从合成源计算的预期，不代表新一轮执行已经成功。输入包括 chr1:120-180 的 `POSITIVE_DEL`、`TYPE_MISMATCH_DUP`，以及 chr1:10000-10060 的 `NEGATIVE_DEL`。预期三条输入、两条被注释，阴性输入无关联。

| 资源 ID | 每条阳性输入的未筛选关联数 | 检查内容 |
| --- | ---: | --- |
| private_interval | 1 | PRIVATE_INTERVAL 为 100-200，包含端点的重叠为 61 bp |
| private_known_sv | 2 | 启用类型匹配前，DEL 和 DUP 参考记录均命中 |
| private_clinical | 1 | 合成 CLNSIG，不构成临床结论 |
| private_regulatory | 1 | tissue=synthetic_tissue；target=PRIVATE_G1 |
| private_point | 1 | 150 位点，重叠 1 bp；1E-400 保留为文本 |
| private_conservation | 2 | 源评分 0.2、0.8，仅为属性 |
| private_gene | 4 | PRIVATE_G1 / PRIVATE_T1，完整模型含 250-300 的第二个外显子 |

逐项查看 Resource execution。任务可能为 `COMPLETED_WITH_ERRORS`；缺失资源或执行失败不能当成有效零命中对照。检查 Input Summary、参考记录详情、原始属性和 Genome locus。同一 contig 上包含端点的重叠为 `max(0, min(end1,end2)-max(start1,start2)+1)`；不同 contig 的重叠为零。普通区间没有转录本结构图。

再次提交同一 VCF，启用 Require type match，最小 reciprocal overlap 为 0.5。按输入顺序，known-SV 保留数应为 1、1、0，clinical 为 1、0、0；其他资源证据保持不变。BED 的 SV 类型为 UNKNOWN，因此类型验收使用此 VCF。

在 Variant explorer 选择参考属性并下载 TSV.gz；生成 HTML 后下载的是 ZIP，须完整解压再打开其中 `index.html`，保留旁边文件。资源许可和导出预算可能独立于注释失败。用已准备的 Python 检查下载文件，将以下示例绝对文件名换成实际下载名称：

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" - "$HOME/Downloads/your-table.tsv.gz" "$HOME/Downloads/your-report.zip" <<'PY'
import csv, gzip, pathlib, sys, zipfile
with gzip.open(sys.argv[1], "rt") as stream:
    rows = list(csv.reader(stream, delimiter="\t"))
assert len(rows) > 1, "Inspect selected export scope and expected rows"
print("TSV header:", rows[0], "data rows:", len(rows) - 1)
with zipfile.ZipFile(sys.argv[2]) as archive:
    assert archive.testzip() is None, "Corrupt ZIP"
    assert any(pathlib.PurePosixPath(name).name == "index.html" for name in archive.namelist())
    print("ZIP entries:", len(archive.namelist()))
PY
```

核对导出行、属性与筛选范围一致，确认解压报告能打开。压缩包完整不等于注释正确。记录实际 Task ID、各资源结果、详情检查和下载文件名；这些步骤完成后才可认定网站可用。

## 6. 准备真实私有来源

主要流程生成普通 SVLink Format catalog 和完整基因 locus 模型。第 8 节可选 registry 会替换普通 catalog 的选择，不会把包追加进去。资源标签描述证据，不会自动增加算法。

下表描述的是用于构建私有参考资源的源文件，不是用户上传注释的查询文件。特别是，`sv_event` 转换器对 BND/TRA 的限制不代表第 5 节中的网页输入处理也不支持 BND。

| 来源 | 准备方式和含义 |
| --- | --- |
| BED 区间 | 无表头、真实制表符、0-based half-open；存储起点 = BED 起点 + 1 |
| 调控/剂量区间 TSV | 表头、显式列映射；仅重叠与源属性 |
| 位点/关联 TSV | start/end 映射至同一位置；保留标识、重复、缺失及微小 P 值文本；不是等位基因匹配或新 GWAS |
| 已知/临床 SV VCF | sv_event 模型；恰好八列 sites-only、单 ALT、DEL/DUP/INV/CNV/INS；不支持 BND/TRA/多 ALT，保留临床证据 |
| GTF | 完整 gene/transcript/exon/CDS 层级、子 ID、链和包含关系；gene BED 只有区间，GFF 须单独验证归一化 |
| 坐标评分 TSV | 位点/区间重叠；不计算加权保守性汇总或 SV 致病性评分 |
| 兼容 SVLink Format | 真实 schema、匹配发行 JAR、审核后的 catalog，不是任意文件改名 |
| BigWig 保守性 | 独立转换/批处理；通用网站任务不执行 phyloP/phastCons 加权汇总 |
| 无坐标 lookup | 仅存储/收集；网站注释需要另外实现 key-join 适配 |
| dbNSFP | 新任务禁用，见第 8 节 |

根据上游发行或实验参考文档确定组装。切换组装选择不执行 liftover。真实数据应从同一权威参考 FASTA 的 `.fai` 建立完整字典，供一起选择的所有资源使用。把 `1` 别名映射为 `chr1` 仅改变命名。demo 只有 chr1 子集，不能直接与全基因组资源混用。明确 contig 长度、别名、坐标制及未知 contig 策略。

使用 UTF-8 和真实制表符。原生 schema 的 `fields` 类型为 `string/integer/decimal/boolean`；可选管理器的标准 TSV 适配器要求 `contig/startPos/endPosition/ID`（位点省略 endPosition），其 `fieldTypes` 为 `string/int32/int64/float64`，两者不同。不要把 BED/VCF/GTF 当标准 TSV 上传。

原生私有导入器中，精确科学数值和标识应声明为 string，例如 `"fields": {"pValue": "string"}`。TSV decimal 仅接受有限且通过当前十进制值往返检查的数值，即 `Decimal(str(float(value))) == Decimal(value)`：decimal 0.2 可接受，decimal 1E-400 会拒绝，string 1E-400 原样保留。这不保证精确二进制浮点表示，也不保留末尾零等原始格式。缺失源 token 在 SVLink Format 属性中写为 `.`，原始 token 保留在源/原始记录数据中，始终与数值零区分。

迁移提示：这些原生导入器修复不会自动修复旧 SVLink Format，旧文件可能含下溢为零或字面 null 的属性。受影响资源须从保留的来源/schema 以新 coordinate、output、catalog 重新生成，核对 Java 输出、浏览器详情和导出，同时保留旧任务依赖。该修复未改变独立的共享 registry 转换器。

保留原始文件、提供者/发行/获取日期、已有源 URL、SHA-256、许可及转换记录。区分零与缺失，科学标识保留为文本，`1e-400` 等值避免数值下溢。结构验证不能证明上游身份或组装声明正确。

## 7. 构建并安装两个自定义资源

先完成前面的七资源任务验收，将其保留为任务 A，保存可用基因模型及原 gene reference。下面的练习复制合成调控和完整基因示例，更改身份，分别构建新代，再安装经过验证的组合 catalog。它有意保留合成 chr1 坐标及许可。使用真实来源时先编辑数据和 schema：真实组装/字典/别名、列映射/字段、标签、新 coordinate 和实际许可。不能将合成数据的导出许可复制给他人数据。

共享 locus root 始终保持为 demo 首先安装的 `"$SVLINK_HOME/private-demo/gene-locus-store"`，后续构建通过 --locus-store 指向它。历史任务固定 source/index 摘要，但从当前全局 root 解析，仅保留另一个旧目录并不足够。将经过验证的不可变 source/index 版本持续加入同一 store，不切换为 genes-v1、不重置、不覆盖旧模型。以下命令要求构建器已支持 --locus-store；若提示未知选项，应取得匹配的修正源码，不能删掉该参数继续。

```bash
mkdir -p "$SVLINK_HOME/my-sources"
cp "$SVLINK_HOME/private-demo/sources/regulatory.tsv" "$SVLINK_HOME/my-sources/enhancers.tsv"
cp "$SVLINK_HOME/private-demo/sources/regulatory.schema.json" "$SVLINK_HOME/my-sources/enhancers.schema.json"
cp "$SVLINK_HOME/private-demo/sources/gene.gtf" "$SVLINK_HOME/my-sources/genes.gtf"
cp "$SVLINK_HOME/private-demo/sources/gene.schema.json" "$SVLINK_HOME/my-sources/genes.schema.json"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" - "$SVLINK_HOME" <<'PY'
import json, pathlib, sys
home = pathlib.Path(sys.argv[1])
for name, resource_id, label in [
    ("enhancers", "my-enhancers", "My synthetic enhancers"),
    ("genes", "my-genes", "My synthetic genes")]:
    path = home / "my-sources" / (name + ".schema.json")
    schema = json.loads(path.read_text())
    schema.update(id=resource_id, coordinate="local:" + resource_id + ":v1", label=label)
    path.write_text(json.dumps(schema, indent=2) + "\n")
PY
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" env/local_site_private_resources.py build \
  --source "$SVLINK_HOME/my-sources/enhancers.tsv" \
  --schema "$SVLINK_HOME/my-sources/enhancers.schema.json" \
  --category regulatory --output "$SVLINK_HOME/enhancers-v1" \
  --runtime "$SVLINK_HOME/runtime/annotation" \
  --locus-store "$SVLINK_HOME/private-demo/gene-locus-store"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" env/local_site_private_resources.py build \
  --source "$SVLINK_HOME/my-sources/genes.gtf" \
  --schema "$SVLINK_HOME/my-sources/genes.schema.json" \
  --category gene --output "$SVLINK_HOME/genes-v1" \
  --runtime "$SVLINK_HOME/runtime/annotation" \
  --locus-store "$SVLINK_HOME/private-demo/gene-locus-store"
```

`"$SVLINK_HOME/private-demo/sources"` 还提供 `interval.bed/interval.schema.json`、`known_sv.vcf/known_sv.schema.json`、`clinical.vcf/clinical.schema.json`、`point.tsv/point.schema.json`、`conservation.tsv/conservation.schema.json`；相应 category 为 interval、known_sv、clinical、point、conservation。dosage、other 用于普通区间。临床 SV 存为 known_sv 以支持类型筛选；位点/评分显示为 Other，evidenceFamily 保留含义。known_sv 要求 sv_event 模型，标签不能推断 SVTYPE。

每次构建生成 SVLink Format/schema/provenance、审计日志、commands.json、catalog.json、deployment.json；基因构建将已验证模型加入指定的稳定共享 locus store。单次构建的 catalog 只选择该资源。下方组合明确安装两个资源，替换 demo 的七项选择；保留原有生成目录，将 SVLink Format 路径归于共同根目录，检查 ID、组装、字典、摘要，并在同一稳定 store 中打开历史与新基因 reference。这是显式的进阶组合示例，不是通用 catalog 合并工具。

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" - "$SVLINK_HOME" <<'PY'
import hashlib, json, pathlib, sys
from tools.result_export.gene_locus_store import LocusReader
home = pathlib.Path(sys.argv[1]).resolve()
target = home / "catalogs" / "custom-v1.json"
if target.exists():
    raise SystemExit("Use a new catalog generation; existing catalog retained")
entries, ids, dictionary = [], set(), None
for generation in ("enhancers-v1", "genes-v1"):
    folder = home / generation
    deployment = json.loads((folder / "deployment.json").read_text())
    root = pathlib.Path(deployment["resourceRoot"]).resolve()
    catalog = json.loads(pathlib.Path(deployment["catalog"]).read_text())
    assert len(catalog) == 1
    for original in catalog:
        entry = dict(original)
        assert entry["id"] not in ids
        ids.add(entry["id"])
        ecc = (root / entry["path"]).resolve(strict=True)
        assert ecc.is_relative_to(root) and ecc.is_relative_to(home)
        schema = json.loads((ecc.parent / "schema.json").read_text())
        identity = (schema["assembly"], schema["contigs"], schema.get("aliases", {}))
        if dictionary is None:
            dictionary = identity
        assert identity == dictionary, "Assembly/dictionary/alias mismatch"
        assert entry["assembly"] == schema["assembly"] and entry["available"] is True
        provenance = json.loads((ecc.parent / "provenance.json").read_text())
        digest = hashlib.sha256()
        with ecc.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        assert digest.hexdigest() == provenance["eccSha256"], "SVLink Format checksum mismatch"
        if entry["category"] == "gene":
            demo_catalog = json.loads((home / "private-demo/catalog.json").read_text())
            demo_gene = next(row for row in demo_catalog if row["id"] == "private_gene")
            assert entry["geneModelSchema"] == demo_gene["geneModelSchema"], "Gene model schema mismatch"
            reference = json.loads((ecc.parent / "locus-reference.json").read_text())
            with LocusReader(deployment["geneLocusRoot"], reference) as reader:
                assert reader.get("PRIVATE_G1", chrom="chr1"), "Synthetic gene model missing"
        entry["path"] = str(ecc.relative_to(home))
        entries.append(entry)
assert ids == {"my-enhancers", "my-genes"}
# Historical task A and custom task B must share one stable root.
shared_store = home / "private-demo/gene-locus-store"
for folder, resource_id in [(home / "private-demo", "private_gene"),
                            (home / "genes-v1", "my-genes")]:
    deployment = json.loads((folder / "deployment.json").read_text())
    assert pathlib.Path(deployment["geneLocusRoot"]).resolve() == shared_store.resolve()
    reference = json.loads((folder / "resources" / resource_id / "locus-reference.json").read_text())
    with LocusReader(shared_store, reference) as reader:
        assert reader.get("PRIVATE_G1", chrom="chr1"), "Historical/custom model unavailable"
    print("Reachable gene source/index:", reference["sourceSha256"], reference["indexSha256"])
target.parent.mkdir(parents=True, exist_ok=True)
with target.open("x") as stream:
    json.dump(entries, stream, indent=2)
    stream.write("\n")
print("sdfa.annotation-resource-root =", home)
print("sdfa.annotation-catalog =", target)
print("svlink.gene-locus-root =", home / "private-demo" / "gene-locus-store")
print("Validated catalog paths/checksums/schema identity and synthetic gene model")
PY
```

安装配置前停止服务。下面的备份命令用于首次安装 custom-v1，后续更新请选择新备份名。

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh stop --home "$SVLINK_HOME"
```

```bash
cp "$SVLINK_HOME/resources.yml" "$SVLINK_HOME/resources.before-custom-v1.yml"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" - "$SVLINK_HOME" <<'PY'
import json, pathlib, sys
home = pathlib.Path(sys.argv[1]).resolve()
# JSON documents are valid YAML; write one complete resource configuration.
value = {"svlink": {"gene-locus-root": str(home / "private-demo/gene-locus-store")},
         "sdfa": {"annotation-resource-root": str(home),
                  "annotation-catalog": str(home / "catalogs/custom-v1.json"),
                  "local-repository": "", "public-resource-packages": "",
                  "dbnsfp-context-ecc": "", "dbnsfp-context-ecc-grch37": ""}}
(home / "resources.yml").write_text(json.dumps(value, indent=2) + "\n")
PY
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh start --home "$SVLINK_HOME"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh check --home "$SVLINK_HOME"
```

打印的 root 为实际数据 home 绝对路径；catalog 是 `"$SVLINK_HOME/catalogs/custom-v1.json"`，locus root 是 `"$SVLINK_HOME/private-demo/gene-locus-store"`。核对 local.yml 没有冲突键。页面应可选 my-enhancers、my-genes。上传原来打印的 input.vcf，选中这两个资源，不加额外阈值。每条阳性输入应有一条 enhancer 关联（61 bp，synthetic_tissue/PRIVATE_G1）和四条 gene 关联，阴性输入两个资源均为零。打开 PRIVATE_G1/PRIVATE_T1，检查第二外显子 250-300；再次验收导出。只有保留合成来源时这些预期才成立，真实数据须独立计算阳性/阴性对照。

更新时采用新 coordinate（如 `local:my-enhancers:v2`）、新输出目录、新组合 catalog 名，相应修改示例脚本路径及预期 ID。普通构建拒绝已有输出，但不会跨目录检查 coordinate 唯一性；不可变性须自行维护。旧任务仍引用的 SVLink Format、schema、locus store、runtime 必须保留，不要编辑/删除旧模型。registry 的摘要冲突保护不能推用于普通 SVLink Format。

将新 custom 任务保留为 B。在 custom catalog 生效时，重新打开历史任务 A，核对 PRIVATE_G1/PRIVATE_T1 和 250-300 的第二外显子；切换后重新生成 A 的 HTML 并检查新 ZIP，下载切换前已准备的 ZIP 不能证明当前模型可达。B 的模型/详情和新生成 HTML 也要检查。空闲时 stop/start，再重复 A/B 基因详情及新 HTML 生成。恢复 demo 选择后继续重复 A/B 检查。两任务在同一稳定 root 下均可读、可重新导出前，不宣称更新/历史持久化验收通过。

恢复 demo 选择时，停止服务，将 resources.before-custom-v1.yml 恢复为 resources.yml，再 start/check 并确认七资源列表。历史任务仍需其原始依赖。

## 8. 进阶分支与限制

### 可选 Registry

另见 [CLI 教程](README.zh-CN.md) 和 [资源管理器参考](annotation_resources_manage/README.md)。registry 使用 interval、sv_event、gene_feature 模型，要求显式激活和摘要 linkage；普通 SVLink Format 构建没有导入 registry 包。registry 注释前先取得匹配的可选输入解析器 JAR，import/query 本身不验证该解析器。所有命令继续处于选定前缀：

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_CONDA_PREFIX/bin/svlink-local" --repo "$SVLINK_HOME/repository" \
  import "$SVLINK_HOME/my-sources/enhancers.tsv" --schema "$SVLINK_HOME/my-sources/enhancers.schema.json"
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_CONDA_PREFIX/bin/svlink-local" --repo "$SVLINK_HOME/repository" verify local:my-enhancers:v1
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_CONDA_PREFIX/bin/svlink-local" --repo "$SVLINK_HOME/repository" activate local:my-enhancers:v1
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  env PYTHON="$SVLINK_PYTHON" SVLINK_LOCAL_REPOSITORY="$SVLINK_HOME/repository" \
  bash env/annotation_resources_manage/run.sh linkage --assembly GRCh38
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_CONDA_PREFIX/bin/svlink-local" --repo "$SVLINK_HOME/repository" query local:my-enhancers:v1 chr1 120 180
```

复制查询返回的真实 recordKey 到 detail：

```bash
# Replace ACTUAL_RECORD_KEY with a key from the preceding query.
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_CONDA_PREFIX/bin/svlink-local" --repo "$SVLINK_HOME/repository" \
  detail local:my-enhancers:v1 ACTUAL_RECORD_KEY
```

复制的合成数据应在阳性区间返回 enhancer；chr1:10000-10060 返回零。安装到网站时先 stop，在 `"$SVLINK_HOME/resources.yml"` 已有的 sdfa.local-repository、sdfa.public-resource-packages 中填写返回的绝对仓库路径和精确逗号分隔摘要，再按第 4 节 start/check。返回的 springArguments 是 JSON 数据，不是 shell 命令。确认单个 registry 资源可选，再做阳性/阴性任务、详情及导出验收。此模式替换普通 SVLink Format 选择；allowlist 的名称不会发布私有数据。registry 基因包有自己的 loci，与普通 locus store 不同，包模式不支持 gene-flank 控件。

变更激活包后重新生成 linkage 并重启；旧任务保持固定摘要。registry 的 local-only/recipe-only 允许本地注释，但当前表格/便携导出（包括摘要表）会被拒绝。普通 SVLink Format 走不同许可路径。按钮存在不等于取得许可，始终保留真实源政策。

### 既有 Gene SVLink Format

使用维护者审核过的 catalog、SVLink Format，核实组装、schema、计数与索引查询。保留 geneModelSchema；停止服务后，向固定共享 store 安装新索引版本，并生成新 catalog：

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  "$SVLINK_HOME/python/bin/python" tools/annotation/install_gene_locus_indexes.py \
  --catalog "$SVLINK_HOME/resources/catalog.json" --resource-root "$SVLINK_HOME/resources" \
  --store "$SVLINK_HOME/private-demo/gene-locus-store" --output-catalog "$SVLINK_HOME/resources/catalog-with-loci-v1.json" \
  --runtime "$SVLINK_HOME/runtime/annotation" --java "$JAVA_BIN"
```

这里要求预先取得实际兼容文件，不是 demo 自动生成的路径。预期 INSTALLED、CATALOG_NOT_ACTIVATED；更新 catalog 键但保持同一稳定共享 locus root，再重启并重复新旧任务基因详情、新生成 HTML 验收。gene BED 不能产生完整转录本模型。迁移已有独立 store 时，必须先将所有仍被引用的 source/index 版本安装或验证到稳定 root，再切配置；把多个 store 的共同父目录当 root 不符合 source/index 两层布局。

### dbNSFP 与专门分析

当前版本拒绝包含 dbNSFP 的新注释任务。请保持该资源禁用、相关路径留空。历史转换工具仅用于维护既有数据，不属于本版本的网站安装步骤。

## 9. 重启、备份与排错

关闭浏览器不会停止服务。先等待重要任务和导出结束，再执行：

```bash
conda run --no-capture-output --prefix "$SVLINK_CONDA_PREFIX" \
  env PATH="$SVLINK_CONDA_PREFIX/bin:$SVLINK_JAVA_HOME/bin:$PATH" \
  bash env/local_site.sh stop --home "$SVLINK_HOME"
```

预期 `Managed services stopped`，数据保留。次日恢复源码/home/prefix 绝对路径和工具选择块，`cd "$SVLINK_SOURCE"` 后 start/check。普通重启不必创建环境、构建或重跑 demo。源码更新后 stop/build/restart，保持前端/后端/runtime 匹配并保留历史生成目录。默认 web/注释堆各 2 GiB、一个活跃任务、一个资源线程；原生内存另计。

备份源码修订、源/JAR 摘要、实际环境导出、npm/Maven 缓存来源、构建日志、配置、原始来源/schema、所有引用的 SVLink Format/locus/runtime 或固定 registry 包，以及完整任务目录。拷贝 H2/SQLite 状态前停止服务。单独任务目录不含共享参考详情；本机仍有保留/过期策略，重要结果须提前导出。

| 现象 | 下一步 |
| --- | --- |
| Conda 创建失败 | 保留日志/退出码；核实实际源、网络/代理/CA，修复后用新前缀 |
| 工具/版本不符 | 重做前缀内来源核实，不用宿主工具替代 |
| 缺少 JAR/systemPath 错误 | 按 `manifest.sha256` 核对三个随包 JAR，包括独立的 web JAR |
| 端口占用 | 启动前改配对端口，不停止无关服务 |
| UI 可开而 API 失败 | 检查直接/代理 JSON 和前后端日志；HTML 回退不是 API 成功 |
| 空/缺失资源 | 检查绝对 catalog/root、available 项、local.yml 冲突；registry 需 linkage |
| 零命中 | 对照阳性数据、组装/字典/坐标、覆盖和筛选，查看资源执行状态 |
| 无基因结构图 | 检查完整层级和正确的 locus 后端/store |
| 导出失败 | 检查实际许可、预算、错误及下载 gzip/ZIP |
| 输出已存在 | 使用新 coordinate/目录/catalog，保留失败和历史生成目录 |
| 队列暂停/上传拒绝 | 检查真实上传/结果文件系统使用率以及后端磁盘水位错误 |

本 launcher 的权威磁盘设置为 `"$SVLINK_HOME/local.yml"` 中的 `svlink.limits.disk-high-watermark` 和 `svlink.limits.disk-critical-watermark`，默认 0.80/0.90。托管服务会清除继承的 SVLINK/SDFA/Spring 覆盖，因此停止时修改这两个既有 YAML 键，再重启。只改 sdfa.disk-* 不能覆盖所有准入检查。system/config 仅公开部分限额，不能证明实际磁盘阈值。

仅在明确授权、隔离的微型 QA 中，评审者可能针对接近满盘情况采用 0.95/0.98，并记录理由、空闲字节、重启及真实任务准入结果。这是有上下文的测试偏差，不是默认安装步骤，也不建议真实数据照用。不要静默放宽水位；优先释放空间或使用其他卷。

常用诊断：`df -h "$SVLINK_HOME"`、`tail -n 80 "$SVLINK_HOME/logs/backend.log"`、`tail -n 80 "$SVLINK_HOME/logs/frontend.log"`。Task ID 和私有路径须保密。

## 10. 验收证据状态

R3 初步证据：AI 学生复用 R2 前缀，实际执行的工具均位于其中，版本为 Python 3.11.18、JDK/javac/jar 17.0.18、Maven 3.9.16、Node 22.23.4、npm 10.9.9、pip 26.2.2。configure/preflight/build/demo/start/check 均退出 0；build 145 秒、demo 12 秒（含 Conda 开销，不是性能承诺），8092/5183 已有七资源及 HTTP 就绪。运行复用开发机缓存，并采用明确授权的隔离 QA 磁盘水位偏差。该初步报告尚未证明任务/详情/导出/重启或历史 A/B 验收，不能据此宣布最终部署通过。

2026-11-05 R1 AI 学生练习在 Conda 环境创建阶段因继承源 SSL EOF 失败；R2 从官方包 URL 创建环境成功，但工具身份门槛失败，这两份记录均未证明网站、任务或导出成功。写作/后端评审均为独立 AI 角色，不是真人可用性研究或认证。七类合成测试不能证明真实数据库获取、全基因组科学正确性、任意 SVLink Format 兼容性、dbNSFP、专门保守性/lookup 算法或跨平台安装。Docker 的验收结果应单独核对。

