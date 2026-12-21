# 在 Linux 服务器构建 gene/RNA v2 注释资源

更新日期：2026-10-28。转换对象为 GRCh38 GENCODE/RefSeq、GRCh37 GENCODE/RefSeq 和 T2T-CHM13v2.0 RefSeq，共五份 gene annotation 资源；新格式为 `svevi-gene-rna/v2`，保留源属性、gene/RNA 层级、contig 范围和 gene 记录索引。GRCh37 的 `managed/resource.ecc` 是六列区间格式，没有 feature 层级，不能用于 gene/RNA 转换；runner 从现有 GTF.gz 生成临时 flat ECC，转换后删除 ECC 和 sidecar。CHM13 使用已有完整 13 列 flat GTF ECC。本次只生成并验证候选资源，不登录服务器、不改服务配置或旧资源；下面的 scp 和服务器命令由你执行。

## 1. 本机生成上传包

本机打包需要 Java JDK 17、Python ≥3.8、bash。运行时按 Java 8 字节码目标编译，服务器建议同样使用 Java 17；服务器只需 JRE，无需 javac、Maven 或整个 SVLink 项目。推荐优先用 Java 17；目录发布的 Errno 22 和 Python 关键字参数错误需要分别处理，不能归因于 Java 版本。

```bash
cd '/path/to/SVLink'
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export PATH="$JAVA_HOME/bin:$PATH"
export JAVA_BIN="$JAVA_HOME/bin/java"
export JAVAC_BIN="$JAVA_HOME/bin/javac"
export JAR_BIN="$JAVA_HOME/bin/jar"
mkdir -p data/releases
bash tools/annotation/package_gene_ecc_migration.sh \
  "$PWD/data/releases/svlink-gene-rna-v2-20261028-multiassembly-sharedfs-py36.tar.gz"
```

包内包含已构建的 annotation runtime、固定版本 SDFA/ECC JAR、转换入口、迁移入口、源元数据检查器和 SHA256 清单。大小约 35 MB（压缩前约 37 MB），不包含参考资源、VCF 或测试结果。输出已存在时拒绝覆盖；需要重新构建时换一个包名。打包命令必须成功后才上传；可使用 `bash ... && scp ...` 联动，避免构建失败后仍将同名旧包上传。旧包不会因修改本地源代码而自动更新。

## 2. 使用 scp 上传

以下沿用你已有的 `web.example.org:/srv/svlink/scripts/` 路径：

```bash
scp \
  '/path/to/SVLink/data/releases/svlink-gene-rna-v2-20261028-multiassembly-sharedfs-py36.tar.gz' \
  '/path/to/SVLink/data/releases/svlink-gene-rna-v2-20261028-multiassembly-sharedfs-py36.tar.gz.sha256' \
  web.example.org:/srv/svlink/scripts/
```

只上传几十 MB 的工具包；GRCh38 与 CHM13 从服务器已有 ECC 读取，GRCh37 从服务器已有 GTF.gz 和 assembly report 重建。若在 `compute01` 运行，需要确认它能访问上传目录和资源目录；不要假定两个节点一定共享文件系统。不需要把参考资源下载到本机再上传。

## 3. 在实际计算节点解包

下面开始是**你在服务器终端执行**的命令。新版独立迁移器需要 bash、Python ≥3.6、Java 17、系统 sort、ps 和 GNU `/usr/bin/time`（有些环境需安装名为 `time` 的系统包）。迁移器的最低 Python 版本不等于完整 SVLink 应用的部署要求。下面显式使用你已确认存在的 `/bin/python3`（3.6.8）；也可将 `PYTHON_BIN` 指向已有的较新 Python。

```bash
cd /srv/svlink/scripts && \
sha256sum -c svlink-gene-rna-v2-20261028-multiassembly-sharedfs-py36.tar.gz.sha256 && \
mkdir gene-ecc-migration-20261028-sharedfs-py36 && \
tar -xzf svlink-gene-rna-v2-20261028-multiassembly-sharedfs-py36.tar.gz -C gene-ecc-migration-20261028-sharedfs-py36

export RESOURCE_ROOT=/srv/svlink/resources
export GENE_MIGRATION_DIR=/srv/svlink/scripts/gene-ecc-migration-20261028-sharedfs-py36/svlink-gene-rna-v2
export GENE_OUTPUT="$RESOURCE_ROOT/releases/2026-10-27-gene-rna-v2/all/gene-rna-v2"
export JAVA_BIN="$HOME/bin/java17"
export PYTHON_BIN=/bin/python3

"$JAVA_BIN" -version
"$PYTHON_BIN" --version
df -h "$RESOURCE_ROOT"
bash "$GENE_MIGRATION_DIR/migrate_genome_annotation_resources.sh" --help
```

上述校验、建目录、解包使用 `&&` 联动，前一步失败即不解包。`mkdir` 要求这个解包目录不存在；重新运行请换目录，不覆盖正在使用的工具。转换输出目录 `GENE_OUTPUT` 也必须不存在。`JAVA_BIN` 使用你服务器上已经存在的 `$HOME/bin/java17`；若路径不同请替换为实际可执行文件。安装了 `java17` 不会自动改变 `java` 的解析结果。本机导出的 `JAVA_HOME`、`JAVA_BIN` 也不会经由 `scp` 传入服务器，需要在实际运行节点重新设置。包内已有编译产物，因此迁移步骤不调用 `javac` 或 `javac17`。

## 4. 核对服务器上的源资源

服务器只读盘点确认以下输入路径存在。GRCh38 两份和 CHM13 RefSeq 是完整 13 列 GTF ECC；GRCh37 两份请使用原始 GTF.gz 和与之配套的 assembly report：

```bash
export GENCODE38_ECC="$RESOURCE_ROOT/ecc-rebuild/gene/GENCODE_v50_GRCh38.ecc"
export REFSEQ38_ECC="$RESOURCE_ROOT/ecc-rebuild/gene/RefSeq_RS2025_08_GRCh38.ecc"
export GENCODE37_GTF="$RESOURCE_ROOT/managed/gencode/GRCh37/v44lift37/downloads/20261018T034806Z-88a394fd/gencode.v44lift37.annotation.gtf.gz"
export GENCODE37_REPORT="$RESOURCE_ROOT/managed/gencode/GRCh37/v44lift37/downloads/20261018T034806Z-88a394fd/assembly-report.txt"
export REFSEQ37_GTF="$RESOURCE_ROOT/managed/refseq/GRCh37/GCF_000001405.25_GRCh37.p13/downloads/20261018T035050Z-bcd3e972/GCF_000001405.25_GRCh37.p13_genomic.gtf.gz"
export REFSEQ37_REPORT="$RESOURCE_ROOT/managed/refseq/GRCh37/GCF_000001405.25_GRCh37.p13/downloads/20261018T035050Z-bcd3e972/assembly-report.txt"
export REFSEQ_CHM13_ECC="$RESOURCE_ROOT/releases/2026-10-09/ecc-builds/20261012T150038Z-24278/T2T-CHM13v2.0/RefSeq_CHM13/RefSeq_CHM13.ecc"

for f in "$GENCODE38_ECC" "$REFSEQ38_ECC" "$GENCODE37_GTF" "$GENCODE37_REPORT" \
         "$REFSEQ37_GTF" "$REFSEQ37_REPORT" "$REFSEQ_CHM13_ECC"; do
  test -s "$f" || { echo "Missing input: $f" >&2; exit 1; }
done
gzip -t "$GENCODE37_GTF" "$REFSEQ37_GTF"
ls -lh "$GENCODE38_ECC" "$REFSEQ38_ECC" "$GENCODE37_GTF" "$REFSEQ37_GTF" "$REFSEQ_CHM13_ECC"
```

GRCh37 的 `managed/.../builds/.../resource.ecc` 只含 `contig, contig_rank, start, end, source_record_id, attributes`，feature 类型及 transcript/gene 层级已经不存在，不能从它构建 gene model。迁移器检查 flat ECC 的 13 列 schema、指定 assembly、源 SHA256 和包内 JAR 完整性；GTF 路径额外经过 gzip 完整性及 assembly-report 检查，并验证构建出的 ECC metadata。

## 5. 顺序构建并完整验证五份资源

```bash
export GENE_BUILD_HEAP=768m
export GENE_SOURCE_HEAP=4g
export GENE_SOURCE_THREADS=2
export GENE_MIN_FREE_GIB=30
export JAVA_BIN="$HOME/bin/java17"

nohup bash "$GENE_MIGRATION_DIR/migrate_genome_annotation_resources.sh" \
  --gencode "$GENCODE38_ECC" \
  --refseq "$REFSEQ38_ECC" \
  --gencode-grch37-gtf "$GENCODE37_GTF" \
  --gencode-grch37-assembly-report "$GENCODE37_REPORT" \
  --refseq-grch37-gtf "$REFSEQ37_GTF" \
  --refseq-grch37-assembly-report "$REFSEQ37_REPORT" \
  --refseq-chm13 "$REFSEQ_CHM13_ECC" \
  --output "$GENE_OUTPUT" \
  > /srv/svlink/scripts/gene-rna-v2-migration.log 2>&1 &
echo "迁移进程 PID: $!"
```

资源按顺序处理。两份 GRCh37 GTF.gz 会先由固定版本 `AnnotationEccProgram` 生成临时 flat ECC，默认每个源构建 JVM heap 为 4g、线程数为 2；gene/RNA 转换和回读分别使用一个 768m heap 的 JVM，sort 缓冲区约 64M。heap **不是进程树硬内存上限**。本机已有的 GRCh38 转换测得 RSS 约 431–492 MB，不能代表新增 GTF 构建的服务器峰值；以 `*-source-build.time.log` 和迁移报告为准。五份资源依次执行，不会同时启动多个 JVM。

本机 GRCh38 v2 测得：GENCODE 构建 324 s、完整校验 163 s、临时峰值约 17.55 GB；RefSeq 构建 133 s、校验 58 s、临时峰值约 6.99 GB。工作文件位于输出目录同一文件系统的 staging 目录，校验成功后原子发布。建议至少预留 30 GiB；新增两份 GRCh37 GTF 构建会增加运行时间和少量源 ECC 暂存空间，服务器资源版本更大时应增加余量。转换按资源顺序进行，临时峰值不直接累加。

只转换其中一个资源时，可省略另一个参数。程序在输出父目录用可读写 fd 获取非阻塞 flock，避免并行迁移争抢临时空间；NFS 是否正确支持 flock 仍取决于节点挂载配置。Linux 最终发布使用 `renameat2(RENAME_NOREPLACE)`，启动时会先探测实际文件系统是否支持；仅遇到 EINVAL、ENOSYS 或 EOPNOTSUPP 时改用原子、排他的符号链接创建，不使用会覆盖目标的普通 rename。权限错误等其他异常仍直接失败。兼容模式最终路径是目录符号链接，数据保存在同级隐藏的 `.输出目录名.building-*` 目录；这是正式结果的实体目录，成功后也不能当作临时文件删除。两种模式均拒绝覆盖空目录、已有文件或悬空符号链接。日志及 `migration.json` 记录 `publicationMode` 和 `backingDirectory`。

## 6. 查看状态、时间、内存、临时空间

```bash
tail -f /srv/svlink/scripts/gene-rna-v2-migration.log
```

日志第一行 `Working directory: ...` 给出 staging 路径。成功前正式 `GENE_OUTPUT` 不存在，这是正常行为；不要手动把 staging 改名。完成后日志显示 `PASSED: ...`。

```bash
python3 - "$GENE_OUTPUT" <<'PY_STATUS'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
report = json.loads((root / 'migration.json').read_text())
assert report['status'] == 'PASSED', report
for resource in report['resources']:
    print('\n资源:', resource['id'])
    print('源记录:', resource['source']['recordCount'])
    print('新文件 MB:', round(resource['bytes'] / 1e6, 3))
    print('完整回读:', resource['verification']['exactFeatures'])
    phases = [('conversion', resource['conversionMetrics']),
              ('verification', resource['verificationMetrics'])]
    if 'buildMetrics' in resource['sourceInput']:
        phases.insert(0, ('source build', resource['sourceInput']['buildMetrics']))
    for phase, m in phases:
        rss = m['peakRssBytes']
        print(phase, '秒:', round(m['seconds'], 2),
              '单进程峰值 RSS MB:', None if rss is None else round(rss / 1e6, 2),
              '进程树采样峰值 RSS MB:', round(m['peakProcessTreeRssBytesSampled'] / 1e6, 2),
              '新增临时空间采样峰值 GB:', round(m['peakNewTreeBytesSampled'] / 1e9, 3))
print('\n完成:', root)
PY_STATUS
```

每个资源保留 `*-source-build.log`（仅 GTF 输入）、`*-preflight.log`、`*-convert.log`、`*-verify.log` 和对应 `.time.log` / `.metrics.json`。迁移日志显示实际 Python、Java 路径和版本，`migration.json` 另存 `pythonExecutable`、`pythonVersion`、`javaExecutable` 和 `javaVersion`，便于检查实际使用的解释器。250 ms 的目录/进程树采样可能遗漏短暂尖峰，目录逻辑大小不等于物理磁盘占用。GNU time 原始输出保留 CPU、I/O、RSS 等指标。

正常失败会保留 `.输出目录名.building-*` 及 `migration.json` 的 FAILED 状态；preflight 诊断见 `*-preflight.log`，Java 异常见 `*.time.log`。`kill -TERM` 上述迁移 PID 会停止活跃的转换进程组后释放锁；`kill -KILL` /节点掉线无法执行清理，可能留下 RUNNING 状态和临时文件，应核对进程后再人工清理。失败结果不会发布为可用的新目录，重跑前先定位原因，选择新的输出路径。

## 7. 产物与服务配置

成功目录包含本次选择的模型文件、`migration.json`、`catalog.entries.json` 和诊断日志：

```text
gene.gene-rna.ecc
refseq.gene-rna.ecc
gene-grch37.gene-rna.ecc
refseq-grch37.gene-rna.ecc
refseq-chm13.gene-rna.ecc
migration.json
catalog.entries.json
*-preflight.log
*-convert.log / *.time.log / *.metrics.json
*-verify.log / *.time.log / *.metrics.json
```

全字段校验恢复每条 source ordinal 的原 feature，检查重复/丢失、全部属性、源 SHA256 和 assembly。`catalog.entries.json` 是新资源的候选登记信息，使用最终绝对路径；它**不是包含 GWAS/dbNSFP 等全部资源的完整 catalog**，不要直接覆盖现有完整配置。

格式转换完成不等于服务已经迁移。后续切换需同时满足：

1. 注释计算使用上传包内兼容 gene/RNA v2 的 `runtime/annotate-ecc-svlink.jar` 及其固定依赖，不能只换 ECC 后继续用旧 annotation JAR。
2. 普通 ECC catalog 中按 `id` 和 `assembly` 分别登记：`gene`/`refseq` 对应 GRCh38，`gene_grch37`/`refseq_grch37` 对应 GRCh37，`refseq_chm13` 对应 T2T-CHM13v2.0，并添加 `geneModelSchema=svevi-gene-rna/v2`。保持其余资源和各自 release 信息。当前后端 TaskService 只接受 GRCh38；GRCh37/CHM13 只能保留为候选，直到 assembly 选择、contig 规范化和端到端注释支持完成。确认后端实际解析的资源根目录覆盖新文件：当前后端若发现根目录下有 `ecc-rebuild` / `ecc` 会优先选该子目录，不能假定 releases 中的新文件自动可用。若后端需要接受 flank 参数，还需要当前版本 TaskService/Invoker 的配套支持。
3. 当前 `LocalResourceRepository` shared-package 导入器不是本次格式，不能把该 ECC 当现有 package 直接安装。
4. 新增上下游关系仍单独保存在 `gene-context.tsv.gz`；网页当前仍显示原 feature overlap。默认 up/down 各 1000 bp 是查询参数，没有写死到参考基因坐标。

本脚本只完成资源转换和验证，保留现有服务与旧资源，便于随后在测试配置中切换和回退。

## 本地验证边界

格式、规范化输入和迁移打包测试通过。迁移端到端使用小型 ECC 与 GTF.gz，覆盖五份资源的 GRCh38/GRCh37/CHM13 assembly 分配、GRCh37 临时源 ECC 构建、完整 feature 回读、源文件保持不变、已有输出和中途出现的输出均拒绝覆盖、锁冲突、assembly 错配、JAR 篡改，以及终止 supervisor 后子进程回收。脚本和文档命令的语法检查通过。

这次没有登录服务器，也未在 Linux/NFS 实际运行；Linux/NFS 的发布能力、锁和实际资源版本由服务器首次执行的预检及日志确认。2026-10-28 新增回归测试注入服务器报告的 EINVAL，覆盖启动探测、五资源转换、符号链接发布及发布期间目标出现时拒绝覆盖；这不等同于实际 Linux/NFS 挂载测试。完整 CN405 科学一致性与基准使用相同的未改动 v2 转换/读取实现，详见项目内 `docs/gene-feature-ecc-results-20261027.md`。

## 8. 2026-10-28：发布探测报 Errno 22

若日志停在 `.gene-publish-probe-*/right` 并报告 `Invalid argument`，失败来自输出目录的无覆盖发布预检，此时尚未创建转换 staging，也未运行资源转换。常见原因是共享文件系统或内核不支持 `renameat2(RENAME_NOREPLACE)`；日志中的 Java 版本打印本身不是异常。

使用本文新版 `20261028-multiassembly-sharedfs-py36` 包，重新在本机打包、上传，在服务器解压到新目录，再按第 4–5 节重跑。不要直接修改旧包脚本后绕过 SHA256 校验。旧源 ECC、GTF 不需要重建或删除；正式输出路径尚不存在时可沿用原 `GENE_OUTPUT`。请使用新的日志文件，保留本次失败日志。

兼容模式日志会显示 `Publication mode: symlink-noreplace`；全部验证通过后仍须看到 `PASSED:`。`ls -ld "$GENE_OUTPUT"` 显示指向隐藏实体目录的链接是正常结果。不要删除链接所指的实体目录；迁移报告的 `backingDirectory` 可用于确认。

## 9. 2026-10-28：Python 3.6.8 报 capture_output 错误

若日志为 `__init__() got an unexpected keyword argument 'capture_output'`，请检查实际解释器。服务器已确认 `/bin/python3` 是 Python 3.6.8；旧迁移器在 Java 版本检查、进程内存监控和源 ECC preflight 三处使用了 Python 3.7 才支持的 `capture_output` / `text` 参数。它在第一次调用时就停止，尚未开始资源转换。这是迁移脚本的解释器兼容性问题，不是 ECC 损坏或 Java 转换异常。

当前 `sharedfs-py36` 包将三处调用统一替换为 `stdout=subprocess.PIPE`、`stderr=subprocess.PIPE`、`universal_newlines=True`，并增加 Python 版本预检与解释器记录。无需升级系统 Python，可按第 1–5 节换用该包。

如果已有 Python ≥3.8，也可以继续使用已上传的 `sharedfs` 包，无需再次传包。先验证候选解释器，再重跑原迁移命令：

```bash
# 使用你已有的 Conda 安装；若此路径不存在，请选择真实存在的解释器。
export PYTHON_BIN="$HOME/miniconda3/bin/python3"
test -x "$PYTHON_BIN" && "$PYTHON_BIN" -c \
  'import sys; print(sys.executable); print(sys.version); assert sys.version_info >= (3,8), "Python >=3.8 required for the previous bundle"'
export JAVA_BIN="$HOME/bin/java17"
```

仅在上述检查成功后执行原来的 `nohup bash ...` 命令。`PYTHON_BIN` 必须 `export`，迁移器才会继承它；终端显示 `(base)` 并不能保证 `python3` 来自 Conda。请使用新日志名，保留失败日志。

本地验证采用完整小型迁移流程，注入 Python 3.6 的 subprocess 关键字限制和共享文件系统 EINVAL，同时检查正常转换、内存采样、preflight 和不覆盖发布；另验证 Python 3.6 语法解析及过旧版本的启动提示。本地没有真实 Python 3.6.8 或服务器挂载环境，这些验证不等于服务器实测。
