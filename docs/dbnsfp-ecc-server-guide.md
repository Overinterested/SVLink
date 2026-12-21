# dbNSFP 5.4a GRCh38 分组 ECC 转换

> 历史开发记录。当前 SVLink 拒绝包含 dbNSFP 的新注释任务。下述安装与验证步骤不适用于当前网站。

2026-11-07 更新：本页保留原 GRCh38 构建步骤。新增 GRCh37 明确使用 `hg19_chr/hg19_pos(1-based)`，以及两个组装的 ECCOptions 双索引审计、专用安装和配置流程，见 [dbNSFP 恢复接入与双组装检查](dbnsfp-reenable-20261107.md)。不要把旧版脚本生成的旁置 ranges.tsv 当成 ECCOptions 索引。

本流程单独转换 dbNSFP，不调用 `build_priority_resources.sh`，因此不受
ClinVar、ClinGen、HGSVC3 等资源转换失败影响。不下载数据库，不执行
`gzip -t`，不修改或删除原始 gzip 文件。

## 输出与数据语义

```text
<output>/
├── dbNSFP.ecc
├── dbNSFP.ecc.ranges.tsv
├── records.tsv.gz
├── records.tsv.gz.csi
├── schema.json
├── schema.tsv
├── header.tsv
├── normalization.json
├── ecc-stats.json
├── source-snapshot.json
├── contigs.txt
├── checksums.sha256
├── manifest.json
└── classes/
```

每个输入数据行产生一个 ECC record，不按转录本展开，不按等位基因去重。
`Identity.source_row` 是包含表头的原始文本行号；`record_id` 包含坐标、REF、
ALT 和行号，因此同一等位基因的多条数据库记录仍然可以区分。

GRCh38 的主坐标明确使用 `#chr` 和 `pos(1-based)`；`start=end=pos`。
hg19、hg18、hs1 坐标是独立来源字段，不会被替代成主坐标。
此命令要求操作者确认输入为 GRCh38，不能仅靠这两个列名推断组装版本。

## Field groups

| Group | 内容 | 类型 |
| --- | --- | --- |
| Index | contig、contig_rank、start、end | string/int32/int64 |
| Identity | source_row、record_id | int64/string |
| Coordinate | 源 chr、pos(1-based) | string/int64 |
| Coordinate_hg19/hg18/hs1 | 其他组装坐标 | string/int64Array |
| Allele | ref、alt、rs_dbSNP、Ancestral_allele | string |
| Gene | genename、Ensembl_geneid | string |
| Transcript | 转录本 ID、HGVS、APPRIS、MANE、TSL 等 | string |
| Protein | 氨基酸变化、aapos、蛋白 ID、UniProt、InterPro | string/int32Array |
| Coding | strand、codon、codonpos、degeneracy | string/int32Array |
| Clinical | 全部 clinvar_* | string |
| AncientGenome | 古人类等位基因信息 | string |
| Predictor_<模型> | score、rankscore、prediction | float16Array/string |
| Constraint_Aloft | 全部 Aloft 字段保留源文本，包含概率、比例表达与分类 | string |
| Conservation | GERP、phyloP、phastCons、bStatistic | float16Array |
| Population_<数据库> | AC、AN、AF、nhomalt、population、flags | float64Array/string |
| Other | 尚无明确类型规则的原始列 | string |

所有表头列均出现在 schema 和 ECC 中；未知列会作为 `Other` 下的 string
保存。不是删除未知列，也不是把数百列拼到通用 ECC 的 attributes 中。

数值列使用数组兼容单值与多值：`0.1;.;0` 是一个长度为 3 的数组，保留
顺序和缺失位置。这里只拆分数字列的 `;`，不假定各预测器与 transcript ID
列表具有相同的顺序，也不在转换阶段计算最大分数。其他复杂值原样保留。

整数缺失值：int32 使用 `Integer.MIN_VALUE`，int64 使用 `Long.MIN_VALUE`。
浮点缺失值使用 NaN；`0` 是有效值，不能替代 `.`。字符串 `.` 或空值映射为空字符串，
但是 `./.`、`.;.` 等复合字符串保留，完整原值也保存在详情文件中。

2026-10-11 的真实文件转换在 `RegeneronME_AFR_AC` 出现非整数值，
所以不能仅根据 AC/AN 字段名断言它是整数。本版所有群体 AC、AN、nhomalt
与 AF 使用 `float64Array`，接受整数、小数、科学计数法，`.` 使用 NaN。
不四舍五入或截断小数，也不推断这些小数产生的生物学原因。
double 是数值投影，大于 2^53 的整数可能无法精确表示；原始十进制文本仍保留在
详情文件中。坐标、aapos 等语义明确的整数列继续使用整数与 MIN_VALUE 哨兵。

schema 升级为 `dbnsfp-grouped-v4`，避免消费者按旧版数值数组解码已改为字符串的字段。
转换器在读入前 10000 个原始数据行时做数值预检查，并由 Java 检查全部写入行。
这不是全文件预扫描，也不能保证文件后续行不会出现新的类型异常。

真实第 4447 行的 `Aloft_Fraction_transcripts_affected` 为 `1/1`，不是普通浮点
文本。该列作为字符串保留，包含 `1/1;0/2;.` 这样的表达时也不做除法或折叠。
真实第 192360 行的 `Aloft_prob_Tolerant` 也含 `0.1543|0.09275` 嵌套值。
本版整个 Aloft group 使用 string，保留 `;` 外层和 `|` 内层的源表达、顺序、
缺失项和分母。不会展平，不计算平均或最大值，也不猜测它与转录本 ID 的对应关系。
完整单元格为 `.` 时仍遵循字符串缺失值规则转为空字符串；详情文件保存原始 `.`。
其他已支持的普通评分仍用 float16Array。若后续需要数值筛选 Aloft，必须先根据
该版本数据定义建立单独解析器与筛选规则，不能把源文本直接当作单一分数。
上游预检查失败时，下游可能写出部分临时记录并打印 `[ECC_WRITTEN]`；这不是
全任务成功。shell 的 pipefail 会阻止发布，只有最终 `[SUCCEEDED]` 才是完整成功。

功能评分采用 `float16Array`，这是有损数值投影，不能用于声称精确复现原始评分。
AF 使用 `float64Array`，避免罕见频率被 float16 舍入到 0；CADD/Eigen 的部分
raw score 同样保留 float64。原始所有列的文本值均保留在 BGZF 详情文件中。
超出 float16 有限范围的评分将报出 source_row 和字段并停止，需要调整该字段
schema；不会悄悄变成无穷大。低于半精度可表示范围的非零数值计入
`float16UnderflowCandidates`，精确值仍在详情文件。

`records.tsv.gz` 的前五列为 `chrom,pos,ref,alt,source_row`，后面是其余源列。
TSV 行顺序与 ECC 一致。第一列以 `#chrom` 命名，供 Tabix 跳过表头。
坐标匹配不能代表同一等位基因：精确 SNP 查询还必须检查 REF 和 ALT。
SV 区间内的 dbNSFP SNP 是区域背景记录，不能据此断言被测试样本拥有这些 SNP。

## 1. 安装脚本

把独立脚本包上传到服务器 `/srv/svlink/resources/` 后解压：

```bash
cd /srv/svlink/resources
mkdir -p script
tar -xzf sdfa-dbnsfp-ecc-20261010.tar.gz -C script
```

包中有 `build_dbnsfp_ecc.sh`、`dbnsfp_ecc_schema.py`、
`DbnsfpEccBuilder.java`、测试与本说明；三份构建文件必须在同一目录。

## 2. 检查运行工具

```bash
python3 --version
java -version
javac -version
sort --version
command -v bgzip
command -v tabix
ls -lh runtime/ecc-alpha-5.1.jar
df -h .
```

需要 Python 3.6+、JDK 8+、Linux GNU sort、HTSlib 的 bgzip/tabix，以及
`runtime/ecc-alpha-5.1.jar`。不需要 SDFA5.0.jar 或 annotation-ecc.jar。
如果 bgzip/tabix 缺失，可在现有 conda/mamba 环境安装 HTSlib 并激活环境，
不要把普通 gzip 作为 bgzip 替代。

```bash
conda create -n sdfa-dbnsfp -c conda-forge -c bioconda python=3.11 htslib
conda activate sdfa-dbnsfp
```

conda 环境不会自动包含 JDK，请再次确认 `java` 和 `javac` 可用。

转换器兼容 Java 8，编译目标固定为 Java 8，不使用 Java 11 的
`Files.writeString`。如果 `java` 与 `javac` 来自不同安装目录，可明确设置：

```bash
export JAVA_BIN=/your/jdk/bin/java
export JAVAC_BIN=/your/jdk/bin/javac
```

若旧日志报 `Files.writeString` 编译错误，更新脚本包后直接重新运行；编译阶段
尚未读取原始数据，旧 `.building` 目录可保留，新任务默认使用新的输出目录。

## 3. 单独启动 dbNSFP 转换

```bash
cd /srv/svlink/resources

export DBNSFP_THREADS=8
export DBNSFP_HEAP=8g
export DBNSFP_SORT_MEMORY=4G

nohup bash script/build_dbnsfp_ecc.sh \
  --input /srv/svlink/resources/releases/2026-10-09/GRCh38/snv/dbnsfp/dbNSFP5.4a_grch38.gz \
  --ecc-jar /srv/svlink/resources/runtime/ecc-alpha-5.1.jar \
  > dbnsfp-ecc-build.log 2>&1 &
```

输出默认建立在：

```text
releases/2026-10-09/GRCh38/snv/dbnsfp/ecc-builds/<UTC时间-PID>/
```

日志最前面的 `[output]` 会给出准确路径。如需固定输出目录，追加
`--output /srv/svlink/resources/dbnsfp-5.4a-grch38-ecc-v4`；
该目录必须尚不存在。既有成品不自动覆盖。

排序可能需要大量临时磁盘，不能用压缩文件大小推断所需空间：临时行接近
完整解压后的数据体积，外部排序还可能产生多轮归并文件；成品同时保存 ECC
和压缩详情。脚本把解压、排序、ECC 写入串联，避免永久保存两份巨型未压缩 TSV，
但仍需充足临时磁盘。使用容量更大的临时盘时，在启动前设置：

```bash
export DBNSFP_SORT_TMP=/your/large/scratch/svlink
df -h /your/large/scratch
```

8g 是 Java heap 上限，4G 是 sort 缓冲设置，不代表总 RSS 恰好 12GB。
系统、GNU sort 并行线程、BGZF 压缩和 native buffer 还有额外开销。
24 核/90GB 节点建议先运行一个此类构建，不与其他巨型构建同时启动。
目前没有服务器全量运行时间和峰值 RSS 数据，不预估保证值。

## 4. 进度和验收

```bash
tail -f dbnsfp-ecc-build.log
pgrep -afu "$USER" 'dbnsfp_ecc_schema|DbnsfpEccBuilder|bgzip|sort'
```

日志阶段：编译 → 流式读取/排序 → 写 ECC/BGZF → CSI → ECC 全量读取验收 →
输出校验值和 manifest → 发布目录。排序阶段可能较长；每读入或写入一百万条
记录会打印计数。`tail -f` 的 Ctrl+C 只退出看日志，不终止 nohup 构建。

成功必须看到：

```text
[ECC_WRITTEN] records=...
[ECC_VERIFIED] records=... groups=... fields=...
[SUCCEEDED] dbNSFP ECC + indexed details: <output>
```

把以下路径替换成日志中的实际 output 后查看：

```bash
less <output>/manifest.json
less <output>/normalization.json
less <output>/schema.json
tabix <output>/records.tsv.gz '1:65565-65565'
```

最后一条是查询你给出的示例坐标，不承诺真实文件一定包含该记录；命中行仍
须筛选 REF=A、ALT=C。`source_row` 可用于和 ECC record 精确连接。

## 错误与恢复

转换器不额外调用 `gzip -t`，但完整读取 gzip 到 EOF 时 Python 解压器会
自然发现截断/CRC 错误。遇到输入列数错误、非法主坐标、未知 contig、类型转换
失败、压缩/索引失败或 ECC 计数不一致，流程退出非零，成品目录不发布。

失败输出保留在 `<output>.building/`，供查看 schema 与日志；排序临时文件也可能
保留。失败重跑时使用新的 output，不删除原始数据，不将 `.building` 手工改成成品。
本流程不提供断点续建，重新启动会重新读取源文件。

`manifest.json` 记录源文件路径/大小/mtime 和输出 SHA-256，明确标注没有额外执行
源文件官方 checksum 验证。文件发布前会检查源文件和 JAR 是否在构建中被替换。

本地验收覆盖真实 ECC 写入/读取、负分数、半精度多值数组、缺失值、极低 AF、
重复/乱序记录、Tabix 原值查询，以及截断文件和列数错误时不发布输出。
这不能代替服务器上完整 5.4a 数据的验收；真实数据若含未支持的数值表达，
日志会给出具体 field 和 source_row，需调整该字段规则后在新目录重跑。

这是新的 `dbnsfp-grouped-v4` 专用 schema，当前通用 `annotate-ecc`/Web 目录不会
自动识别其 grouped `Index` 坐标或 SNV allele 语义。不能把产物直接加入 KnownSV
配置然后宣称接入成功；服务端需使用专用 SNP 查询适配器或后续支持该 schema。
此脚本完成格式转换与构建验收，保留许可状态为 `review_required`。
