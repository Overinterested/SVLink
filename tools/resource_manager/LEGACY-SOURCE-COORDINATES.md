# 四项历史资源的坐标复核与重新构建

## 已核对的证据

本批仅处理 1000G SV、HGSVC3 INSDEL、HGSVC3 INV、SCREEN cCRE。排除 dbNSFP，不改变活动 catalog，不覆盖原始文件、旧 ECC 或 CoLoRS 的已完成候选。

服务器原始目录为 `/srv/svlink/resources/releases/2026-10-05/GRCh38/raw`。文件路径和历史下载 URL 是线索，不是唯一证据：VCF 还检查 `##reference` 和 chr1 长度；cCRE 使用 ENCODE accession 元数据及精确文件校验值确认。

|资源|源版本证据|旧坐标处理|本次处理|
|---|---|---|---|
|1000G SV freeze_V3|reference 指向 human-b38/GRCh38DH；chr1=248956422|END 优先，否则所有 ALT 使用第一个 SVLEN；INS 未单独处理|保留源 END；INS/BND/TRA 仅用锚点；分别处理 ALT|
|HGSVC3 INSDEL|下载 URL 明确为 GRCh38；reference=hg38.no_alt.fa.gz|缺少 END 时 POS+abs(SVLEN)-1，可能把插入当区间、把序列删除的末端算短|序列删除使用 POS+len(REF)-1；插入为参考锚点|
|HGSVC3 INV|同一 GRCh38 URL/header；首条 POS=12857320、SVLEN=507789|得到 12857320–13365108|包含锚点的 VCF 记录跨度为 12857320–13365109|
|SCREEN cCRE ENCFF420VPZ|ENCODE JSON assembly=GRCh38；BED9+；MD5=ea1820bd71581ba01c94fc600fbf794d|BED start+1、end 不变，这部分正确|仍然只加一次 1；解析 BED9+1 属性，明确标记源 thickStart/thickEnd|

源文件名、大小、MD5、SHA-256、下载 URL、证据在 `legacy-source-coordinates.json` 中固定。VCF 三项的预期校验值来自服务器历史下载清单，而非新声称的在线官方校验；cCRE MD5 同时得到 ENCODE 元数据确认。

### 记录跨度不是受影响碱基集合

本次选择 **VCF record anchor-inclusive** 策略，与 VCF 记录检索跨度相容：保留左侧 padding anchor。以 HGSVC DEL 为例，POS=10669、REF 长 233、SVLEN=-232，ECC 为 10669–10901；实际被删除的 232 bp 不包括左锚点。插入为 POS–POS，绝不把插入长度当成参考跨度。INV 无 END 时，使用 POS+abs(SVLEN) 作为末端。这不是给 VCF POS 全部加 1，也不是根据记录 ID 猜坐标。

其他现存资源不自动采用这个新策略。`vcfSpanPolicy` 仅在本批新的 source-build plan 中显式启用。原始 INFO/REF/ALT 保留，仅丢弃 FORMAT 和样本列；保留 INFO 的 SAMPLE 等源注释不等同于数据已匿名。

实际小文件验证：已从服务器取回原始 HGSVC3 INV 压缩文件，对 300 条记录完整重建并 LiftOver。300 条均修复了旧末端；源/目标审计均通过。严格投影接受 201 条、拒绝 99 条（98 条不满足正向唯一完整单块映射，1 条反向验证不满足）。这些是本地真实文件测试结果，不代表服务器另外三项已经重建完成。

参考规范和生产者实现：

- https://samtools.github.io/hts-specs/VCFv4.2.pdf
- https://samtools.github.io/hts-specs/VCFv4.4.pdf （进一步明确 symbolic SV 的跨度计算；不据此把源文件版本改称 4.4）
- https://github.com/EichlerLab/pav/blob/main/pavlib/vcf.py （PAV 的 BED/VCF padding 处理；是辅助证据，不声称当前 main 就是历史 HGSVC 精确生产版本）
- https://www.encodeproject.org/files/ENCFF420VPZ/?format=json

## 在 compute01 运行

不要在 web01、web.example.org 或其他登录节点运行。默认 Java `-Xmx80g` 是上限，不是预分配或整个进程树总内存上限；外部排序另有 4G buffer。本脚本四项依次执行，不会同时启动四个 80g JVM。

将新工具包解压至独立目录后，先执行计划：

```bash
export ROOT=/srv/svlink/resources
export RM="$ROOT/script/assembly-completion-20261107-v7"
export CHAINS="$ROOT/management/liftover-dependencies-20261105-local-verified"
export PYTHON_BIN="$HOME/miniconda3/bin/python3"
export REBUILD_OUT="$ROOT/derived/legacy-coordinate-v2-$(date -u +%Y%m%dT%H%M%SZ)"
export REBUILD_LOG="$ROOT/management/legacy-coordinate-v2-$(date -u +%Y%m%dT%H%M%SZ).log"

"$PYTHON_BIN" "$RM/rebuild_legacy_coordinate_sources.py" --root "$ROOT" --dependencies "$CHAINS" --output "$REBUILD_OUT" --java "$HOME/bin/java17" --javac "$HOME/bin/javac17" --heap 80g --threads 4
```

确认计划四项路径正确，再运行下述 **一整行** 命令：

```bash
nohup "$PYTHON_BIN" "$RM/rebuild_legacy_coordinate_sources.py" --root "$ROOT" --dependencies "$CHAINS" --output "$REBUILD_OUT" --java "$HOME/bin/java17" --javac "$HOME/bin/javac17" --heap 80g --threads 4 --run --refresh-inventory > "$REBUILD_LOG" 2>&1 < /dev/null &
echo "PID=$! Log=$REBUILD_LOG Output=$REBUILD_OUT"
tail -f "$REBUILD_LOG"
```

Python 需 3.9+；不要使用此前的 `/bin/python3` 3.6。Java 和 javac 均使用明确的 17 包装器。脚本禁止在登录节点执行重建；计划模式只读少量 header 和首条数据，不计算全文件校验。

## 执行顺序和结果

1. 对四项原始文件逐项比对固定大小、MD5、SHA-256。依赖文件也核验 SHA-256。不使用 `gzip -t`；真实转换会读完整压缩流。
2. 在独立 `managed/.../<源版本>-coordinate-v2/` 生成源 ECC，不在旧文件上补一个坐标标签蒙混过关。
3. 流式解析、外部预排序，然后使用 ECCSorter 按 contig rank/contig/start/end/ID 排序；每批最多 250000 条，保留完整属性；生成 1 Mb 的 `Contig_Start_Index`、`Contig_End_Index` 和 contig record ranges。
4. 对最终源 ECC 使用 ECCReader 逐条检查坐标顺序、contig range 和记录数；通过后才开始映射。
5. GRCh38→GRCh37 采用唯一、完整、单 alignment block、等长、正反向精确往返的保守 LiftOver。失败记录单独保存在 `rejected.jsonl`，不截断坐标，不偷偷丢弃。
6. 映射后重新排序、建立同样的 ECCOptions 索引并逐条复查；每项都生成 `manifest.json`、`audit.json`、`metrics.json`、`operations/*.json` 和日志。
7. 刷新管理网站；结果仍是候选，没有激活或替换线上资源。

查看整批汇总：

```bash
cat "$REBUILD_OUT/status.tsv"
cat "$REBUILD_OUT/status.json"
```

`legacyCoordinateChanges` 是按已核对的旧 normalizer 公式重新计算后，与新坐标比较的数量，并非逐字节比较旧 ECC；`referenceSpanRules` 记录新跨度规则使用次数。输入行与 ALT 记录可能一对多；查看源构建 `metrics.json` 的 `inputRecords`、`records`、`droppedRecords`。没有受影响的 cCRE 坐标也会重建一次，以形成有证据、有明确坐标标签及命名属性的可独立复用源 ECC。

重跑时使用新的 `REBUILD_OUT`。已存在且内容与校验值、构建策略都一致的 source-v2 ECC 可复用；失败构建保留诊断信息，脚本继续处理其他资源。可用 `--only '1000g_sv@main,hgsvc_sv@insdel,hgsvc_sv@inv,screen_ccre@main'` 选择其中部分。不会重复运行已完成的 CoLoRS。

## 完成后仍需做的事

`CANDIDATE_VALIDATED` 表示坐标/排序/索引及保守往返验证通过，不表示 REF/ALT 已在 GRCh37 重新验证。LiftOver 后原始坐标、strand、REF/ALT 等放在 `sourceAttributes` 下；不能直接把该候选当成 GRCh37 VCF，也不能在论文中称为提供方原生 GRCh37 版本。抽查边界和负链案例、做真实 SV 查询 smoke test、确认版本/许可后，才人工选择是否激活。
