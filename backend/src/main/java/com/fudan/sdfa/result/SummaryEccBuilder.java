package com.fudan.sdfa.result;

import edu.sysu.pmglab.ecc.ECCOutputOption;
import edu.sysu.pmglab.ecc.ECCWriter;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import org.springframework.stereotype.Component;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.zip.GZIPInputStream;
import java.io.FilterInputStream;
import org.springframework.beans.factory.annotation.Value;

/** 流式扫描任务中的 VCF，并按固定六列格式写出 ECC 摘要。 */
@Component
public class SummaryEccBuilder {

    /** 需要统计的基因区域 INFO 键，顺序同时决定首次写入顺序。 */
    private static final String[] REGION_KEYS = {
            "EXON", "INTRON", "UTR5", "UTR3", "PROMOTER", "INTERGENIC"
    };

    /** 每个输入文件解压后允许读取的最大字节数。 */
    @Value("${sdfa.max-decompressed-bytes:2147483648}")
    private long maxDecompressedBytes = 2147483648L;

    /**
     * 汇总列表中的 VCF 并写入 ECC；没有有效变异时不创建输出文件。
     * 写出时复用同一个 {@link BoxRecord}，各分类保留首次遇到的顺序。
     *
     * @param inputFiles 输入文件路径列表，为 {@code null} 或空列表时直接返回。
     * @param output 摘要输出路径。
     * @throws IOException 输入读取或输出写入失败。
     */
    public void buildIfVcf(List<String> inputFiles, Path output) throws IOException {
        if (inputFiles == null || inputFiles.isEmpty()) return;
        SummaryAccumulator accumulator = new SummaryAccumulator();
        for (int i = 0; i < inputFiles.size(); i++) {
            Path path = Path.of(inputFiles.get(i));
            if (isVcf(path)) scanVcf(path, accumulator);
        }
        if (accumulator.totalVariants == 0) return;
        Files.createDirectories(output.toAbsolutePath().normalize().getParent());
        ECCOutputOption option = new ECCOutputOption(output.toFile())
                .addField("metric", FieldType.string)
                .addField("dimension", FieldType.string)
                .addField("category", FieldType.string)
                .addField("value", FieldType.float64)
                .addField("count", FieldType.int64)
                .addField("denominator", FieldType.int64);
        ECCWriter writer = option.instance();
        BoxRecord record = writer.getRecord();
        try {
            writeMap(writer, record, "count", accumulator.svTypeCounts, accumulator.totalVariants);
            writeMap(writer, record, "chromosome", accumulator.chromosomeCounts, accumulator.totalVariants);
            writeMap(writer, record, "length_bin", accumulator.lengthBins, accumulator.totalVariants);
            writeMap(writer, record, "gene_region", accumulator.regionCounts, accumulator.totalVariants);
            writeMap(writer, record, "filter", accumulator.filterCounts, accumulator.totalVariants);
            writeMap(writer, record, "quality", accumulator.qualityCounts, accumulator.totalVariants);
            writeMap(writer, record, "allele_frequency", accumulator.afBins, accumulator.totalVariants);
            writeMap(writer, record, "carrier_count", accumulator.carrierBins, accumulator.totalVariants);
            record.set(0, "summary");
            record.set(1, "global");
            record.set(2, "total_length");
            record.set(3, (double) accumulator.totalLength);
            record.set(4, accumulator.totalLength);
            record.set(5, accumulator.totalVariants);
            writer.write(record);
        } finally {
            writer.close();
        }
    }

    /**
     * 逐行读取一个 VCF，将有效记录累加到本次调用专用的统计容器。
     * 支持 GZIP 输入，关闭字符流时同时关闭其包装的输入流。
     *
     * @param path 输入文件路径。
     * @param accumulator 本次汇总的累加器。
     * @throws IOException 读取失败或解压后的字节数超出配置上限。
     */
    private void scanVcf(Path path, SummaryAccumulator accumulator) throws IOException {
        InputStream input = Files.newInputStream(path);
        if (path.getFileName().toString().endsWith(".gz") || path.getFileName().toString().endsWith(".bgz")) {
            input = new GZIPInputStream(input, 64 * 1024);
        }
        input = new FilterInputStream(input) {
            /** 当前输入流已交付的解压后字节数。 */
            private long count;

            /**
             * 读取字节块并执行解压大小限制。
             *
             * @param buffer 接收读取结果的数组。
             * @param offset 数组中的写入偏移量。
             * @param length 最多读取的字节数。
             * @return 实际读取字节数，流结束时为 {@code -1}。
             * @throws IOException 读取失败或超过大小限制。
             */
            @Override public int read(byte[] buffer, int offset, int length) throws IOException {
                int read = super.read(buffer, offset, length);
                if (read > 0 && (count += read) > maxDecompressedBytes) throw new IOException("Decompressed input exceeds configured byte limit");
                return read;
            }

            /**
             * 读取单字节并执行解压大小限制。
             *
             * @return 无符号字节值，流结束时为 {@code -1}。
             * @throws IOException 读取失败或超过大小限制。
             */
            @Override public int read() throws IOException {
                int value = super.read();
                if (value >= 0 && ++count > maxDecompressedBytes) throw new IOException("Decompressed input exceeds configured byte limit");
                return value;
            }
        };
        BufferedReader reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8), 64 * 1024);
        try {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.length() == 0 || line.charAt(0) == '#') continue;
                String[] fields = line.split("\\t", -1);
                if (fields.length < 8) continue;
                String info = fields[7];
                long position = parseLong(fields[1], 0L);
                long end = infoLong(info, "END", position);
                if (end < position) end = position;
                long length = end - position + 1L;
                String type = infoValue(info, "SVTYPE");
                if (type == null || type.length() == 0) type = inferType(fields[4]);
                increment(accumulator.svTypeCounts, type);
                increment(accumulator.chromosomeCounts, fields[0]);
                increment(accumulator.lengthBins, lengthBin(length));
                accumulator.totalVariants++;
                accumulator.totalLength += length;
                String filter = fields[6].length() == 0 ? "MISSING" : fields[6];
                increment(accumulator.filterCounts, filter);
                if (".".equals(fields[5])) increment(accumulator.qualityCounts, "MISSING");
                else increment(accumulator.qualityCounts, "PRESENT");
                updateRegions(info, accumulator.regionCounts);
                updateAlleleFrequency(info, accumulator.afBins);
                updateCarrierCount(fields, accumulator.carrierBins);
            }
        } finally {
            reader.close();
        }
    }

    /**
     * 将一个分类计数表按迭代顺序写入 ECC，覆盖并复用全部六列。
     *
     * @param writer 本次摘要的写入器。
     * @param record 可复用的写入记录。
     * @param dimension 分类维度。
     * @param values 分类及其计数。
     * @param denominator 本次汇总的变异总数。
     * @throws IOException ECC 写入失败。
     */
    private void writeMap(ECCWriter writer, BoxRecord record, String dimension,
                          Map<String, Long> values, long denominator) throws IOException {
        for (Map.Entry<String, Long> entry : values.entrySet()) {
            record.set(0, "count");
            record.set(1, dimension);
            record.set(2, entry.getKey());
            record.set(3, (double) entry.getValue());
            record.set(4, entry.getValue());
            record.set(5, denominator);
            writer.write(record);
        }
    }

    /**
     * 累加基因区域；区域值为空或为点时跳过，基因键只需存在即可计数。
     *
     * @param info 当前变异的 INFO 文本。
     * @param counts 区域计数容器。
     */
    private void updateRegions(String info, Map<String, Long> counts) {
        for (int i = 0; i < REGION_KEYS.length; i++) {
            String value = infoValue(info, REGION_KEYS[i]);
            if (value != null && value.length() > 0 && !".".equals(value)) increment(counts, REGION_KEYS[i].toLowerCase());
        }
        if (infoValue(info, "GENE") != null || infoValue(info, "GENE_ID") != null) increment(counts, "gene");
    }

    /**
     * 按首个 AF 值累加频率分组，保留既有解析和阈值比较规则。
     *
     * @param info 当前变异的 INFO 文本。
     * @param counts 等位频率分组容器。
     */
    private void updateAlleleFrequency(String info, Map<String, Long> counts) {
        String text = infoValue(info, "AF");
        if (text == null || text.length() == 0 || ".".equals(text)) {
            increment(counts, "missing");
            return;
        }
        double af;
        int comma = text.indexOf(',');
        try { af = Double.parseDouble(comma < 0 ? text : text.substring(0, comma)); }
        catch (NumberFormatException e) { increment(counts, "missing"); return; }
        if (af < 0.01) increment(counts, "<0.01");
        else if (af < 0.05) increment(counts, "0.01-0.05");
        else if (af < 0.5) increment(counts, "0.05-0.5");
        else increment(counts, ">=0.5");
    }

    /**
     * 按样本首个冒号前是否含字符 1 或 2 统计携带者，并累加既有分组。
     *
     * @param fields 当前 VCF 记录的制表符分隔列。
     * @param counts 携带者分组容器。
     */
    private void updateCarrierCount(String[] fields, Map<String, Long> counts) {
        if (fields.length < 10) { increment(counts, "unknown"); return; }
        int carriers = 0;
        for (int i = 9; i < fields.length; i++) {
            String sample = fields[i];
            int colon = sample.indexOf(':');
            String gt = colon < 0 ? sample : sample.substring(0, colon);
            if (gt.contains("1") || gt.contains("2")) carriers++;
        }
        if (carriers == 0) increment(counts, "0");
        else if (carriers == 1) increment(counts, "1");
        else if (carriers < 5) increment(counts, "2-4");
        else increment(counts, ">=5");
    }

    /**
     * 从符号 ALT 或 ALT 长度推断既有的摘要类型。
     *
     * @param alt 替代等位基因文本。
     * @return 推断的类型，无可用信息时为 {@code UNKNOWN}。
     */
    private String inferType(String alt) {
        if (alt == null) return "UNKNOWN";
        if (alt.startsWith("<") && alt.endsWith(">")) return alt.substring(1, alt.length() - 1).toUpperCase();
        return alt.length() > 1 ? "INS" : "UNKNOWN";
    }

    /**
     * 按现有长度阈值选择分组标签。
     *
     * @param length 闭区间计算得到的变异长度。
     * @return 对应的长度分组。
     */
    private String lengthBin(long length) {
        if (length < 50) return "<50";
        if (length < 100) return "50-99";
        if (length < 500) return "100-499";
        if (length < 1000) return "500-999";
        if (length < 10000) return "1k-9.9k";
        if (length < 100000) return "10k-99.9k";
        return ">=100k";
    }

    /**
     * 按文件名后缀判断是否使用 VCF 摘要扫描。
     *
     * @param path 输入文件路径。
     * @return 文件名属于支持的 VCF 或 BGZ 后缀时为 {@code true}。
     */
    private boolean isVcf(Path path) {
        String name = path.getFileName().toString().toLowerCase();
        return name.endsWith(".vcf") || name.endsWith(".vcf.gz") || name.endsWith(".vcf.bgz") || name.endsWith(".bgz");
    }

    /**
     * 从分号字段边界查找首个完整键，仅为命中值创建子串。
     * 保留大小写、空值和重复键的原始语义，不拆分无关字段。
     *
     * @param info 当前变异的 INFO 文本。
     * @param key 内部固定使用的不含等号和分号的键。
     * @return 首个匹配字段的值，缺失时返回 {@code null}。
     */
    private String infoValue(String info, String key) {
        int offset = 0;
        while (offset < info.length()) {
            int end = info.indexOf(';', offset);
            if (end < 0) end = info.length();
            int equals = offset + key.length();
            if (equals < end && info.startsWith(key, offset) && info.charAt(equals) == '=') {
                return info.substring(equals + 1, end);
            }
            offset = end + 1;
        }
        return null;
    }

    /**
     * 读取 INFO 整数字段，缺失或无法解析时使用给定默认值。
     *
     * @param info 当前变异的 INFO 文本。
     * @param key 要读取的内部字段键。
     * @param fallback 缺失或非法整数的默认值。
     * @return 字段整数或默认值。
     */
    private long infoLong(String info, String key, long fallback) {
        String value = infoValue(info, key);
        return value == null ? fallback : parseLong(value, fallback);
    }

    /**
     * 解析长整数，格式非法时返回默认值。
     *
     * @param value 待解析的整数文本。
     * @param fallback 解析失败时的默认值。
     * @return 解析结果或默认值。
     */
    private long parseLong(String value, long fallback) {
        try { return Long.parseLong(value); }
        catch (NumberFormatException e) { return fallback; }
    }

    /**
     * 将指定分类的计数增加一次。
     *
     * @param map 本次汇总的分类计数表。
     * @param key 要累加的分类。
     */
    private void increment(Map<String, Long> map, String key) {
        Long value = map.get(key);
        map.put(key, value == null ? 1L : value + 1L);
    }

    /** 单次摘要调用持有的累加器，各 Map 按分类首次出现的顺序迭代。 */
    private static final class SummaryAccumulator {
        /** 已处理的有效变异数。 */
        long totalVariants;
        /** 有效变异的闭区间长度总和。 */
        long totalLength;
        /** 各 SV 类型的变异数。 */
        final Map<String, Long> svTypeCounts = new LinkedHashMap<>();
        /** 各染色体的变异数。 */
        final Map<String, Long> chromosomeCounts = new LinkedHashMap<>();
        /** 各长度分组的变异数。 */
        final Map<String, Long> lengthBins = new LinkedHashMap<>();
        /** 各基因区域标签的出现次数。 */
        final Map<String, Long> regionCounts = new LinkedHashMap<>();
        /** 各原始 FILTER 标签的变异数。 */
        final Map<String, Long> filterCounts = new LinkedHashMap<>();
        /** 质量值存在或缺失的变异数。 */
        final Map<String, Long> qualityCounts = new LinkedHashMap<>();
        /** 各等位频率分组的变异数。 */
        final Map<String, Long> afBins = new LinkedHashMap<>();
        /** 各携带者分组的变异数。 */
        final Map<String, Long> carrierBins = new LinkedHashMap<>();
    }
}
