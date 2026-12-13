import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.commandparser.OptionValues;
import edu.sysu.pmglab.ecc.ECCOutputOption;
import edu.sysu.pmglab.ecc.ECCWriter;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** 流式转换保守性评分区间并写入 ECC，保留原区间，不按碱基展开。 */
public final class ConservationEccBuilder {
    /** 创建无实例状态的评分构建工具。 */
    public ConservationEccBuilder() {}

    /**
     * 按常染色体、性染色体、线粒体和其他序列的顺序确定排序编号。
     * @param chrom 原始序列名，允许以 {@code chr} 开头，忽略大小写。
     * @return 标准染色体编号为 1 至 25，其他序列为 1000。
     */
    static int rank(String chrom) {
        String value = chrom.toLowerCase(Locale.ROOT);
        if (value.startsWith("chr")) value = value.substring(3);
        try {
            int n = Integer.parseInt(value);
            if (n >= 1 && n <= 22) return n;
        } catch (NumberFormatException ignored) {
            // 非数字序列名继续按下方的名称规则排序。
        }
        if (value.equals("x")) return 23;
        if (value.equals("y")) return 24;
        if (value.equals("m") || value.equals("mt")) return 25;
        return 1000;
    }

    /**
     * 将标准输入的零基半开 bedGraph 区间转为一基闭区间，输出排序编号并保留分数原文。
     * @throws Exception 输入为空、区间或分数无效，或标准流读写失败。
     */
    static void normalize() throws Exception {
        try (BufferedReader input =
                        new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8), 1048576);
                BufferedWriter output =
                        new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.UTF_8), 1048576)) {
            String line, previousChrom = null;
            int previousRank = -1;
            long count = 0;
            while ((line = input.readLine()) != null) {
                String[] f = line.split("\t", -1);
                if (f.length != 4) throw new IOException("Expected four bedGraph columns: " + line);
                long start = Long.parseLong(f[1]), end = Long.parseLong(f[2]);
                double score = Double.parseDouble(f[3]);
                if (f[0].isEmpty() || start < 0 || end <= start || start == Long.MAX_VALUE || !Double.isFinite(score))
                    throw new IOException("Invalid bedGraph interval/score: " + line);
                if (!f[0].equals(previousChrom)) {
                    previousChrom = f[0];
                    previousRank = rank(previousChrom);
                }
                output.write(previousRank + "\t" + f[0] + "\t" + (start + 1) + "\t" + end + "\t" + f[3] + "\n");
                count++;
                if (count % 10000000 == 0) System.err.println("[score input] intervals=" + count);
            }
            if (count == 0) throw new IOException("Empty bigWig conversion");
            System.err.println("[score input complete] intervals=" + count);
        }
    }

    /**
     * 依次按排序编号、序列名、起点和终点比较当前记录与前一条记录。
     * @param rank 当前排序编号。
     * @param chrom 当前序列名。
     * @param start 当前起点。
     * @param end 当前终点。
     * @param prevRank 前一条记录的排序编号。
     * @param prevChrom 前一条记录的序列名。
     * @param prevStart 前一条记录的起点。
     * @param prevEnd 前一条记录的终点。
     * @return 负数、零、正数分别表示当前记录排在之前、相同或之后。
     */
    static int compare(int rank, String chrom, long start, long end, int prevRank, String prevChrom, long prevStart,
            long prevEnd) {
        int c = Integer.compare(rank, prevRank);
        if (c != 0) return c;
        c = chrom.compareTo(prevChrom);
        if (c != 0) return c;
        c = Long.compare(start, prevStart);
        return c != 0 ? c : Long.compare(end, prevEnd);
    }

    /**
     * 从标准输入读取已排序的五列区间，按序列分块，每块至多 65536 条。
     * 将零基闭合记录范围写入 ECC 选项，同时生成坐标范围表和统计文件。
     * @param file 目标 ECC 路径。
     * @param name 资源名。
     * @param release 资源发布标识。
     * @param assembly 参考组装名。
     * @throws Exception 输入为空、排序或区间校验失败、覆盖长度溢出或读写失败。
     */
    static void write(Path file, String name, String release, String assembly) throws Exception {
        ECCOutputOption option =
                new ECCOutputOption(file.toFile())
                        .addMeta("resource.name", name)
                        .addMeta("resource.release", release)
                        .addMeta("resource.assembly", assembly)
                        .addMeta("resource.schema", "conservation-score-v1")
                        .addMeta("resource.coordinate_system", "1-based-inclusive")
                        .addMeta("resource.source_coordinate_system", "0-based-half-open")
                        .addMeta("resource.sorted_by", "contig_rank,contig,start,end")
                        .addMeta("resource.record_range_format", "zero-based-inclusive record indexes")
                        .addMeta("resource.score_precision", "float64 from bedGraph text; no float16 quantization")
                        .addField("contig", FieldType.string)
                        .addField("contig_rank", FieldType.int32)
                        .addField("start", FieldType.int64)
                        .addField("end", FieldType.int64)
                        .addField("score", FieldType.float64);
        LinkedHashMap<String, String> contigs = new LinkedHashMap<>(), blocks = new LinkedHashMap<>();
        long count = 0, bases = 0, contigFirst = 0, blockFirst = 0;
        long blockMin = 0, blockMax = 0, prevStart = 0, prevEnd = 0;
        String prevChrom = null;
        int prevRank = -1;
        double min = Double.POSITIVE_INFINITY, max = Double.NEGATIVE_INFINITY;
        try (BufferedReader input =
                        new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8), 1048576);
                ECCWriter writer = option.instance();
                BufferedWriter ranges =
                        Files.newBufferedWriter(Paths.get(file + ".ranges.tsv"), StandardCharsets.UTF_8)) {
            ranges.write("contig\trange_start\trange_end\trecord_start\trecord_end\n");
            BoxRecord row = writer.getRecord();
            String line;
            while ((line = input.readLine()) != null) {
                String[] f = line.split("\t", -1);
                if (f.length != 5) throw new IOException("Expected five normalized score columns");
                int rank = Integer.parseInt(f[0]);
                String chrom = f[1];
                long start = Long.parseLong(f[2]), end = Long.parseLong(f[3]);
                double score = Double.parseDouble(f[4]);
                boolean newContig = !chrom.equals(prevChrom);
                if (start < 1 || end < start || !Double.isFinite(score)
                        || rank != (newContig ? rank(chrom) : prevRank)) {
                    throw new IOException("Invalid sorted score record");
                }
                if (count > 0 && compare(rank, chrom, start, end, prevRank, prevChrom, prevStart, prevEnd) < 0)
                    throw new IOException("Input not sorted");
                if (!newContig && start <= prevEnd)
                    throw new IOException("Overlapping source score intervals on " + chrom);
                if (count > 0 && (newContig || count - blockFirst >= 65536)) {
                    ranges.write(prevChrom + "\t" + blockMin + "\t" + blockMax + "\t" + blockFirst + "\t" + (count - 1)
                            + "\n");
                    blocks.put(prevChrom + "#" + blockFirst, blockFirst + "-" + (count - 1));
                    blockFirst = count;
                }
                if (newContig) {
                    if (prevChrom != null) contigs.put(prevChrom, contigFirst + "-" + (count - 1));
                    if (contigs.containsKey(chrom)) throw new IOException("Noncontiguous contig: " + chrom);
                    contigFirst = count;
                }
                if (blockFirst == count) blockMin = start;
                blockMax = end;
                row.set(0, chrom);
                row.set(1, rank);
                row.set(2, start);
                row.set(3, end);
                row.set(4, score);
                writer.write(row);
                count++;
                bases = Math.addExact(bases, end - start + 1);
                min = Math.min(min, score);
                max = Math.max(max, score);
                prevRank = rank;
                prevChrom = chrom;
                prevStart = start;
                prevEnd = end;
                if (count % 10000000 == 0) System.err.println("[score ECC] intervals=" + count);
            }
            if (count == 0) throw new IOException("No score records");
            contigs.put(prevChrom, contigFirst + "-" + (count - 1));
            blocks.put(prevChrom + "#" + blockFirst, blockFirst + "-" + (count - 1));
            ranges.write(prevChrom + "\t" + blockMin + "\t" + blockMax + "\t" + blockFirst + "\t" + (count - 1) + "\n");
            writer.addOption(new ECCOptionItem("RESOURCE_RECORD_RANGES", FieldType.stringMap, contigs));
            writer.addOption(new ECCOptionItem("RESOURCE_BLOCK_RANGES", FieldType.stringMap, blocks));
            writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT", count));
        }
        String stats = "{\"records\":" + count + ",\"coveredBases\":" + bases + ",\"minimum\":" + min
                + ",\"maximum\":" + max + ",\"contigs\":" + contigs.size() + "}\n";
        Files.write(Paths.get(file + ".stats.json"), stats.getBytes(StandardCharsets.UTF_8));
        System.out.println("[SCORE_ECC_WRITTEN] " + stats.trim());
    }

    /**
     * 执行标准化或写入命令。写入时默认使用 {@code GRCh38}。
     * @param args {@code normalize}，或 {@code write} 后接输出路径、名称、发布标识和可选组装。
     * @throws IllegalArgumentException 命令或参数个数不合法。
     * @throws Exception 输入转换、区间校验或资源写入失败。
     */
    public static void main(String[] args) throws Exception {
        CommandParser parser = new CommandParser().addOptions(CommandOption.flag("normalize").build(),
                CommandOption.named("write").converter(String[].class).arity(3, 4).greedy(true).build());
        if (args.length == 0 || !(args[0].equals("normalize") || args[0].equals("write"))
                || !parser.get(args[0]).arity().contains(args.length - 1)) {
            throw new IllegalArgumentException(
                    "Usage: ConservationEccBuilder normalize | write OUTPUT NAME RELEASE [ASSEMBLY]");
        }
        OptionValues options = parser.parse(args);
        if (options.passed("normalize")) {
            normalize();
        } else {
            String[] values = options.value("write");
            write(Paths.get(values[0]), values[1], values[2], values.length == 4 ? values[3] : "GRCh38");
        }
    }
}
