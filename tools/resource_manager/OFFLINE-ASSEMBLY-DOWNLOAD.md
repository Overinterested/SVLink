# GRCh37 下载超时：本地下载、服务器登记、计算节点转换

适用情况：web01 到 gnomAD Google Storage、UCSC 的下载连接超时。本次服务器日志中的三项资源没有成功下载，不能启动转换，也不能将失败记录改为成功。

2026-11-05 本机 bounded GET 检查均得到 HTTP 206，读取前 4096 bytes 并核对格式签名；这只证明本机当时可以读取链接，不证明服务器网络可用或整个文件已下载。

| 资源 | GRCh37 官方文件响应大小（bytes） | 约 GiB |
| --- | ---: | ---: |
| gnomAD SV r2.1 | 104527888 | 0.10 |
| phyloP100way | 9558040733 | 8.90 |
| phastCons100way | 5777277074 | 5.38 |

原文件共约 14.38 GiB。本地和服务器输入存储均需要足够空间；ECC 转换另需最终 ECC 和临时排序空间，不能只按原文件大小分配磁盘。不要把 Java 80g 堆上限当作总内存上限。

本次工具验证：资源管理完整测试集 64 项通过，耗时 57.168 秒；包含跨机器目录重定位导入、重复导入、篡改拒绝、路径越界拒绝，以及既有 ECCSort/索引测试。三个资源分别完成两轮 bounded 链接检查；尚未通过本流程下载三个完整原文件。

## 1. 在 Mac 上下载

从当前项目执行，不连接服务器运行转换。Python 需要 >=3.9。以下选择一个固定目录；重新执行时复用成功下载，失败尝试保留日志。新版恢复脚本会把同资源、同 URL、带有效续传条件的未完成文件复制到新 attempt，再通过 HTTP If-Range 校验后续传，原失败文件及日志保留。远端返回 HTTP 200 时重新下载，禁止错误追加。

恢复脚本默认 `COLLECTION_DOWNLOAD_TIMEOUT_SECONDS=180`（单次网络读取等待上限，非总任务时长）、`COLLECTION_DOWNLOAD_ATTEMPTS=10`，可在启动前 export 调整。每下载约 256 MiB 在对应 operations 日志中写出 `[DOWNLOAD_PROGRESS]`。短响应保留续传条件；完整文件格式/校验错误则清除续传条件，防止拼接坏文件。

```bash
cd '/path/to/SVLink'
export LOCAL_INPUT='/opt/SDFA_5.0/resources/grch37-offline-20261105'
mkdir -p "$LOCAL_INPUT"
df -h "$LOCAL_INPUT"

# 可先不加 --run 查看下载计划。
bash tools/resource_manager/recover_assembly_downloads.sh download \
  --directory "$LOCAL_INPUT"

export LOCAL_LOG="$LOCAL_INPUT/download-$(date +%Y%m%dT%H%M%S).log"
nohup bash tools/resource_manager/recover_assembly_downloads.sh download \
  --directory "$LOCAL_INPUT" --run \
  > "$LOCAL_LOG" 2>&1 < /dev/null &
echo "PID: $!"
echo "Log: $LOCAL_LOG"
tail -f "$LOCAL_LOG"
```

每项先做两轮有限量链接检查，再下载文件及 chrom.sizes / assembly report。HTTP 长度、格式前缀、MD5/SHA-256、下载时间和原始操作日志保存在该目录；没有执行 gzip -t，也没有在 Mac 进行 ECC 转换。Ctrl+C 退出 tail 不会停止后台下载。

任务结束后检查结果：

```bash
python3 - "$LOCAL_INPUT/transfer.json" <<'PY'
import json, sys
v = json.load(open(sys.argv[1]))
for r in v['resources']:
    print(r['key'], r['source']['bytes'], r['source']['sha256'])
print('Not ready:', v['notReady'])
assert len(v['resources']) == 3 and not v['notReady'], 'Some downloads are not complete'
PY
```

成功项会复用。若部分资源失败，可重新执行 download；不要删除其原始失败日志。对原文件没有官方已固定校验值时，本地产生的 MD5/SHA-256 是传输一致性证据，不应标为官方校验通过。

## 2. 从 Mac 传到服务器

先上传 v5 工具包（约几百 KB），共享目录中解压；此操作不执行转换：

```bash
scp data/resource-management/svlink-assembly-completion-20261105-v5.tar.gz \
  data/resource-management/svlink-assembly-completion-20261105-v5.tar.gz.sha256 \
  web.example.org:/srv/svlink/resources/
```

整个下载目录包含原始文件、依赖、操作记录和 transfer.json，不要只复制三个原始文件。rsync 可重跑续传网络传输，不使用 --delete：

```bash
ssh web.example.org 'mkdir -p /srv/svlink/resources/incoming/grch37-offline-20261105'
rsync -avh --partial --progress "$LOCAL_INPUT/" \
  web.example.org:/srv/svlink/resources/incoming/grch37-offline-20261105/
```

## 3. 在 compute01 登记已传输资源

本步不访问外网，也不进行 ECC 转换，但会流式读取原文件计算哈希，因此放在计算节点执行。

```bash
export ROOT=/srv/svlink/resources
export RM="$ROOT/script/assembly-completion-20261105-v5"
export PYTHON_BIN=/opt/conda/bin/python3
export INCOMING="$ROOT/incoming/grch37-offline-20261105"
cd "$ROOT"
sha256sum -c svlink-assembly-completion-20261105-v5.tar.gz.sha256
mkdir -p "$RM"
tar -xzf "$ROOT/svlink-assembly-completion-20261105-v5.tar.gz" -C "$RM"

export ADOPT_LOG="$ROOT/management/assembly-adopt-$(date +%Y%m%dT%H%M%S).log"
nohup bash "$RM/recover_assembly_downloads.sh" adopt \
  --directory "$INCOMING" --root "$ROOT" --run \
  > "$ADOPT_LOG" 2>&1 < /dev/null &
echo "PID: $!"
echo "Log: $ADOPT_LOG"
tail -f "$ADOPT_LOG"
```

正常结果包含三条 `[ADOPTED_VERIFIED]`；重复执行已登记同一内容时是 `[SKIPPED_EXISTING]`。不加 --run 可做校验预览，但仍需读取全部文件计算哈希。校验源文件/依赖的字节数、MD5/SHA-256 和原下载 manifest，一致后建立标准 latest-download.json。已有不同内容的成功下载会拒绝替换，须人工复核版本。

服务器保留过去失败下载日志，新增 management/offline-imports/*.json。新的下载 manifest 中 offlineDownloadEvidence 指向本机原下载时间、机器和证据；导入时间与原下载时间分别记录，不能把网络传输或服务器导入速度当作官方下载速度。

**incoming 目录成为本代源文件的正式保存位置，登记后不要删除或移动。** 原文件未重复复制，已有活动 catalog 不变。

## 4. 登记结束后，在 compute01 转换

确认步骤 3 已退出成功再运行，不能边传输/登记边转换。

```bash
conda activate sdfa-ucsc-tools
export BIGWIGINFO_BIN="$CONDA_PREFIX/bin/bigWigInfo"
export BIGWIGTOBEDGRAPH_BIN="$CONDA_PREFIX/bin/bigWigToBedGraph"
export JAVA_BIN="$HOME/bin/java17"
export JAVAC_BIN="$HOME/bin/javac17"
export ECC_JAR="$ROOT/runtime/ecc-alpha-5.1.jar"
export PLAN="$ROOT/management/assembly-completion-20261105-plan"
source "$RM/assembly_completion.env"
"$PYTHON_BIN" "$RM/assembly_runtime.py"

export CONVERT_LOG="$ROOT/management/assembly-convert-offline-$(date +%Y%m%dT%H%M%S).log"
nohup bash "$RM/complete_assembly_resources.sh" convert "$PLAN" \
  --root "$ROOT" \
  --only gnomad_sv@GRCh37@main,phastcons@GRCh37@main,phylop@GRCh37@main \
  --run --refresh-inventory \
  > "$CONVERT_LOG" 2>&1 < /dev/null &
echo "PID: $!"
echo "Log: $CONVERT_LOG"
tail -f "$CONVERT_LOG"
```

转换、ECCSort、contig range、百万 bp 起点/终点双索引与验证仍在计算节点运行，三个资源串行处理。两个评分资源记录数很大，排序/验证可能耗时较长。五个 LiftOver 候选不在本次补下载范围；dbNSFP 继续排除。所有结果完成后仍需目标组装真实查询验收，不能自动视为已上线。

## gnomAD r2.1 的两条原始坐标越界记录

真实原文件共 387,477 条记录。本次检查发现：源行 332992 的 `gnomAD-SV_v2.1_DUP_17_45077` 和源行 333002 的 `gnomAD-SV_v2.1_DUP_17_45082`，BED end 均为 81196000，超过 GRCh37 chr17 字典长度 81195210 共 790 bp。严格边界检查因此退出；不是内存不够，也不应改用 GRCh38 字典或截短原始坐标。

v6 工具包提供 `recover_gnomad_grch37.py`，仅对已复核 SHA-256 为 `c843ff53b4bf36c7f733cb08565860065b3b0189375d135e33db0886381598d8` 的原文件采用两条精确的 ID/contig/start/end 排除规则。两条完整属性和原坐标写入 `excluded.jsonl`，metrics 记录丢弃原因；其余预期 387,475 条进行转换、ECCSort 和索引验证。原文件、失败历史保留。其他越界仍失败，规则不匹配也失败。该候选不是完整包含所有官方记录的镜像，使用和发布时应附带隔离说明。

在原批次结束后，于 compute01 用新工具目录单独重试 gnomAD，不中断已有评分任务：

```bash
export ROOT=/srv/svlink/resources
export RM="$ROOT/script/assembly-completion-20261107-v6"
export PYTHON_BIN=/opt/conda/bin/python3
cd "$ROOT"
sha256sum -c svlink-assembly-completion-20261107-v6.tar.gz.sha256
mkdir -p "$RM"
tar -xzf svlink-assembly-completion-20261107-v6.tar.gz -C "$RM"
source "$RM/assembly_completion.env"
export RECOVERY_LOG="$ROOT/management/gnomad-grch37-recovery-$(date +%Y%m%dT%H%M%S).log"
nohup "$PYTHON_BIN" "$RM/recover_gnomad_grch37.py" --root "$ROOT" --plan "$ROOT/management/assembly-completion-20261105-plan" --run > "$RECOVERY_LOG" 2>&1 < /dev/null &
echo "PID: $!"
tail -f "$RECOVERY_LOG"
```

注意：顶层批次日志仅在某资源操作退出后更新，内部进度见该 builds/*/operations/*.log。持久化操作标为 RUNNING 不能代替进程存活检查；应在计算节点用 ps 查询实际 PID。
