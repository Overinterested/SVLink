# 使用 Docker 部署完整 SVEvi 本机网站

## SVEvi 1.0.4 本地部署

整站安装需要同时运行前端和后端镜像。源码包和镜像的获取方式见第 1 节。

> 请使用同一版本的 1.0.4 文件。Windows 用户使用 Docker Desktop、WSL2 和 Linux 容器。

完整网站使用 `wenjiepeng/svevi-local-backend:1.0.4` 和
`wenjiepeng/svevi-local-frontend:1.0.4` 两个镜像。
CLI 和资源管理器使用单独的 Dockerfile。
使用配套的 `svevi-local-site-1.0.4.tar.gz`，先检查压缩包摘要，再解压并
从根目录检查 `manifest.sha256`。包内包含 JAR、Compose 与私有资源工具，
不包含数据库或私有研究数据。

仅在对应镜像已经公开发布时执行下文同时使用**两个 Compose 文件**的拉取步骤。初始化、demo、启动、
停止和 exec 均保留两个文件，`up --no-build` 防止意外本地构建。
有意从源码开发时，另选唯一的本地镜像 tag，仅使用 `compose.local.yml`
并执行 build，不混用发布镜像覆盖文件。

两个架构都是 Linux：Intel/AMD 电脑使用 `linux/amd64`，Apple Silicon
使用 `linux/arm64`；发布标签包含两个架构时，Docker 会自动选择。Windows 安装 Docker Desktop，选择
Linux 容器模式并开启所用 Linux 发行版的 WSL2 集成，在 WSL Linux 的非
root 用户 Bash 中执行全部命令。源码和数据放在 WSL 的 Linux `$HOME`。
在 WSL 数据目录执行 `explorer.exe .`，便可在 Windows 浏览器上传时找到
`private-demo/sources/input.vcf`。`/data/...` 是容器路径，不能直接填写到
Windows 文件选择器。尚未在真实 Windows 上完成实测，也不支持照搬为
原生 Windows 容器或 PowerShell 命令。

下文 R1-R4 是历史排错说明，不代表 1.0.4 验收。发行报告会区分镜像包含
哪些架构，以及实际在哪个平台运行过注释、详情和导出测试。

本教程运行 React 前端及 Spring/Java/Python 后端，在后端镜像中生成七类合成参考资源，并验收任务、详情、导出及资源更新。使用 env/docker/web.Dockerfile 的 backend/frontend target、env/docker/compose.local.yml 和 env/local_docker.py。本地路线使用持久化 H2，不使用根目录生产 PostgreSQL Compose。旧 env/docker/Dockerfile 是 CLI 镜像，不是完整网站。

宿主仅需可用 Docker 引擎及 Compose v2、Bash、浏览器，不需要 Conda/Python/Java/Maven/Node。首次镜像构建需要网络和磁盘，可能复用缓存。只能对实际测试的平台给出支持结论；Docker Desktop 虚拟机内存/磁盘不同于宿主物理容量。

单独下载的 Markdown 不是源码/JAR 安装包。相对引用需要匹配的解压源码树；从源码根目录可打开 env/local_site.zh-CN.md（Conda 网站）、env/README.zh-CN.md（CLI）、env/annotation_resources_manage/README.md（管理器）、docs/dbnsfp-ecc-server-guide.md（专门转换）。离线打包须保留这些文件，发布镜像名称见上文，请同时获取配套源码安装包。

## 1. 获取源码、JAR 和 Docker

1.0.4 发布后，可下载匹配的源码/JAR 包与摘要。发布前请使用维护者提供的候选包，远程地址可能尚不可用。三个 JAR 均必需；基础格式库与 web 依赖库不同，不可改名或跨版本混用。可选 registry 路线还需单独的固定解析器，不属于基本安装。

```bash
set -euo pipefail
export SVEVI_ARCHIVE=svevi-local-site-1.0.4.tar.gz
export SVEVI_RELEASE_URL=https://anaconda.org/wenjiepeng/svevi-local-site/1.0.4/download
curl --fail --location --retry 3 --output "$SVEVI_ARCHIVE" "$SVEVI_RELEASE_URL/$SVEVI_ARCHIVE"
curl --fail --location --retry 3 --output "$SVEVI_ARCHIVE.sha256" "$SVEVI_RELEASE_URL/$SVEVI_ARCHIVE.sha256"
```

候选测试请从维护者处取得配套压缩包及外部 SHA-256 文件，放入同一目录，跳过上述两条下载命令。公开发布并确认两个文件均可下载后，才使用上述下载命令。进入包含两个文件的目录执行：

```bash
set -euo pipefail
export SVEVI_ARCHIVE=svevi-local-site-1.0.4.tar.gz
if command -v shasum >/dev/null; then shasum -a 256 -c "$SVEVI_ARCHIVE.sha256"; else sha256sum -c "$SVEVI_ARCHIVE.sha256"; fi
tar -xzf "$SVEVI_ARCHIVE"
cd svevi-local-site-1.0.4
if command -v shasum >/dev/null; then shasum -a 256 -c manifest.sha256; else sha256sum -c manifest.sha256; fi
```

将源码解压到自己控制的目录。终端输入 `cd `，拖入该目录并回车，再运行 `bash`。下文均从源码根目录执行。确认文件存在：

```bash
pwd
test -f backend/libs/SDFA5.0.jar || exit 1
test -f backend/libs/ecc-alpha-5.1.jar || exit 1
test -f backend/libs/ecc-alpha-5.1-web.jar || exit 1
test -f env/docker/compose.local.yml || exit 1
test -f env/docker/compose.release.yml || exit 1
```

先安装/启动本单位支持的 Docker 运行时。macOS 打开 Docker Desktop 等待引擎就绪；Linux 由管理员准备 daemon 和非 root 用户的 Docker 访问；Windows 须有可用 Docker Desktop/WSL2 Linux Bash。这属于平台前提，不由本配方安装。docker version 不能同时显示客户端和服务端时停止。保留 TLS/网络错误，使用认可的代理/CA，不禁用校验，不删除无关镜像/容器。

## 2. 选择新数据目录、项目与端口

本教程设置 SVEVI_PROJECT=svevi-local，所有 Compose 命令均引用该变量。继续前检查 docker compose ls 和 docker image ls。并行使用发布镜像的部署共享固定的 1.0.4 镜像，须采用新项目名、新数据 home 和空闲 loopback 端口。SVEVI_WEB_TAG 仅用于单独使用 compose.local.yml 的源码构建，此时须使用独立 tag。重启时复用同一项目名、home 和端口。Docker 与 Conda home 分开。

默认 home 会展开为源码之外的绝对路径，需要其他磁盘时现在修改。包括 macOS 在内，所有平台均使用当前非 root 用户真实 UID 和真实 GID。通过容器写入检查证明 bind 可用，没有实测共享问题就不强制特殊组。不以 root 运行后端，不 chmod 777，不 chown 无关数据。镜像内 /data 的所有权无法修复覆盖其上的宿主 bind 目录权限。

```bash
# Run in Bash from the extracted source root.
set -euo pipefail
export SVEVI_SOURCE="$PWD"
export SVEVI_HOME="$HOME/SVEvi-Docker-data-1.0.4"
export SVEVI_UID="$(id -u)"
export SVEVI_GID="$(id -g)"
export SVEVI_PROJECT=svevi-local
export SVEVI_WEB_PORT=8084
export SVEVI_WEB_TAG=1.0.4
test "$SVEVI_UID" -ne 0 || { printf 'Use a non-root login.\n'; exit 1; }
case "$SVEVI_HOME" in /*) ;; *) printf 'SVEVI_HOME must be absolute.\n'; exit 1 ;; esac
case "$SVEVI_HOME/" in "$SVEVI_SOURCE/"*) printf 'Choose a home outside the source tree.\n'; exit 1 ;; esac
test ! -e "$SVEVI_HOME" || { printf 'Choose a fresh data home for first installation.\n'; exit 1; }
umask 077
mkdir -p "$SVEVI_HOME/logs"
docker version || exit 1
docker compose version || exit 1
docker info --format 'server={{.ServerVersion}} os={{.OSType}} arch={{.Architecture}} cpus={{.NCPU}} memoryBytes={{.MemTotal}}' \
  > "$SVEVI_HOME/logs/docker-server.txt" || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml config --quiet || exit 1
test -z "$(docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml ps -aq)" || {
  printf 'Project already owns containers: choose a new SVEVI_PROJECT.\n'; exit 1;
}
for service in backend frontend; do
  if docker image inspect "wenjiepeng/svevi-local-$service:1.0.4" > /dev/null 2>&1; then
    printf 'Release image already present; it will be reused.\n'
  fi
done
```

查看 `"$SVEVI_HOME/logs/docker-server.txt"`，要求真实服务端版本、Linux OS、架构、非零 CPU/内存。格式化 docker info 有时退出 0 仍输出错误/空字段，不能算有效身份或容量。daemon 不可用就停止。记录 Docker/Compose 版本、架构及虚拟机分配资源。后端限制 4 GiB/2 CPU，前端 256 MiB，虚拟机还需为引擎、构建和其他工作留空间。先用微型数据，不承诺全数据库容量，同时检查 Docker 自身磁盘与宿主 bind 所在卷。

每次新开 shell 恢复相同变量，并 `cd "$SVEVI_SOURCE"`。首次目录不存在检查仅用于新安装，重启不再执行。显式 -f 避免混入无关的生产 Compose、密码和数据库初始化设置。

Bash 失败设置会在命令失败时结束当前会话。修正重试前重新打开 Bash 并恢复变量，经过一段时间不代表失败命令自行恢复。

非 heredoc 的 Compose run 命令必须保留 -T --interactive=false。Compose 默认连接 stdin，整块粘贴或通过 Bash 标准输入运行时，可能吞掉后续命令；仅 -T 只关闭终端，不关闭输入。Python/jshell heredoc 刻意通过 stdin 提供程序文本，因此这些命令不要加 --interactive=false。

## 3. 拉取镜像并初始化持久化数据

拉取镜像若在 registry metadata/token 下载时失败，保留日志并参阅第 9 节[网络恢复](#网络恢复)。修复获准的代理或 CA 配置后重试 pull，保持 TLS 验证开启。

```bash
if docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml pull \
  > "$SVEVI_HOME/logs/docker-build.log" 2>&1; then
  printf 'Release images pulled; retain docker-build.log.\n'
else
  printf 'Pull failed; preserve docker-build.log, read section 9 Network Recovery, and stop here.\n'
  exit 1
fi
docker image inspect "wenjiepeng/svevi-local-backend:1.0.4" "wenjiepeng/svevi-local-frontend:1.0.4" \
  --format '{{.RepoTags}} id={{.Id}} os={{.Os}} arch={{.Architecture}}' \
  > "$SVEVI_HOME/logs/docker-images.txt" || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --interactive=false --rm --no-deps backend \
  python /app/env/local_docker.py init || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --interactive=false --rm --no-deps backend \
  python /app/env/local_docker.py doctor || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps backend python - <<'PY'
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
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps backend jshell -J-Duser.home=/data <<'JAVA'
import java.nio.file.*;
for (String name : new String[]{"uploads", "results"}) {
    var store = Files.getFileStore(Path.of("/data", name));
    long total = store.getTotalSpace(), usable = store.getUsableSpace();
    System.out.println(name + " totalBytes=" + total + " usableBytes=" + usable + " usedFraction=" + (1.0 - (double) usable / total));
}
/exit
JAVA
```

使用镜像内打印的 JAR 摘要对照维护者清单；仅自行计算摘要不能认证来源。查看 Java FileStore 输出，uploads/results 都须显示真实 total/usable 字节与 usedFraction，且没有 REPL 错误，不能仅看 jshell 退出。构建失败必须停止，查看私有日志，修正后重试，不静默替换发行/JAR。默认路线使用匹配的 1.0.4 镜像；源码开发路线使用独立本地 tag。保存镜像 ID、架构、基础镜像/构建输出、包来源及源码修订；可变基础 tag 和在线解析不是精确依赖锁。

init 创建扩展名为 .yml 的 JSON 文档（有效 YAML），已有 local.yml/resources.yml/catalog 保留，不重置设置；创建持久化 H2 路径及可写目录。doctor 检查镜像 Python/JDK/SQLite RTree，不检查网站任务。最终镜像保留完整 JDK17，所以资源构建使用容器 javac；Maven3.9 仅在构建阶段，前端 Node22/npm 在自己的阶段运行。Maven 打包跳过测试。web 堆 1 GiB、注释堆 512 MiB、一个活跃任务/资源线程、两个 parallel slots，堆之外还有原生/Python 内存。slot 预算须容纳任务实际权重，不要恢复旧的一 slot 配置。

| 宿主 SVEVI_HOME 内 | 容器路径与用途 |
| --- | --- |
| local.yml、resources.yml | /data/local.yml、/data/resources.yml；服务/资源配置 |
| state | /data/state；持久化 H2 任务元数据 |
| uploads、results | /data/uploads、/data/results；输入、任务、报告 |
| private-demo、my-sources、enhancers-v1、genes-v1、catalogs | /data/...；源/schema、资源代及 catalog |
| gene-locus-store | /data/gene-locus-store；固定共享 source/index 摘要模型 |
| logs、tmp、cache | /data/...；日志、临时文件、可写缓存 |
| downloads（浏览器/文件管理器创建） | /data/downloads；可选浏览器下载共享目录 |

程序/JAR 在 /app，注释 runtime 在 /app/runtime/annotation。配置/catalog/locus 内必须使用 /data，不能填写宿主 /Users/... 或 /home/...，不把数据挂载到 /app，也不复用 Conda 绝对路径配置。bind 必须允许选定 UID/GID 写入；检查失败先修复这个新目录的共享/所有权。

默认磁盘 high/critical 水位为 0.80/0.90。提交前核查实际 /data 上传/结果卷容量；接近满盘优先释放空间或换卷。只有明确授权的隔离微型 QA 才可使用记录在案的非默认水位，须保留原因/容量，修改已有 svevi.limits 键，重启并实际验证准入。不能将 Conda QA 覆盖静默当作 Docker 默认值。

### 核验维护者权威 JAR 清单

demo/使用资源前必须执行此比较，输入维护者实际提供的文件。验证器接受标准 SHA-256 格式（64 位十六进制、一个空格、文本空格或二进制星号标记、路径），路径以源码根目录为基准：backend/libs/SDFA5.0.jar、backend/libs/ecc-alpha-5.1.jar、backend/libs/ecc-alpha-5.1-web.jar。它将三个必需条目与选定构建镜像中的字节比较，示例不核验清单其他文件。向维护者确认所供文件的格式/基准目录；若不同，先取得兼容的权威 JAR 清单或对应官方验证器。不能编造预期摘要，不能从待检文件自行生成清单，也不能把前面打印的本地摘要当认证。

将占位符换成真实绝对文件名，成功输出存入私有安装记录。缺条目、不匹配、无法访问或格式错误均停止流程，仅构建镜像不算通过此检查。

```bash
# Replace this placeholder with the real supplied absolute manifest filename.
export SVEVI_RELEASE_MANIFEST="$SVEVI_SOURCE/manifest.sha256"
test -f "$SVEVI_RELEASE_MANIFEST" || { printf 'Obtain the real maintainer manifest before demo.\n'; exit 1; }
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps \
  --volume "$SVEVI_RELEASE_MANIFEST:/release.sha256:ro" backend python - <<'PY'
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

初始化完成后，在服务启动前或停止时编辑 `$SVEVI_HOME/local.yml`（容器内 `/data/local.yml`）中的 `svevi.limits`。该文件在 `resources.yml` 后加载。`init` 生成的是 JSON（有效 YAML）；在原有 `svevi` 对象的 `limits` 对象中修改对应数字，保留 JSON 格式及其他键。以下 YAML 仅展示键路径和示例值。

```yaml
svevi:
  limits:
    max-input-records: 100000
    max-sv-length-bp: 3000000000
```

默认上限分别是 50,000 行和 1,000,000 bp。修改或省略一项不影响另一项；省略采用默认值，不会关闭上限。不要用 0 或负数表示无限。下例覆盖 89,520 行的 HG002 测试输入，并把长度上限设为 3 Gb；这两项仍为有限上限。上传先校验完整文件，任务只取前 N 条数据行，依次检查无效坐标和长度；被筛掉的行不从后续补齐。无效坐标筛查没有关闭开关，且不等同于按参考序列校验所有端点。

启动或重启后执行下列命令（如更改过端口，用实际端口），核对 `maxInputRecords` 和 `maxSvLengthBp`。任务完成后，用 Input Summary 或任务目录的 `input-filtering.json` 核对 `consideredRecords`、`skippedByRecordLimit`、`removedByInvalidInterval` 和 `removedByLength`。

```bash
curl -fsS http://127.0.0.1:8084/svevi/api/v1/system/config
```

## 4. 生成演示资源并启动

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --interactive=false --rm --no-deps backend \
  python /app/env/local_docker.py demo \
  > "$SVEVI_HOME/logs/docker-demo.log" 2>&1 || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps backend python - <<'PY'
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
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml up -d --no-build || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml ps
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml logs --tail=80 backend frontend
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml exec -T backend \
  python /app/env/local_docker.py check || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml exec -T backend python - <<'PY'
import json, urllib.request
for path in ("/svevi/", "/svevi/api/v1/system/config"):
    with urllib.request.urlopen("http://frontend" + path, timeout=10) as response:
        data = response.read()
        if path.endswith("/config"):
            assert isinstance(json.loads(data), dict), "Expected API JSON"
        else:
            assert b"<html" in data.lower(), "Expected frontend HTML"
    print("Frontend proxy ready:", path)
PY
printf 'Browser URL: http://127.0.0.1:%s/svevi/submit/annotate\n' "$SVEVI_WEB_PORT"
printf 'Host upload file: %s/private-demo/sources/input.vcf\n' "$SVEVI_HOME"
```

紧接启动的检查可能早于容器完全就绪，应等待 healthcheck 后重试并检查日志，不能把临时错误当成功。demo 在 /data 生成来源/schema、SVEvi Format、provenance、审计命令/日志、catalog 和完整基因模型，使用 /app/runtime/annotation 及稳定 /data/gene-locus-store。预期 verification status PASSED；选择七资源前会备份 resources.yml。这证明原生合成/Java 流程，不证明 HTTP、任务或导出验收。

demo 输出拒绝覆盖，包括失败的部分目录；保留日志/输出，诊断后用新 home 或进阶新构建代。init 保留配置，重跑不等于修复/重置。demo 只在服务停止时运行。镜像通过 CMD 默认执行 serve，因此 Compose run 后的显式 python /app/env/local_docker.py ACTION 会替换 serve，不是 ENTRYPOINT 参数。demo 失败后按下方新尝试流程，不删除/改名失败文件来绕过保护。

实际 Docker R3 构建 182 秒，init/doctor 通过，但 demo 因非 root SVEvi Format writer 试图写入 /app/.cache 失败，并非七资源或网站验收通过。修正构建器已将 Java 工作目录设为新资源代的可写 output；该修复首次加入历史版本 1.0.1，并保留在1.0.4 中，无须为此重建；重新拉取发布镜像并使用新的数据目录运行 init/demo，不能改 root 或让 /app 全员可写。jshell 诊断使用 -J-Duser.home=/data，将偏好设置写入可写 bind。

### demo 失败后的新尝试

失败 home 保持原样，含 private-demo/commands.json 和日志。helper 的 demo 相对 home 使用固定输出，因此新完整尝试采用新 home。下例同时选新项目/tag/端口，如已占用须替换。假设失败尝试尚无需停止的服务；若已有服务，先等任务/导出结束并停止旧项目，再改变变量。

```bash
export SVEVI_FAILED_HOME="$SVEVI_HOME"
export SVEVI_HOME="$HOME/SVEvi-Docker-data-1.0.4-r4"
export SVEVI_PROJECT=svevi-local-r4
export SVEVI_WEB_TAG=1.0.4
export SVEVI_WEB_PORT=8086
test ! -e "$SVEVI_HOME" || { printf 'Choose another unused retry home.\n'; exit 1; }
umask 077
mkdir -p "$SVEVI_HOME/logs"
printf 'Failed evidence retained: %s\nNew home: %s\n' "$SVEVI_FAILED_HOME" "$SVEVI_HOME"
```

在配套源码根目录，用新变量重做第 3 节拉取/镜像身份/init/doctor/清单校验，再做第 4 节 demo/up/check。不要复制旧 local.yml/resources.yml 到新 home，它们包含旧尝试路径/设置。保留两次尝试的日志，镜像拉取成功仍不代表 demo/浏览器通过。

打开打印的宿主 URL。Nginx 只发布 127.0.0.1，后端 8080 仅在 Compose 网络内部可用。后端 JSON 及前端/代理检查只说明就绪；浏览器还须确认七个可用资源。报错查看日志；H2 无须 PostgreSQL/Redis/密码初始化。文件选择器使用打印的宿主路径，不能用 /data 或直接输入 shell 变量。

## 5. 验收任务、详情与导出

使用打印的真实宿主绝对路径上传 `"$SVEVI_HOME/private-demo/sources/input.vcf"`。选 GRCh38 和全部七资源，首次不启用额外阈值。保留为任务 A，Task ID 不公开。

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

无须宿主 Python：用浏览器/文件管理器创建 `"$SVEVI_HOME/downloads"`，将真实下载文件保存为其中 your-table.tsv.gz、your-report.zip，再执行：

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml exec -T backend python - <<'PY'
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
| 既有 SVEvi Format | 仅匹配发行/schema 的验证包，不是任意文件改名 |
| BigWig 保守性、无坐标 lookup、dbNSFP | 专门独立流程，不属于本网站练习通过范围 |

原生 fields 类型为 string/integer/decimal/boolean。精确科学值/ID 应声明 string，例如 `"fields":{"pValue":"string"}`。原生私有 TSV decimal 只接受有限且通过 Decimal(str(float(value))) == Decimal(value) 的值：0.2 可接受，decimal 1E-400 拒绝，string 1E-400 保留；不保证精确二进制表示或原格式。缺失属性写为点，原 token 保留在源/原记录中，与零区分。重建镜像不修复旧受影响 SVEvi Format，须从来源/schema 以新 coordinate/output/catalog 重建、核对详情/导出并保留历史依赖；独立 registry 转换器不属于该修正。

可选管理器标准 TSV 另用 contig/startPos/endPosition/ID 及 fieldTypes string/int32/int64/float64，不能把 BED/VCF/GTF 当该 TSV。GFF 须另有验证的归一化；未知 contig 和实际许可须显式处理，标签不会安装算法。

## 7. 构建并安装两个自定义资源

先完成任务 A 的基因/详情/导出。等待任务/导出结束，再停止项目：

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml stop
```

下例复制合成调控及完整基因来源/schema 并改 ID。真实来源应在复制后、构建前，用编辑器修改宿主 `"$SVEVI_HOME/my-sources"` 文件：实际组装/字典/别名、列映射、标签、新 coordinate、许可。下列完整练习有意保留合成 chr1 数据与许可。

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps backend python - <<'PY'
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
print("Copied sources/schema under host SVEVI_HOME/my-sources")
PY
```

在此暂停。合成练习不改文件可直接运行下一块。使用真实来源时，现在用编辑器打开打印的宿主 my-sources 目录，先替换两份来源及 schema。核实真实组装/完整参考字典/别名、源映射和字段、许可、资源 ID 与新版本 coordinate，另行保留原始来源。替换后须重新计算阳性/阴性预期，后文合成计数不再适用。保存编辑结果后再执行：

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --interactive=false --rm --no-deps backend \
  python /app/env/local_site_private_resources.py build \
  --source /data/my-sources/enhancers.tsv --schema /data/my-sources/enhancers.schema.json \
  --category regulatory --output /data/enhancers-v1 \
  --runtime /app/runtime/annotation --locus-store /data/gene-locus-store || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --interactive=false --rm --no-deps backend \
  python /app/env/local_site_private_resources.py build \
  --source /data/my-sources/genes.gtf --schema /data/my-sources/genes.schema.json \
  --category gene --output /data/genes-v1 \
  --runtime /app/runtime/annotation --locus-store /data/gene-locus-store || exit 1
```

其他五例位于 /data/private-demo/sources：interval.bed 配 interval.schema.json（category interval）、known_sv.vcf/schema（known_sv）、clinical.vcf/schema（clinical）、point.tsv/schema（point）、conservation.tsv/schema（conservation）。后四个完整 schema 名为 known_sv.schema.json、clinical.schema.json、point.schema.json、conservation.schema.json。known_sv 必须是 sv_event；临床事件存为 known_sv 以支持类型筛选；位点/评分显示 Other，evidenceFamily 保留含义。

每次构建只生成一个 catalog。以下进阶完整组合安装恰好两个选项，替换 demo 七项，不删除历史代；核对 ID、组装/字典/别名、SVEvi Format 摘要、根目录包含关系及历史/新基因 reference。所有 locus 代保持在 /data/gene-locus-store；切换全局 root 即使保留旧目录也会破坏历史模型可达性。

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps backend python - <<'PY'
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
        assert digest.hexdigest() == provenance["eccSha256"]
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
value = {"svevi": {"gene-locus-root": str(store)},
         "sdfa": {"annotation-resource-root": str(home), "annotation-catalog": str(target),
                  "local-repository": "", "public-resource-packages": "", "dbnsfp-context-ecc": "", "dbnsfp-context-ecc-grch37": ""}}
config.write_text(json.dumps(value, indent=2) + "\n")
print("Installed catalog:", target, "stable locus root:", store)
PY
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml up -d --no-build || exit 1
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml exec -T backend \
  python /app/env/local_docker.py check || exit 1
```

确认可选 my-enhancers、my-genes。上传原宿主 input.vcf，选这两项，不加阈值，保存任务 B。每条阳性预期一条 enhancer（61 bp，synthetic_tissue/PRIVATE_G1）、四条 gene，阴性两者均为零。检查 PRIVATE_G1/PRIVATE_T1、第二外显子 250-300、原属性及新 TSV/HTML；替换真实来源后须独立计算预期。

custom 配置下重新打开 A 的基因模型，并现在重新生成 A 的 HTML；切换前已准备的 ZIP 不能验证当前可达性。B 也要检查。空闲 stop/up 后再次重复 A/B 详情与新 HTML。以下恢复 demo 选择：

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml stop
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml run -T --rm --no-deps backend python - <<'PY'
from pathlib import Path
home = Path("/data")
(home / "resources.yml").write_text((home / "resources.before-custom-v1.yml").read_text())
PY
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml up -d --no-build
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml exec -T backend \
  python /app/env/local_docker.py check
```

确认七个 demo 选择，继续在该配置下复验 A/B 历史详情及新生成 HTML。此为切换选择后的持久化验收，两者均可读/可导出前不能认定通过。

更新使用新 coordinate（如 local:my-enhancers:v2）、新 output/catalog，修改示例路径。输出拒绝覆盖，但普通 SVEvi Format 不跨目录强制 coordinate 唯一。保留所有引用的 SVEvi Format/schema/provenance/runtime 和稳定 source/index 模型代。registry 的摘要保护是另一契约，不能仅因未选中就删除模型。

如果旧粘贴块已成功生成 enhancers-v1，而 genes-v1 命令根本未运行，保留成功 enhancer 代及审计日志，只用修正后的非交互命令执行缺失的 gene 构建，再继续组合 catalog 验证。重跑整个块会正确拒绝已有 enhancer 输出。切换前核对两次构建退出状态和两份 deployment.json。此 stdin 实际故障不同于 SVEvi Format/schema 失败，无须修改后端产品。

## 8. 重启、备份与排错

每次 shell 恢复相同 source/home/UID/GID/port/tag，使用同一项目名。日常空闲关闭用 stop；启动用 up -d --no-build，再 ps/logs/check。关闭浏览器不会停止任务；重要任务/导出结束后再停止，空闲重启不能证明执行中断恢复。

普通 down 删除项目容器/网络但保留宿主 bind；日常 stop 即可。不删除数据 home，不将 down -v 当清理，不 prune 无关 Docker 文件，也不以空目录替换 home。停止时备份完整 bind：H2、任务、原来源/schema、catalog、共享 locus 和资源代，并保存源码修订、镜像 ID/tag、JAR 清单、构建/依赖证据。单独任务目录不含共享详情。新任务默认保留 15 天，异步生成的导出默认保留 2 小时，重要导出请在到期前保存。

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml ps
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml logs --tail=100 backend frontend
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml exec -T backend \
  python /app/env/local_docker.py doctor
```

| 现象 | 下一步 |
| --- | --- |
| daemon 不可用/服务端空字段 | 修复启动运行时后重查，客户端存在不足够 |
| 要求 SDFA_DB_PASSWORD | 选到了生产 Compose，使用显式本地 -f |
| 构建/TLS/下载失败 | 保留日志，核实源/JAR/网络/认可 CA，不关闭 TLS |
| bind 权限错误 | 核实新 home 所有权/共享及 UID/GID，镜像 chown 无法修复宿主 bind |
| 端口占用 | up 前更改空闲 SVEVI_WEB_PORT，以匹配 origin 重启 |
| 页面健康但任务失败 | 检查资源日志、磁盘/队列/准入和实际任务 |
| catalog 缺失 | 使用容器 /data 路径、稳定 store、available 项及无冲突 local.yml |
| 历史基因缺失 | 核实全部引用的 source/index 代在 /data/gene-locus-store |
| 内存/OOM | 查看容器状态/日志，减少输入/并发，为虚拟机/原生/Python 留空间 |
| 磁盘水位拒绝 | 检查 /data 卷及已有 svevi.limits 键，默认仍 0.80/0.90 |
| 导出缺失/拒绝 | 检查真实许可/预算、新生成、gzip/ZIP 内容及浏览器下载 |

local.yml 在 resources.yml 后加载，可覆盖其路径。停止时修改已有键，重启后端；追加重复 YAML 节不安全。仅换镜像不会重写保留配置。日志/Task ID 保持私有。

## 9. 进阶边界与证据

可选 registry 导入需单独 CLI/管理器流程、verify/activate/linkage、精确摘要 allowlist 和固定解析器；启用包模式替换普通 SVEvi Format 选择，不由本例两资源 SVEvi Format 构建证明。dbNSFP 需有许可的 GRCh38 来源、分组 SVEvi Format/索引/context manifest、专门 runtime 及额外 bgzip/tabix/排序空间，本基本镜像不代表该路线通过。参阅源码根目录 env/README.zh-CN.md、env/annotation_resources_manage/README.md、docs/dbnsfp-ecc-server-guide.md；扩展必须使用另行验证的镜像工具，不借宿主 Conda。普通重叠不执行 GWAS、致病性评分、BigWig 加权保守性、key-join 或 liftover。

历史 Docker R1 停于 daemon 不可用及生产 Compose 配置；R2 在编译前因 Docker Hub token 网络超时失败，两者均不是网站验收。后续基础镜像拉取和构建器探针也不能作为应用验收。每次发布须记录实际平台/镜像、资源准备日志、七资源任务、筛选、详情、下载、custom A/B 历史、空闲重启和恢复；Conda 通过不能外推 Docker。保留失败/跳过阶段。AI 角色评审不是真人可用性研究或认证，只有完成的真实执行证据支持通过结论，不暗示全数据库、dbNSFP、空缓存或未测平台成功。

### 网络恢复

registry/token 请求失败时，保留错误并检查 Docker 的受信任代理和 CA 设置，保持 TLS 校验。重试拉取发布镜像，成功后回到第 3 节身份/init/doctor 与清单核验。源码构建是另一条开发路线，仅使用 compose.local.yml 和独立本地 tag，不可用来替代发布镜像验收。

```bash
docker compose -p "$SVEVI_PROJECT" -f env/docker/compose.local.yml -f env/docker/compose.release.yml pull \
  > "$SVEVI_HOME/logs/docker-pull-retry.log" 2>&1 || exit 1
```

