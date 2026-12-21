# 使用 Docker 在本机部署完整 SVLink 1.0.4 网站

本教程从含三个 JAR 的源码包在本机构建 React 前端和 Spring/Java/Python 后端。所有步骤只使用 `env/docker/compose.local.yml`，它通过 `env/docker/web.Dockerfile` 构建两个镜像。后端使用持久化 H2，`env/local_docker.py` 负责初始化、生成七类合成资源和检查服务。独立的 [CLI 和资源管理器](README.zh-CN.md) 使用 `env/docker/Dockerfile`。

准备 Docker 引擎、Compose v2、Bash 和浏览器。首次构建需要网络下载基础镜像和 Maven、pip、npm 依赖，还需为构建缓存预留磁盘空间。宿主机无须安装 Conda、Java、Python 或 Node.js。使用 Linux 容器，按构建机器的架构构建并在第 3 节核对镜像架构。

Windows 用户请在 Docker Desktop 中启用 WSL2 集成，使用 Linux 容器和 WSL2 的非 root 用户 Bash。把源码和数据放在 Linux 的 `$HOME` 下。在数据目录执行 `explorer.exe .` 后，可用 Windows 浏览器选取 `private-demo/sources/input.vcf`。`/data` 是容器内路径。原生 Windows 容器和 PowerShell 不适用。

从 Help 单独下载的 Markdown 中，相对链接指向解压后的源码。可在源码目录中打开 `env/local_site.docker.zh-CN.md` 阅读。历史排错记录不能代替本次安装的任务、详情和导出验证。

## 1. 下载并校验源码包，准备 Docker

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

解压时临时使用 `umask 022`，使镜像中的非 root 用户可以读取复制进去的程序和 JAR。宿主机的数据目录仍使用 `umask 077`。

```bash
test -f env/docker/compose.local.yml
test -f env/docker/web.Dockerfile
test -f env/local_docker.py
```

先安装/启动本单位支持的 Docker 运行时。macOS 打开 Docker Desktop 等待引擎就绪；Linux 由管理员准备 daemon 和非 root 用户的 Docker 访问；Windows 须有可用 Docker Desktop/WSL2 Linux Bash。这属于平台前提，不由本配方安装。docker version 不能同时显示客户端和服务端时停止。保留 TLS/网络错误，使用认可的代理/CA，不禁用校验，不删除无关镜像/容器。

## 2. 选择新数据目录、项目与端口

先用 `docker compose ls` 和 `docker image ls` 检查已有项目与镜像。示例使用项目名 `svlink-local` 和本地标签 `1.0.4`。并行安装请另选 `SVLINK_PROJECT`、`SVLINK_WEB_TAG`、空闲端口和数据目录，避免覆盖其他构建。重启沿用同一组变量。Docker 与 Conda 的数据目录应分开。

默认 home 会展开为源码之外的绝对路径，需要其他磁盘时现在修改。包括 macOS 在内，所有平台均使用当前非 root 用户真实 UID 和真实 GID。通过容器写入检查证明 bind 可用，没有实测共享问题就不强制特殊组。不以 root 运行后端，不 chmod 777，不 chown 无关数据。镜像内 /data 的所有权无法修复覆盖其上的宿主 bind 目录权限。

```bash
# Run in Bash from the extracted source root.
set -euo pipefail
cd "$SVLINK_SOURCE"
export SVLINK_HOME="$HOME/SVLink-Docker-data-1.0.4"
export SVLINK_UID="$(id -u)"
export SVLINK_GID="$(id -g)"
export SVLINK_PROJECT=svlink-local
export SVLINK_WEB_PORT=8084
export SVLINK_WEB_TAG=1.0.4
test "$SVLINK_UID" -ne 0 || { printf 'Use a non-root login.\n'; exit 1; }
case "$SVLINK_HOME" in /*) ;; *) printf 'SVLINK_HOME must be absolute.\n'; exit 1 ;; esac
case "$SVLINK_HOME/" in "$SVLINK_SOURCE/"*) printf 'Choose a home outside the source tree.\n'; exit 1 ;; esac
test ! -e "$SVLINK_HOME" || { printf 'Choose a fresh data home for first installation.\n'; exit 1; }
docker version || exit 1
docker compose version || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml config --quiet || exit 1
test -z "$(docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml ps -aq)" || {
  printf 'Project already owns containers: choose a new SVLINK_PROJECT.\n'; exit 1;
}
for service in backend frontend; do
  if docker image inspect "svlink-local-$service:$SVLINK_WEB_TAG" > /dev/null 2>&1; then
    printf 'Local image tag already exists. Choose a fresh SVLINK_WEB_TAG.\n'
    exit 1
  fi
done
umask 077
mkdir -p "$SVLINK_HOME/logs"
docker info --format 'server={{.ServerVersion}} os={{.OSType}} arch={{.Architecture}} cpus={{.NCPU}} memoryBytes={{.MemTotal}}' \
  > "$SVLINK_HOME/logs/docker-server.txt" || exit 1
```

查看 `"$SVLINK_HOME/logs/docker-server.txt"`，要求真实服务端版本、Linux OS、架构、非零 CPU/内存。格式化 docker info 有时退出 0 仍输出错误/空字段，不能算有效身份或容量。daemon 不可用就停止。记录 Docker/Compose 版本、架构及虚拟机分配资源。后端限制 4 GiB/2 CPU，前端 256 MiB，虚拟机还需为引擎、构建和其他工作留空间。先用微型数据，不承诺全数据库容量，同时检查 Docker 自身磁盘与宿主 bind 所在卷。

每次新开 shell 恢复相同变量，并 `cd "$SVLINK_SOURCE"`。首次目录不存在检查仅用于新安装，重启不再执行。显式 -f 避免混入无关的生产 Compose、密码和数据库初始化设置。

Bash 失败设置会在命令失败时结束当前会话。修正重试前重新打开 Bash 并恢复变量，经过一段时间不代表失败命令自行恢复。

非 heredoc 的 Compose run 命令必须保留 -T --interactive=false。Compose 默认连接 stdin，整块粘贴或通过 Bash 标准输入运行时，可能吞掉后续命令；仅 -T 只关闭终端，不关闭输入。Python/jshell heredoc 刻意通过 stdin 提供程序文本，因此这些命令不要加 --interactive=false。

## 3. 在本机构建镜像并初始化持久化数据

从源码根目录构建 `backend` 和 `frontend`。若基础镜像或依赖下载失败，请保留日志，按第 9 节[网络恢复](#网络恢复)处理。构建成功后，使用同一标签执行 `run` 和 `up`，`--pull never` 要求使用已构建的本地镜像。

```bash
if docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml build backend frontend \
  > "$SVLINK_HOME/logs/docker-build.log" 2>&1; then
  printf 'Built both local images. Keep docker-build.log.\n'
else
  printf 'Local build failed. Check docker-build.log and section 9 before retrying.\n'
  exit 1
fi
docker image inspect "svlink-local-backend:$SVLINK_WEB_TAG" "svlink-local-frontend:$SVLINK_WEB_TAG" \
  --format '{{.RepoTags}} id={{.Id}} os={{.Os}} arch={{.Architecture}}' \
  > "$SVLINK_HOME/logs/docker-images.txt" || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_docker.py init || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_docker.py doctor || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import hashlib, pathlib, shutil
for name in ("SDFA5.0.jar", "ecc-alpha-5.1.jar", "ecc-alpha-5.1-web.jar"):
    path = pathlib.Path("/app/backend/libs") / name
    print(name, hashlib.sha256(path.read_bytes()).hexdigest())
space = shutil.disk_usage("/data")
print("Data total/free bytes:", space.total, space.free, "used fraction:", space.used / space.total)
for name in ("state", "uploads", "results", "logs", "tmp", "gene-locus-store"):
    path = pathlib.Path("/data") / name / ".write-check"
    with path.open("x") as stream:
        stream.write("ok")
    path.unlink()
print("Bind mount writable under selected UID/GID")
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend jshell -J-Duser.home=/data <<'JAVA'
import java.nio.file.*;
for (String name : new String[]{"uploads", "results"}) {
    var store = Files.getFileStore(Path.of("/data", name));
    long total = store.getTotalSpace(), usable = store.getUsableSpace();
    System.out.println(name + " totalBytes=" + total + " usableBytes=" + usable + " usedFraction=" + (1.0 - (double) usable / total));
}
/exit
JAVA
```

核对 `logs/docker-images.txt` 中两个本地镜像的标签、ID 和架构。查看 Java FileStore 输出，确认 uploads 和 results 都有真实的总字节数、可用字节数和使用比例，并且没有 REPL 错误。保留构建日志、基础镜像信息、包来源和源码包摘要。可变的基础镜像标签和在线解析的依赖会影响复现。

init 创建扩展名为 .yml 的 JSON 文档（有效 YAML），已有 local.yml/resources.yml/catalog 保留，不重置设置；创建持久化 H2 路径及可写目录。doctor 检查镜像 Python/JDK/SQLite RTree，不检查网站任务。最终镜像保留完整 JDK17，所以资源构建使用容器 javac；Maven3.9 仅在构建阶段，前端 Node22/npm 在自己的阶段运行。Maven 打包跳过测试。web 堆 1 GiB、注释堆 512 MiB、一个活跃任务/资源线程、两个 parallel slots，堆之外还有原生/Python 内存。slot 预算须容纳任务实际权重，不要恢复旧的一 slot 配置。

| 宿主 SVLINK_HOME 内 | 容器路径与用途 |
| --- | --- |
| local.yml、resources.yml | /data/local.yml、/data/resources.yml；服务/资源配置 |
| state | /data/state；持久化 H2 任务元数据 |
| uploads、results | /data/uploads、/data/results；输入、任务、报告 |
| private-demo、my-sources、enhancers-v1、genes-v1、catalogs | /data/...；源/schema、资源代及 catalog |
| gene-locus-store | /data/gene-locus-store；固定共享 source/index 摘要模型 |
| logs、tmp、cache | /data/...；日志、临时文件、可写缓存 |
| downloads（浏览器/文件管理器创建） | /data/downloads；可选浏览器下载共享目录 |

程序/JAR 在 /app，注释 runtime 在 /app/runtime/annotation。配置/catalog/locus 内必须使用 /data，不能填写宿主 /Users/... 或 /home/...，不把数据挂载到 /app，也不复用 Conda 绝对路径配置。bind 必须允许选定 UID/GID 写入；检查失败先修复这个新目录的共享/所有权。

默认磁盘 high/critical 水位为 0.80/0.90。提交前核查实际 /data 上传/结果卷容量；接近满盘优先释放空间或换卷。只有明确授权的隔离微型 QA 才可使用记录在案的非默认水位，须保留原因/容量，修改已有 svlink.limits 键，重启并实际验证准入。不能将 Conda QA 覆盖静默当作 Docker 默认值。

### 核对后端镜像中的三个 JAR

第 1 节已验证源码根目录下的 `manifest.sha256`。下列命令将同一文件只读挂载到容器内，按 `backend/libs/` 下的相对路径比较镜像内三个 JAR 的 SHA-256。请保存输出。如有缺项、文件不可读或摘要不符，先检查源码目录和本地镜像标签，停止运行 demo。

```bash
export SVLINK_RELEASE_MANIFEST="$SVLINK_SOURCE/manifest.sha256"
test -f "$SVLINK_RELEASE_MANIFEST" || { printf 'Missing manifest.sha256 in the extracted source root.\n'; exit 1; }
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never \
  --volume "$SVLINK_RELEASE_MANIFEST:/release.sha256:ro" backend python - <<'PY'
import hashlib, pathlib, re
expected = {}
for line in pathlib.Path("/release.sha256").read_text().splitlines():
    match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
    if match:
        key = match[2].removeprefix("./")
        assert key not in expected, "Duplicate manifest path"
        expected[key] = match[1].lower()
for name in ("SDFA5.0.jar", "ecc-alpha-5.1.jar", "ecc-alpha-5.1-web.jar"):
    key = "backend/libs/" + name
    assert key in expected, "Missing authoritative manifest entry: " + key
    with (pathlib.Path("/app") / key).open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    assert actual == expected[key], "Release checksum mismatch: " + key
    print("Verified release JAR:", key, actual)
PY
```

### 独立调整本地 Web 的 VCF 行数和长度上限

初始化完成后，在服务启动前或停止时编辑 `$SVLINK_HOME/local.yml`（容器内 `/data/local.yml`）中的 `svlink.limits`。该文件在 `resources.yml` 后加载。`init` 生成的是 JSON（有效 YAML）；在原有 `svlink` 对象的 `limits` 对象中修改对应数字，保留 JSON 格式及其他键。以下 YAML 仅展示键路径和示例值。

```yaml
svlink:
  limits:
    max-input-records: 100000
    max-sv-length-bp: 3000000000
```

默认上限分别是 50,000 行和 1,000,000 bp。修改或省略一项不影响另一项；省略采用默认值，不会关闭上限。不要用 0 或负数表示无限。下例覆盖 89,520 行的 HG002 测试输入，并把长度上限设为 3 Gb；这两项仍为有限上限。上传先校验完整文件，任务只取前 N 条数据行，依次检查无效坐标和长度；被筛掉的行不从后续补齐。无效坐标筛查没有关闭开关，且不等同于按参考序列校验所有端点。

启动或重启后执行下列命令（如更改过端口，用实际端口），核对 `maxInputRecords` 和 `maxSvLengthBp`。任务完成后，用 Input Summary 或任务目录的 `input-filtering.json` 核对 `consideredRecords`、`skippedByRecordLimit`、`removedByInvalidInterval` 和 `removedByLength`。

```bash
curl -fsS http://127.0.0.1:8084/svlink/api/v1/system/config
```

## 4. 生成演示资源并启动

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_docker.py demo \
  > "$SVLINK_HOME/logs/docker-demo.log" 2>&1 || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import json, pathlib
home = pathlib.Path("/data")
verification = json.loads((home / "private-demo/verification.json").read_text())
assert verification["status"] == "PASSED", verification
print(json.dumps(verification, indent=2))
deployment = json.loads((home / "private-demo/deployment.json").read_text())
assert deployment["geneLocusRoot"] == "/data/gene-locus-store"
print((home / "resources.yml").read_text())
print((home / "local.yml").read_text())
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml up -d --no-build --pull never || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml ps
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml logs --tail=80 backend frontend
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py check || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend python - <<'PY'
import json, urllib.request
for path in ("/svlink/", "/svlink/api/v1/system/config"):
    with urllib.request.urlopen("http://frontend" + path, timeout=10) as response:
        data = response.read()
        if path.endswith("/config"):
            assert isinstance(json.loads(data), dict), "Expected API JSON"
        else:
            assert b"<html" in data.lower(), "Expected frontend HTML"
    print("Frontend proxy ready:", path)
PY
printf 'Browser URL: http://127.0.0.1:%s/svlink/submit/annotate\n' "$SVLINK_WEB_PORT"
printf 'Host upload file: %s/private-demo/sources/input.vcf\n' "$SVLINK_HOME"
```

紧接启动的检查可能早于容器完全就绪，应等待 healthcheck 后重试并检查日志，不能把临时错误当成功。demo 在 /data 生成来源/schema、SVLink Format、provenance、审计命令/日志、catalog 和完整基因模型，使用 /app/runtime/annotation 及稳定 /data/gene-locus-store。预期 verification status PASSED；选择七资源前会备份 resources.yml。这证明原生合成/Java 流程，不证明 HTTP、任务或导出验收。

demo 输出拒绝覆盖，包括失败的部分目录；保留日志/输出，诊断后用新 home 或进阶新构建代。init 保留配置，重跑不等于修复/重置。demo 只在服务停止时运行。镜像通过 CMD 默认执行 serve，因此 Compose run 后的显式 python /app/env/local_docker.py ACTION 会替换 serve，不是 ENTRYPOINT 参数。demo 失败后按下方新尝试流程，不删除/改名失败文件来绕过保护。

若非 root 用户遇到 `/app/.cache` 写入失败，先核对本地镜像是否来自本次构建。随包的 Java 构建器在可写的资源输出目录运行。jshell 使用 `-J-Duser.home=/data` 将偏好设置写入挂载目录。无需以 root 身份运行或更改 `/app` 的权限。

### demo 失败后的新尝试

失败 home 保持原样，含 private-demo/commands.json 和日志。helper 的 demo 相对 home 使用固定输出，因此新完整尝试采用新 home。下例同时选新项目/tag/端口，如已占用须替换。假设失败尝试尚无需停止的服务；若已有服务，先等任务/导出结束并停止旧项目，再改变变量。

```bash
export SVLINK_FAILED_HOME="$SVLINK_HOME"
export SVLINK_HOME="$HOME/SVLink-Docker-data-1.0.4-retry"
export SVLINK_PROJECT=svlink-local-retry
export SVLINK_WEB_TAG=1.0.4-retry
export SVLINK_WEB_PORT=8086
test ! -e "$SVLINK_HOME" || { printf 'Choose another unused retry home.\n'; exit 1; }
umask 077
mkdir -p "$SVLINK_HOME/logs"
printf 'Failed evidence retained: %s\nNew home: %s\n' "$SVLINK_FAILED_HOME" "$SVLINK_HOME"
```

从 `$SVLINK_SOURCE` 使用新变量重复第 3 节的本地构建、镜像核对、init、doctor 和清单校验，再执行第 4 节的 demo、up 和 check。保留两次尝试的日志。旧的 local.yml 和 resources.yml 包含之前的路径和设置，请让 init 在新目录中重新生成。

打开打印的宿主 URL。Nginx 只发布 127.0.0.1，后端 8080 仅在 Compose 网络内部可用。后端 JSON 及前端/代理检查只说明就绪；浏览器还须确认七个可用资源。报错查看日志；H2 无须 PostgreSQL/Redis/密码初始化。文件选择器使用打印的宿主路径，不能用 /data 或直接输入 shell 变量。

## 5. 验收任务、详情与导出

使用打印的真实宿主绝对路径上传 `"$SVLINK_HOME/private-demo/sources/input.vcf"`。选 GRCh38 和全部七资源，首次不启用额外阈值。保留为任务 A，Task ID 不公开。

网页接受 `.vcf`、`.vcf.gz`、`.vcf.bgz` 和未压缩的 `.bed`。VCF 中的样本列会被丢弃，不进行基因型分析。可解析的单 ALT BND 会按断点端点拆成多个点位子事件，但仍对应一条输入 SV；这些结果是坐标匹配，不是跨染色体区间重建，也不能证明重排已解析。多 ALT VCF 会被拒绝；特定 caller 的易位编码可能需要选择对应解析配置。

以下为合成数据预期，不代表本 Docker 已通过：三条输入、两条被注释。POSITIVE_DEL、TYPE_MISMATCH_DUP 位于 chr1:120-180，NEGATIVE_DEL 为 chr1:10000-10060，阴性无关联。

| 资源 | 每条阳性输入关联数 | 核对详情 |
| --- | ---: | --- |
| private_interval | 1 | PRIVATE_INTERVAL 100-200，包含端点重叠 61 bp |
| private_known_sv | 2 | 类型筛选前，参考 DEL/DUP 均命中 |
| private_clinical | 1 | 合成 CLNSIG/CLNDN，不是临床结论 |
| private_regulatory | 1 | synthetic_tissue、target PRIVATE_G1 |
| private_point | 1 | 位点 150，1 bp，measurement 1E-400 文本 |
| private_conservation | 2 | 原评分 0.2、0.8，不计算网站加权汇总 |
| private_gene | 4 | PRIVATE_G1/PRIVATE_T1，第二外显子 250-300 |

查看各 Resource execution 状态、Input Summary、参考详情、原始属性及 Genome locus。COMPLETED_WITH_ERRORS 要调查，缺失/失败资源不是有效零命中对照。同一 contig 包含端点的重叠为 max(0, min(end1,end2)-max(start1,start2)+1)，不同 contig 为零。普通区间没有转录本结构图。

同一 VCF 再提交，启用 Require type match，最小 reciprocal overlap 0.5。按输入顺序预期 known-SV 保留 1、1、0，clinical 为 1、0、0，其他资源不变。BED 输入类型 UNKNOWN，类型验收须使用 VCF。

Variant explorer 选择参考属性并下载 TSV.gz。生成 HTML 后下载 ZIP，完整解压再打开 index.html，保留旁边文件。核对表格行/属性/筛选范围及报告基因模型；仅压缩包完整不足够。许可/预算可能独立于注释拒绝导出。

无须宿主 Python：用浏览器/文件管理器创建 `"$SVLINK_HOME/downloads"`，将真实下载文件保存为其中 your-table.tsv.gz、your-report.zip，再执行：

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend python - <<'PY'
import csv, gzip, pathlib, zipfile
with gzip.open("/data/downloads/your-table.tsv.gz", "rt") as stream:
    rows = list(csv.reader(stream, delimiter="\t"))
assert len(rows) > 1
print("Header:", rows[0], "data rows:", len(rows) - 1)
with zipfile.ZipFile("/data/downloads/your-report.zip") as archive:
    assert archive.testzip() is None
    assert any(pathlib.PurePosixPath(name).name == "index.html" for name in archive.namelist())
    print("Archive entries:", len(archive.namelist()))
PY
```

记录真实任务结果、详情和下载文件名。HTTP 健康不能证明任务准入、结果正确或导出完整。

## 6. 准备真实资源

一起选择的资源必须采用实际相同组装和权威 contig 字典，优先使用同一参考 FASTA .fai。demo 仅声明 chr1，不能混入全基因组数据。别名只改命名；选择组装不执行 liftover。使用 UTF-8、真实制表符、明确坐标/缺失约定及真实许可，保留提供者/发行/日期/已有 URL、摘要、原始文件、schema、归一化记录。

下表描述的是用于构建私有参考资源的源文件，不是用户上传注释的查询文件。特别是，`sv_event` 转换器对 BND/TRA 的限制不代表第 5 节中的网页输入处理也不支持 BND。

| 来源 | 路线与科学限制 |
| --- | --- |
| BED | interval，无表头，0-based half-open，起点加一 |
| 调控/剂量 TSV | interval，显式表头/列映射，重叠与属性 |
| 已知/临床 SV VCF | sv_event，八列 sites-only、单 ALT、DEL/DUP/INV/CNV/INS，不支持 BND/TRA/多 ALT |
| 位点/关联 TSV | start=end 映射同一位置，保留重复和文本，不是新 GWAS/等位基因等价匹配 |
| 坐标评分 TSV | 位点/区间属性，不计算加权保守性或致病性 |
| 完整 GTF | gene_feature，gene/transcript/exon/CDS 层级、子 ID、链/包含关系，gene BED 不能生成转录本 |
| 既有 SVLink Format | 仅匹配发行/schema 的验证包，不是任意文件改名 |
| BigWig 保守性、无坐标 lookup、dbNSFP | 专门独立流程，不属于本网站练习通过范围 |

原生 fields 类型为 string/integer/decimal/boolean。精确科学值/ID 应声明 string，例如 `"fields":{"pValue":"string"}`。原生私有 TSV decimal 只接受有限且通过 Decimal(str(float(value))) == Decimal(value) 的值：0.2 可接受，decimal 1E-400 拒绝，string 1E-400 保留；不保证精确二进制表示或原格式。缺失属性写为点，原 token 保留在源/原记录中，与零区分。重建镜像不修复旧受影响 SVLink Format，须从来源/schema 以新 coordinate/output/catalog 重建、核对详情/导出并保留历史依赖；独立 registry 转换器不属于该修正。

可选管理器标准 TSV 另用 contig/startPos/endPosition/ID 及 fieldTypes string/int32/int64/float64，不能把 BED/VCF/GTF 当该 TSV。GFF 须另有验证的归一化；未知 contig 和实际许可须显式处理，标签不会安装算法。

## 7. 构建并安装两个自定义资源

先完成任务 A 的基因/详情/导出。等待任务/导出结束，再停止项目：

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml stop
```

下例复制合成调控及完整基因来源/schema 并改 ID。真实来源应在复制后、构建前，用编辑器修改宿主 `"$SVLINK_HOME/my-sources"` 文件：实际组装/字典/别名、列映射、标签、新 coordinate、许可。下列完整练习有意保留合成 chr1 数据与许可。

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import json, pathlib, shutil
home = pathlib.Path("/data")
sources = home / "my-sources"
sources.mkdir(mode=0o700, exist_ok=False)
for old, new, suffix, resource_id, label in [
    ("regulatory", "enhancers", "tsv", "my-enhancers", "My synthetic enhancers"),
    ("gene", "genes", "gtf", "my-genes", "My synthetic genes")]:
    shutil.copy2(home / "private-demo/sources" / (old + "." + suffix), sources / (new + "." + suffix))
    schema = json.loads((home / "private-demo/sources" / (old + ".schema.json")).read_text())
    schema.update(id=resource_id, coordinate="local:" + resource_id + ":v1", label=label)
    with (sources / (new + ".schema.json")).open("x") as stream:
        json.dump(schema, stream, indent=2)
print("Copied sources/schema under host SVLINK_HOME/my-sources")
PY
```

在此暂停。合成练习不改文件可直接运行下一块。使用真实来源时，现在用编辑器打开打印的宿主 my-sources 目录，先替换两份来源及 schema。核实真实组装/完整参考字典/别名、源映射和字段、许可、资源 ID 与新版本 coordinate，另行保留原始来源。替换后须重新计算阳性/阴性预期，后文合成计数不再适用。保存编辑结果后再执行：

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_site_private_resources.py build \
  --source /data/my-sources/enhancers.tsv --schema /data/my-sources/enhancers.schema.json \
  --category regulatory --output /data/enhancers-v1 \
  --runtime /app/runtime/annotation --locus-store /data/gene-locus-store || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --interactive=false --rm --no-deps --pull never backend \
  python /app/env/local_site_private_resources.py build \
  --source /data/my-sources/genes.gtf --schema /data/my-sources/genes.schema.json \
  --category gene --output /data/genes-v1 \
  --runtime /app/runtime/annotation --locus-store /data/gene-locus-store || exit 1
```

其他五例位于 /data/private-demo/sources：interval.bed 配 interval.schema.json（category interval）、known_sv.vcf/schema（known_sv）、clinical.vcf/schema（clinical）、point.tsv/schema（point）、conservation.tsv/schema（conservation）。后四个完整 schema 名为 known_sv.schema.json、clinical.schema.json、point.schema.json、conservation.schema.json。known_sv 必须是 sv_event；临床事件存为 known_sv 以支持类型筛选；位点/评分显示 Other，evidenceFamily 保留含义。

每次构建只生成一个 catalog。以下进阶完整组合安装恰好两个选项，替换 demo 七项，不删除历史代；核对 ID、组装/字典/别名、SVLink Format 摘要、根目录包含关系及历史/新基因 reference。所有 locus 代保持在 /data/gene-locus-store；切换全局 root 即使保留旧目录也会破坏历史模型可达性。

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
import hashlib, json, pathlib
from tools.result_export.gene_locus_store import LocusReader
home = pathlib.Path("/data")
store = home / "gene-locus-store"
target = home / "catalogs/custom-v1.json"
assert not target.exists(), "Choose a new catalog generation"
combined, ids, identity = [], set(), None
for generation in ("enhancers-v1", "genes-v1"):
    folder = home / generation
    deployment = json.loads((folder / "deployment.json").read_text())
    assert pathlib.Path(deployment["geneLocusRoot"]).resolve() == store
    root = pathlib.Path(deployment["resourceRoot"]).resolve()
    catalog = json.loads(pathlib.Path(deployment["catalog"]).read_text())
    assert len(catalog) == 1
    for row in catalog:
        entry = dict(row)
        assert entry["id"] not in ids
        ids.add(entry["id"])
        ecc = (root / entry["path"]).resolve(strict=True)
        assert ecc.is_relative_to(root) and ecc.is_relative_to(home)
        schema = json.loads((ecc.parent / "schema.json").read_text())
        current = (schema["assembly"], schema["contigs"], schema.get("aliases", {}))
        if identity is None:
            identity = current
        assert identity == current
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
        entry["path"] = str(ecc.relative_to(home))
        combined.append(entry)
assert ids == {"my-enhancers", "my-genes"}
for generation, resource_id in [("private-demo", "private_gene"), ("genes-v1", "my-genes")]:
    reference = json.loads((home / generation / "resources" / resource_id / "locus-reference.json").read_text())
    with LocusReader(store, reference) as reader:
        assert reader.get("PRIVATE_G1", chrom="chr1"), "Historical/custom model missing"
    print("Reachable source/index:", reference["sourceSha256"], reference["indexSha256"])
target.parent.mkdir(exist_ok=True)
with target.open("x") as stream:
    json.dump(combined, stream, indent=2)
config = home / "resources.yml"
with (home / "resources.before-custom-v1.yml").open("x") as stream:
    stream.write(config.read_text())
value = {"svlink": {"gene-locus-root": str(store)},
         "sdfa": {"annotation-resource-root": str(home), "annotation-catalog": str(target),
                  "local-repository": "", "public-resource-packages": "", "dbnsfp-context-ecc": "", "dbnsfp-context-ecc-grch37": ""}}
config.write_text(json.dumps(value, indent=2) + "\n")
print("Installed catalog:", target, "stable locus root:", store)
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml up -d --no-build --pull never || exit 1
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py check || exit 1
```

确认可选 my-enhancers、my-genes。上传原宿主 input.vcf，选这两项，不加阈值，保存任务 B。每条阳性预期一条 enhancer（61 bp，synthetic_tissue/PRIVATE_G1）、四条 gene，阴性两者均为零。检查 PRIVATE_G1/PRIVATE_T1、第二外显子 250-300、原属性及新 TSV/HTML；替换真实来源后须独立计算预期。

custom 配置下重新打开 A 的基因模型，并现在重新生成 A 的 HTML；切换前已准备的 ZIP 不能验证当前可达性。B 也要检查。空闲 stop/up 后再次重复 A/B 详情与新 HTML。以下恢复 demo 选择：

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml stop
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml run -T --rm --no-deps --pull never backend python - <<'PY'
from pathlib import Path
home = Path("/data")
(home / "resources.yml").write_text((home / "resources.before-custom-v1.yml").read_text())
PY
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml up -d --no-build --pull never
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py check
```

确认七个 demo 选择，继续在该配置下复验 A/B 历史详情及新生成 HTML。此为切换选择后的持久化验收，两者均可读/可导出前不能认定通过。

更新使用新 coordinate（如 local:my-enhancers:v2）、新 output/catalog，修改示例路径。输出拒绝覆盖，但普通 SVLink Format 不跨目录强制 coordinate 唯一。保留所有引用的 SVLink Format/schema/provenance/runtime 和稳定 source/index 模型代。registry 的摘要保护是另一契约，不能仅因未选中就删除模型。

如果旧粘贴块已成功生成 enhancers-v1，而 genes-v1 命令根本未运行，保留成功 enhancer 代及审计日志，只用修正后的非交互命令执行缺失的 gene 构建，再继续组合 catalog 验证。重跑整个块会正确拒绝已有 enhancer 输出。切换前核对两次构建退出状态和两份 deployment.json。此 stdin 实际故障不同于 SVLink Format/schema 失败，无须修改后端产品。

## 8. 重启、备份与排错

每次 shell 恢复相同 source/home/UID/GID/port/tag，使用同一项目名。日常空闲关闭用 stop；启动用 up -d --no-build --pull never，再 ps/logs/check。关闭浏览器不会停止任务；重要任务/导出结束后再停止，空闲重启不能证明执行中断恢复。

普通 down 删除项目容器/网络但保留宿主 bind；日常 stop 即可。不删除数据 home，不将 down -v 当清理，不 prune 无关 Docker 文件，也不以空目录替换 home。停止时备份完整 bind：H2、任务、原来源/schema、catalog、共享 locus 和资源代，并保存源码修订、镜像 ID/tag、JAR 清单、构建/依赖证据。单独任务目录不含共享详情。新任务默认保留 15 天，异步生成的导出默认保留 2 小时，重要导出请在到期前保存。

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml ps
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml logs --tail=100 backend frontend
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml exec -T backend \
  python /app/env/local_docker.py doctor
```

| 现象 | 下一步 |
| --- | --- |
| daemon 不可用/服务端空字段 | 修复启动运行时后重查，客户端存在不足够 |
| 要求 SDFA_DB_PASSWORD | 选到了生产 Compose，使用显式本地 -f |
| 构建/TLS/下载失败 | 保留日志，核实源/JAR/网络/认可 CA，不关闭 TLS |
| bind 权限错误 | 核实新 home 所有权/共享及 UID/GID，镜像 chown 无法修复宿主 bind |
| 端口占用 | up 前更改空闲 SVLINK_WEB_PORT，以匹配 origin 重启 |
| 页面健康但任务失败 | 检查资源日志、磁盘/队列/准入和实际任务 |
| catalog 缺失 | 使用容器 /data 路径、稳定 store、available 项及无冲突 local.yml |
| 历史基因缺失 | 核实全部引用的 source/index 代在 /data/gene-locus-store |
| 内存/OOM | 查看容器状态/日志，减少输入/并发，为虚拟机/原生/Python 留空间 |
| 磁盘水位拒绝 | 检查 /data 卷及已有 svlink.limits 键，默认仍 0.80/0.90 |
| 导出缺失/拒绝 | 检查真实许可/预算、新生成、gzip/ZIP 内容及浏览器下载 |

local.yml 在 resources.yml 后加载，可覆盖其路径。停止时修改已有键，重启后端；追加重复 YAML 节不安全。仅换镜像不会重写保留配置。日志/Task ID 保持私有。

## 9. 进阶边界与证据

可选的 registry 网站注释需通过 [CLI](README.zh-CN.md) 和[管理器](annotation_resources_manage/README.md) 完成导入、校验、激活和关联，并配置允许使用的确切摘要。此功能还需要另行提供匹配的 `backend/libs/annotate-ecc.jar`。启用包模式会替换普通 SVLink Format 资源选择。

当前版本拒绝包含 dbNSFP 的新注释任务。请保持该资源禁用、相关路径留空。历史转换工具仅用于维护既有数据，不属于本版本的网站安装步骤。

记录实际平台、镜像 ID、资源准备日志、七资源任务、筛选、详情、下载、历史任务 A/B、空闲重启与恢复结果。单独完成构建或通过 Conda 验证，仍需在本机 Docker 环境中验证任务和导出。

### 网络恢复

若下载基础镜像或依赖失败，保存 `docker-build.log`，检查 Docker 和相关包管理器的代理与 CA 设置，保持 TLS 验证开启。在 `$SVLINK_SOURCE` 复用第 2 节的变量重试本地构建。成功后从第 3 节的 `docker image inspect` 继续，核对镜像、初始化、运行 doctor 并验证 JAR。

```bash
docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml build backend frontend \
  > "$SVLINK_HOME/logs/docker-build-retry.log" 2>&1 || exit 1
```

