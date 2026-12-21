# dbNSFP 恢复接入与双组装检查

> 历史开发记录。当前 SVLink 拒绝包含 dbNSFP 的新注释任务。下述安装与验证步骤不适用于当前网站。

## 当前实测状态

2026-11-07 在服务器共享目录进行文件发现、manifest 读取与有界 ECCReader 检查：

| 项目 | GRCh38 | GRCh37 |
| --- | --- | --- |
| 原始文件 | dbNSFP5.4a_grch38.gz，55,386,634,577 bytes | dbNSFP5.4a_grch37.gz，55,104,440,302 bytes |
| 成功发布的 ECC | 已找到，35,832,569,809 bytes | 本次搜索未找到 |
| ECC 记录数 | 91,571,221 | 待构建，不预填相同数值 |
| schema | dbnsfp-grouped-v4，61 groups，514 fields | 新建同类 schema |
| ECCOptions | 实际为空；没有 contig_pos_index 或双索引 | 待构建 |
| 本次检查 | 首、中、末三条 seek 成功；未重新逐条扫描 | 原始文件表头可读，尚无 ECC 可审计 |
| 网站安装 | 未发现已配置的专用 manifest | 未安装 |

GRCh38 成品：

```text
/srv/svlink/resources/releases/2026-10-09/GRCh38/snv/dbnsfp/ecc-builds/20261012T003212Z-7851/dbNSFP.ecc
```

两个原始文件均位于上述 `GRCh38/snv/dbnsfp` 父目录，均有 `#chr`、`pos(1-based)` 和 `hg19_*` 列。父目录或文件名不能证明列的组装含义。构建 GRCh38 明确选 `#chr/pos(1-based)`；GRCh37 明确选 `hg19_chr/hg19_pos(1-based)`，保留其他坐标列作为源属性。GRCh37 不对整个 SNV 表运行区间 LiftOver；缺失目标坐标的记录写入 unmapped.tsv，并计入 normalization.json。

此前“移除 dbNSFP”的限制已按新指示解除。它恢复在资源管理网站中的 GRCh37/GRCh38 状态及存储统计；普通 interval 活动目录仍不收录它，因为 Web 使用专门的 reference-background 读取器。

## 在 compute01 执行

工具包已解压到独立目录，不覆盖此前转换脚本。以下命令必须在计算节点的终端运行；脚本拒绝 web/app/login 节点上的 `--run`。

```bash
export ROOT=/srv/svlink/resources
export RM="$ROOT/script/dbnsfp-reenable-20261107-v1"
export PYTHON_BIN=/opt/conda/bin/python3
export PATH=/opt/conda/envs/sdfa-ucsc-tools/bin:$PATH

# 检查 bgzip/tabix 可用；不要执行 gzip -t。
command -v bgzip
command -v tabix
bash "$RM/reenable_dbnsfp.sh" --root "$ROOT" --build-missing-grch37

export DBNSFP_LOG="$ROOT/management/dbnsfp-reenable-$(date +%Y%m%dT%H%M%S).log"
nohup bash "$RM/reenable_dbnsfp.sh" --root "$ROOT" --java "$HOME/bin/java17" --javac "$HOME/bin/javac17" --heap 80g --build-heap 8g --threads 4 --sort-memory 4G --build-missing-grch37 --refresh-inventory --run > "$DBNSFP_LOG" 2>&1 < /dev/null &
echo "PID: $!"
echo "$DBNSFP_LOG"
tail -f "$DBNSFP_LOG"
```

`--heap 80g` 是索引构建/验证进程的堆上限，不代表始终占用 80 GB。原始表转换使用 `--build-heap 8g`，外部 sort 使用 4G 缓冲，sort/bgzip 使用 4 线程。任务串行处理两个组装；同一资源根目录使用锁，避免重复启动。

GRCh37 大表的转换可能耗时较长并产生大量临时排序文件。脚本在构建前检查保守空间预算：GRCh37 压缩源大小的六倍加上既有 GRCh38 ECC 大小，约 341 GiB；这是空间预检预算，不是实测最终大小。原始文件、已发布 ECC 和历史失败目录均保留。

默认工作顺序：

1. 对既有 GRCh38 ECC 仅投影读取 contig/start/end，逐条验证顺序，生成 1 Mb 索引，并无损复制压缩数据块到新的候选文件。
2. 独立扫描新文件，与每条坐标计算出的索引比较，并逐字节比较源/目标压缩块。写入 `Contig_Start_Index`、`Contig_End_Index`、`RESOURCE_RECORD_RANGES`、`RESOURCE_RECORD_COUNT` 和索引语义 metadata。
3. 专用安装器计算 ECC SHA-256，完整扫描 Index 组、验证 point 坐标和 contig rank，建立物理块坐标索引，并将代次元数据及规范 C/B 索引字节写入 Options-only `context.ecc`。不再生成独立 context manifest 或索引 TSV。
4. 执行安装验证及一条真实正向查询，保留检查结果。
5. 从原始表新建缺失的 GRCh37 grouped ECC、精确 BGZF/CSI 明细，再重复索引和安装验收。
6. 更新资源管理网站。不会修改线上活动目录、配置或重启服务。

原本已排序的 dbNSFP 不需要重新 ECCSort；构建新表时以 contig rank、contig、目标 position、ref、alt、source row 进行外部排序，得到 `contig → start → end` 有序的 point 记录。验证不通过时停止该组装的发布，不自动修剪或修改坐标。

## 查看完成情况

```bash
# 从本次日志最后一条 [RESULTS] 获取输出目录。
export DBNSFP_RESULT=/absolute/path/to/this-run
cat "$DBNSFP_RESULT/status.json"
cat "$DBNSFP_RESULT/dbnsfp-candidate.env"
```

两个状态均为 `PASSED` 才表示本轮全部完成。输出目录为：

```text
derived/dbnsfp-context/<UTC-run-id>/
  status.json
  dbnsfp-context.jar
  dbnsfp-candidate.env
  GRCh38/
    dbNSFP.ecc
    context.ecc
    inspection.json
    smoke.json
    operations/<phase>/*.json, *.log, *.usage.txt
  GRCh37/
    grouped-source/     # grouped ECC、原始精确明细、CSI、schema 和计数
    ...                # 与 GRCh38 相同的索引/安装结果
```

每个阶段记录执行主机、Java 版本、堆限制、线程设置、耗时、CPU 时间、峰值 RSS、输入/输出路径和大小。完整扫描证据存于 `management/ecc-audits/dbnsfp-<run-id>/` 并绑定文件指纹。源数据转换 manifest 记录转换产物的 SHA-256；context ECC Options 记录安装绑定的 ECC、schema 和坐标索引 SHA-256。不会把未重新计算的原始输入 MD5 标为已验证。

如果已有其他 GRCh37 ECC，使用 `--grch37-ecc /absolute/path/dbNSFP.ecc` 指定；不要再加 `--build-missing-grch37`。若先前在补索引阶段失败，也可用此参数复用已成功发布的 `GRCh37/grouped-source/dbNSFP.ecc`，避免重复转换大表。

## 网站启用

本次代码增加了 GRCh37 专用 context ECC 配置及按任务输入组装选择 generation 的逻辑。需要部署更新后的 Spring JAR 和 dbNSFP runtime，旧版本不会自动获得 GRCh37 支持。`context.ecc` 内的绑定记录服务器绝对源 ECC 路径，不能直接复制到其他源文件位置使用；搬迁或替换源 ECC 后需要在新位置重新安装，以更新文件身份绑定。

两个候选均通过后，在服务的环境配置中设置实际生成路径：

```bash
SDFA_DBNSFP_CONTEXT_ECC=/absolute/path/GRCh38/context.ecc
SVLINK_DBNSFP_CONTEXT_ECC_GRCH37=/absolute/path/GRCh37/context.ecc
```

也可以在 Spring 外部 YAML 的 `sdfa` 下设置 `dbnsfp-context-ecc` 和 `dbnsfp-context-ecc-grch37`。绑定 ECC Options 自含索引和代次元数据，部署时每个组装只需一个 `.context.ecc` 文件。继续沿用已部署的 dbNSFP runtime 配置路径，将该路径中的 jar 更新为本轮产物 `dbnsfp-context.jar`。由部署人员按既有发布流程更新 JAR、配置并重启，然后分别提交一个 GRCh37 和 GRCh38 小任务确认资源选择、正向查询、缺失值和导出。

Web 的 dbNSFP 模块目前仍是 **reference-region SNV background**：可查询 CADD_raw、CADD_phred、CADD_raw_rankscore；只有精度足够的 CADD_raw 开放统计。514 个属性已经保存在 ECC/精确明细中，但本次不声称 Web 已对全部属性开放展示或统计。float16 为有损投影，缺失值不能当作零；区间内参考 SNV 不表示样本携带这些 SNV，也不是 SV 致病性结论。

本地真实小样本端到端验证覆盖：两个组装构建、排序、ECCOptions 双索引、压缩块不变、安装、正向查询、网站审计证据回读；大型服务器文件的全量结论须以计算节点本轮日志为准。
