# 私人注释资源管理台

已增加与台账联动的 [下载与 ECC 转换操作指南](COLLECTION.md)：包含 GRCh37/GRCh38 清单、两轮链接检查、每资源目录运行记录、重下载/重转换及 PGG.SV 人工导入。

补齐单组装资源使用 [GRCh37/GRCh38 补齐指南](GRCH37-GRCH38.md)：优先官方目标版本，否则严格 LiftOver 候选；明确 ECCSort 后重建双索引。计算节点参数集中于 `assembly_completion.env`，默认 Java 堆上限 80g，资源依次处理。

新增 [ECC 全量流式审计](ECC-AUDIT.md)：使用 ECCReader 逐条验证坐标排序、ECC Options contig ranges、记录数与边界 seek；管理页同时更新逐资源的原因、用途、限制及下一步。dbNSFP 暂时排除，保留历史数据。

元数据与体积更新：页顶独立统计原始/ECC 路径总量，另列归档与中间文件。逐条审计中的表头计数会补入主表；可用 `update_resource_inventory.sh --read-ecc-headers --java java17 --javac javac` 补采旧 ECC 内已有的版本、schema、记录数和日期。header 缓存绑定文件指纹；没有来源证据的官方日期/版本仍显示待核实，修复标签不再充当源版本。`render_resource_snapshot.py INPUT.html --output DIR` 可在本地重新渲染已拉回快照，保留原服务器时间和证据，不冒充新扫描。

接入前候选：`JAVA_BIN=java17 bash prepare_resource_candidates.sh`（部署后在 resources 运行完整脚本路径）读取 header/schema，生成 `management/candidates/candidate-plan.*`。按 study/子集分开选择、优先 managed/repairs/releases、不将 exports 副本当新资源；仅输出候选和待办，不改活动 catalog。lookup、score 和 gene 的专用查询契约单独标记；dbNSFP 排除。

只读采集、静态网页、可追溯操作记录。Python **3.9+**；不需要 Node、pip、数据库或公网端口。页面、样式、Lucide 图标、快照数据全部嵌入一个 HTML，双击即可离线浏览。与公开 SV 注释站独立，不默认修改资源、启动下载、执行转换、删除原文件或启用 dbNSFP/GWAS。

## 1. 信息模型与状态

主表以 `resourceId × assembly` 汇总，详情保留每个路径、版本和多次构建。GRCh38、GRCh37、CHM13 独立；HGNC/GenCC/HPO 等不依赖组装的关系资源只建一项。对尚未确认 GRCh37 原生文件的资源也列待核实目标，不伪造 GRCh37 URL；源支持范围显示研究原文。`NOT_OBSERVED` 是本次扫描没有证据，不等于服务器没有、不支持或不需要该资源。

建议记录以下字段；缺失保持未知：

| 层次 | 字段 |
|---|---|
| 身份 | provider、resource ID、release、release date、assembly accession/patch、native/lifted、源坐标制、类别、计划优先级、用途 |
| 下载 | 主页/文件 URL、文件名、预计/实测 bytes、下载开始/完成、重试/退出码、HTTP Last-Modified/ETag（若另行捕获）、官方 checksum 与取得来源、许可/申请状态 |
| 许可 | 许可文本/链接、确认日期、local use / public display / detail export / full bundle 各自是否允许、限制与归属声明；未知不视为允许 |
| 输入数据 | source records、有效/跳过/缺失/重复记录、contigs、坐标边界、SVTYPE、生物样本/组织、频率分母、压缩与排序状态 |
| 转换 | run ID、输入/输出、脚本/工具/JAR 版本与摘要、Java 版本/堆、线程、sort buffer、主机/OS、耗时、CPU、RSS、退出码与日志 |
| ECC | schema/version、records、groups、schema fields、每条记录最大属性数、类型/缺失编码、精度损失、排序、Options contig ranges、索引、seek/full validation、验证器版本 |
| 存储 | 原始/ECC/索引/明细/日志路径与 bytes、MD5+SHA-256、扫描时间、文件 mtime、压缩率（同一次明确输入输出才计算）、重复副本/历史构建、磁盘剩余 |
| 溯源 | metadata/日志证据路径、每个信息是实测还是历史声明、采集时间、快照 ID、未能读取的目录、个人备注 |

当前自动采集实际存在的文件 stat、可识别 manifest/provenance/source/stats、安装 catalog、build-status/verification 表、常见 checksum 文件及记录器的运行指标；可选 Java header reader 补 ECC records/groups/fields/contig range 数。HTTP 元数据、许可审批、原始属性最大值等**不会由文件名猜测**，须由下载/转换流程写入 manifest 或 `--metrics` 文件。

状态含义：

- 原始文件待验收：文件存在，不表示完整或坐标正确。
- 存在未完成文件：`.part/.partial/.building` 或异常空输入；辅助 unmapped 空文件不算失败。
- ECC 待验收：ECC 存在，但没有相关成功构建证据。
- 已有成功构建记录：对应文件有成功 status 表/操作记录；不代表本次全量重新验证或已获公开发布许可。
- 校验不一致 / ECC 元数据读取失败：显式异常，不能标就绪。
- MD5/SHA-256 实测与源声明、历史审计状态分别保存；本次校验匹配也不证明下载源的真实性或法律授权。

字段总数不等于“每条最多属性数”：例如一个 ECC `attributes` string 可能装了几十个原始属性。header 可以取得 schema fields/groups；最多非空原始属性需转换器流式计数。不能把 6 个 ECC fields 填成“每条最多 6 个注释属性”。

## 2. 打包并传到服务器

本地仓库执行：

```bash
cd /path/to/SVLink
bash tools/resource_manager/package_resource_manager.sh
scp data/resource-management/sdfa-resource-manager.tar.gz user@web01:/srv/svlink/resources/
```

服务器执行：

```bash
cd /srv/svlink/resources
mkdir -p script/resource_manager
tar -xzf sdfa-resource-manager.tar.gz -C script/resource_manager
python3 --version
bash script/resource_manager/update_resource_inventory.sh
```

默认输出：

```text
resources/management/report/index.html        自包含网页，拉回这一个即可
resources/management/report/snapshot.json      可导入的结构化快照
resources/management/report/hash-cache.json    本机 stat 绑定的校验缓存
resources/management/report/history/*.json     最近 30 份状态快照
```

首次默认不读取大文件计算 hash，先快速获得全盘清单。资源很多时 SHA/MD5 会造成长时间磁盘读取，建议与转换任务错峰：

```bash
# 单次计算未缓存或变化文件的 MD5 + SHA-256；一个读循环计算两种摘要。
nohup bash script/resource_manager/update_resource_inventory.sh --hash missing \
  > management-inventory-hash.log 2>&1 &

# 后续每 5 分钟更新 stat 和 metadata，只复用未变化文件的缓存摘要。
nohup bash script/resource_manager/update_resource_inventory.sh --watch 300 \
  > management-inventory-watch.log 2>&1 &
```

两条不要同时启动。先等待 hash 任务完成再启动 watch；也不要并发写同一 report 目录。目录 mtime 不是下载时间；历史文件的下载时间未知，不强行填充。hash 缓存绑定绝对路径、device/inode、size、mtime、ctime，文件变化后不展示旧摘要为有效。`--hash all` 才强制完整重算；整个流程不运行 `gzip -t`。

额外资源根目录可添加 `--root /another/root`。如需避免整个大目录扫描，可以直接运行 Python，重复指定所需 roots；默认不会跟随符号链接。符号链接目标需要单独设为 root。scanner 忽略 runtime/tools/classes/sort-work 等，不打开数据库、不读整行 VCF；无法识别的文件留在文件台账。

## 3. 可选：快速读取 ECC header/schema

```bash
cd /srv/svlink/resources
mkdir -p script/resource_manager/classes
ECC_JAR="$PWD/runtime/ecc-alpha-5.1.jar"
javac -cp "$ECC_JAR" -d script/resource_manager/classes \
  script/resource_manager/InventoryEccInfo.java

bash script/resource_manager/update_resource_inventory.sh \
  --java java17 \
  --ecc-classpath "$PWD/script/resource_manager/classes:$ECC_JAR"
```

`javac` 和 `java17` 需使用兼容 JDK；可以换成绝对路径。此步骤读取 ECC table/schema/options，不扫描几十亿条记录，因此**不是完整排序或 seek 验证**。header 读失败记录为异常，保留日志，不能直接认定源数据损坏（也可能 JAR 不匹配）。旧 ECC 没有 range Options 时显示未知，不虚构 contig 数。

## 4. 新下载/转换的详细运行记录

用包装器执行您原有的脚本即可，不改脚本的内部流程。记录器会执行命令，因此仅在确实准备启动该任务时使用；不要对正在运行的任务重复启动。

```bash
cd /srv/svlink/resources
python3 script/resource_manager/record_operation.py \
  --record-dir "$PWD/management/operations" \
  --resource-id dbnsfp --assembly GRCh38 --kind convert \
  --java java17 --heap 8g --threads 8 --sort-memory 4G \
  --script "$PWD/script/build_dbnsfp_ecc.sh" \
  --input "$PWD/releases/2026-10-09/GRCh38/snv/dbnsfp/dbNSFP5.4a_grch38.gz" \
  --release 5.4a --coordinates 1-based-inclusive \
  --license-status review_required \
  -- bash script/build_dbnsfp_ecc.sh
```

这是调用示例，**当前已经完成的 dbNSFP 不需要重跑**。优先在下一次新转换使用，resource ID 使用 `resource-plan.tsv` 的规范 ID。已完成的历史任务无法准确补测运行时内存和耗时。

- `--heap/--threads/--sort-memory` 是记录参数，**不会替您修改被调用脚本配置**。仍须按原脚本设置 `JAVA_BIN=java17 DBNSFP_HEAP=8g` 等；确保记录与实际一致。
- `--input`、`--output` 可重复指定明确文件；动态生成目录时，要通过任务已知路径/manifest 记录，包装器不会猜哪一份是本次输出。
- `--hash` 可选，额外计算输入/输出 MD5+SHA256；很大文件需规划磁盘 I/O。实测 command elapsed 不含前置输入 hash 与后置输出 hash。
- Linux 下使用系统 `/usr/bin/time -v` 的 maximum RSS（KiB→bytes）。这是子进程最大值，**不是同时运行的 Java+sort+bgzip RSS 总和，也不是服务器总内存**。CPU/耗时单位和范围写在每条操作记录中。
- 保存被调用脚本 SHA-256，命令正文和完整环境默认不保存，避免泄露 token/password。Java 可执行版本、声明堆参数、脚本证据、日志保留；脚本内部其他 JAR/配置需要自身 manifest 继续记录。
- 任务失败也写退出码、耗时、日志与输出状态；Ctrl-C 时向选中命令的进程组发送终止信号。不提供网页执行命令功能。
- 有 RUNNING 状态但记录器被 kill/主机重启时，显示最后记录与 PID 观察，PID 存在不被当作原任务身份的保证。

转换器可输出统计 JSON，再用 `--metrics FILE` 读取，示例：

```json
{
  "inputRecords": 100,
  "records": 98,
  "droppedRecords": 2,
  "fieldCount": 25,
  "groupCount": 6,
  "maxAttributesPerRecord": 47,
  "validationStatus": "full-order-count-and-seek-passed"
}
```

这些数字仅表示格式示例，不会进入真实网页；需要实际转换器负责统计。源发表时间等通过 `--published-at`、`--release`、`--source-url` 记录。需要区分官方 release 日期与本地下载/扫描日期。

## 5. 拉回本地与实时查看

### 离线：只同步一个 HTML

本地执行：

```bash
cd /path/to/SVLink
bash tools/resource_manager/pull_resource_inventory.sh
open "$HOME/Desktop/SDFA-resource-management/index.html"
```

可另传 `SSH_HOST REMOTE_HTML LOCAL_HTML` 三个参数。默认 `user@web01` 必须是本地可连接的 SSH 地址/别名；若只能从跳板机到集群，在 `~/.ssh/config` 设置 ProxyJump。只下载状态 HTML，不下载几十 GB 的注释资源。

页面数据是最后同步快照，显示主机、生成时间、快照年龄；勾选页面刷新不会自动越过 SSH 读取服务器。再次运行 pull 后刷新即可。页面也支持直接导入服务器 `snapshot.json`；个人计划可导出/导入备份，纯浏览器修改不会写回服务器文件。

### 实时：SSH 隧道查看服务器定期生成的网页

服务器只绑定 loopback，不开公网：

```bash
python3 -m http.server 8765 --bind 127.0.0.1 \
  --directory /srv/svlink/resources/management/report
```

本地另一个终端：

```bash
ssh -N -L 8765:127.0.0.1:8765 user@web01
```

浏览器打开 `http://127.0.0.1:8765/`，勾选刷新。状态更新精度由 server watch 间隔决定，不是逐字节下载进度接口。**scan/http server 必须在同一 SSH 隧道目标主机或正确转发**；如果采集在 compute01、隧道进 web01，启动 http.server 的主机要与隧道 endpoint 对齐；共享目录也需确认。

不要对 `0.0.0.0` 暴露私人清单。HTML 含服务器绝对路径、状态和日志片段，不能作为公共 annotation website 的下载内容。

## 6. 无法识别或错误关联的文件

路径匹配只是提示；manifest、安装 catalog、明确操作记录优先。命名识别覆盖当前项目常用资源，但不是所有 100 项的专用 parser。对未识别文件添加 bindings JSON：

```json
[
  {
    "path": "/srv/svlink/resources/releases/new/GRCh37/pgg_sites.tsv.gz",
    "resourceId": "pgg_sv",
    "assembly": "GRCh37"
  }
]
```

```bash
bash script/resource_manager/update_resource_inventory.sh --bindings "$PWD/management/bindings.json"
```

这只建立台账关联，不改变文件内容、坐标或许可，不以人工绑定表示验证通过。主清单目录已有 `resource-plan.tsv`；编辑计划需保留原始研究证据。GRCh37 下载首先确认原生 release 和坐标，不把 GRCh38 路径字符串替换后当成已验证 URL。

## 7. 验证

```bash
python3 -m unittest discover -s tools/resource_manager -p 'test_*.py' -v
node --check tools/resource_manager/inventory.js
```

开发环境另有 `qa_resource_inventory.cjs`：Chromium/WebKit、桌面/手机、file://、筛选、组装对照、真实 ECC 详情、JSON 导入、个人计划与下载检查。浏览器 QA 依赖仅在开发机，服务器包不含 Node 或这些测试依赖。
