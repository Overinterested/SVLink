package com.fudan.sdfa.result;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.sysu.pmglab.ecc.ECCOutputOption;
import edu.sysu.pmglab.ecc.ECCWriter;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.zip.GZIPOutputStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

/** 验证摘要链路的字段边界、压缩输入和 ECC 类型契约。 */
class SummaryPipelineTest {

    /** 由 JUnit 管理并在测试后清理的输入与输出目录。 */
    @TempDir
    Path directory;

    /**
     * 比较 INFO 查询与原始分割语义，覆盖重复键、空值、相似键和 Unicode。
     *
     * @throws Exception 反射访问或调用被测方法失败。
     */
    @Test
    void infoLookupPreservesSplitSemantics() throws Exception {
        SummaryEccBuilder builder = new SummaryEccBuilder();
        Method lookup = SummaryEccBuilder.class.getDeclaredMethod("infoValue", String.class, String.class);
        lookup.setAccessible(true);
        String[] keys = {"END", "SVTYPE", "AF", "GENE", "GENE_ID", "EXON", "INTRON", "UTR5", "UTR3", "PROMOTER", "INTERGENIC"};
        String[] fields = {"", ".", "AF", "AF=", "AF=0.01", "AF=0.5,0.9", "XAF=1", "NOTE=AF=0.9",
                "af=0.2", " AF=0.1", "AF_POPMAX=1", "NOTE=a=b", "NOTE=AF=0.8,END=999",
                "END=200", "END=", "SVTYPE=DEL", "SVTYPE=", "GENE_ID=基因甲", "GENE=", "EXON=1",
                "INTRON=.", "UTR5=1", "UTR3=0", "PROMOTER=", "INTERGENIC=1", "NOTE=🙂=END=1"};
        Random random = new Random(20261130L);
        for (int i = 0; i < 2000; i++) {
            StringBuilder info = new StringBuilder();
            int count = random.nextInt(20);
            for (int j = 0; j < count; j++) {
                if (j > 0) info.append(';');
                info.append(fields[random.nextInt(fields.length)]);
            }
            String text = info.toString();
            for (String key : keys) {
                assertEquals(splitValue(text, key), lookup.invoke(builder, text, key), text + " / " + key);
            }
        }
    }

    /**
     * 验证 AF 首值保留阈值、空白、非有限数和非法首值的原有分组。
     *
     * @throws Exception 反射访问或调用被测方法失败。
     */
    @Test
    void alleleFrequencyPreservesExistingNumericRules() throws Exception {
        Method update = SummaryEccBuilder.class.getDeclaredMethod("updateAlleleFrequency", String.class, Map.class);
        update.setAccessible(true);
        SummaryEccBuilder builder = new SummaryEccBuilder();
        String[] values = {"", ".", ",0.2", ".,0.2", "bad,0.2", "0.009,9", "0.01,garbage", "0.049,9",
                "0.05,9", "0.499,9", "0.5,", "NaN", "Infinity", "-Infinity", "-0.1", "1.5", " 0.01 "};
        String[] expected = {"missing", "missing", "missing", "missing", "missing", "<0.01", "0.01-0.05", "0.01-0.05",
                "0.05-0.5", "0.05-0.5", ">=0.5", ">=0.5", ">=0.5", "<0.01", "<0.01", ">=0.5", "0.01-0.05"};
        for (int i = 0; i < values.length; i++) {
            Map<String, Long> counts = new LinkedHashMap<>();
            update.invoke(builder, "AF=" + values[i] + ";AF=0.9", counts);
            assertEquals(Map.of(expected[i], 1L), counts, values[i]);
        }
    }

    /**
     * 验证没有有效输入时不创建摘要，多个输入仍按顺序累加。
     *
     * @throws Exception 测试输入或摘要文件读写失败。
     */
    @Test
    void emptyInputsAndMultipleFilesPreservePublicationRules() throws Exception {
        SummaryEccBuilder builder = new SummaryEccBuilder();
        Path output = directory.resolve("empty.ecc");
        builder.buildIfVcf(null, output);
        builder.buildIfVcf(List.of(), output);
        Path empty = directory.resolve("empty.vcf");
        Files.writeString(empty, "##fileformat=VCFv4.2\ninvalid\n");
        builder.buildIfVcf(List.of(empty.toString()), output);
        assertFalse(Files.exists(output));
        assertEquals(0, new SummaryEccReader().read(output).getTotalVariants());
        assertEquals(0, new SummaryEccReader().read(null).getTotalVariants());
        Path input = directory.resolve("multiple.vcf");
        Files.writeString(input, "chr1\t100\ta\tN\t<DEL>\t.\tPASS\tEND=199\n");
        builder.buildIfVcf(List.of(input.toString(), empty.toString(), input.toString()), output);
        var result = new SummaryEccReader().read(output);
        assertEquals(2, result.getTotalVariants());
        assertEquals(200, result.getTotalLength());
        assertEquals(2L, result.getSvTypeCounts().get("DEL"));
    }

    /**
     * 验证边界字段和 AF 首值在普通 VCF 与 GZIP VCF 中产生相同完整摘要。
     *
     * @throws Exception 测试输入、摘要或预期 JSON 读写失败。
     */
    @Test
    void summaryPreservesInfoBoundariesAndFirstAlleleFrequency() throws Exception {
        String text = "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
                + "chr1\t100\ta\tN\t<DEL>\t60\tPASS\tNOTE=END=900;XEND=700;END=199;END=499;SVTYPE=DEL;SVTYPE=DUP;XAF=0.9;AF=0.01,0.9;GENE_ID=基因甲;EXON=1\n"
                + "chr2\t200\tb\tN\t<DUP>\t.\t.\t;;END=249;SVTYPE=;SVTYPE=INV;AF=,0.9;AF=0.5;GENE=;INTRON=.;UTR5=1;;\n"
                + "chr2\t300\tc\tN\t<INV>\t.\tq10\tEND=299;SVTYPE=INV;AF=0.5,;INTERGENIC=1\n";
        Path plain = directory.resolve("input.vcf");
        Path compressed = directory.resolve("input.vcf.gz");
        Files.writeString(plain, text);
        try (GZIPOutputStream output = new GZIPOutputStream(Files.newOutputStream(compressed))) {
            output.write(text.getBytes(StandardCharsets.UTF_8));
        }
        ObjectMapper mapper = new ObjectMapper();
        var expected = mapper.readTree("""
                {"totalVariants":3,"totalLength":151,"meanLength":50.333333333333336,
                 "passCount":1,"filteredCount":1,"unassessedFilterCount":1,
                 "svTypeCounts":{"DEL":1,"DUP":1,"INV":1},"chromosomeCounts":{"chr1":1,"chr2":2},
                 "lengthBins":{"100-499":1,"50-99":1,"<50":1},
                 "geneRegionCounts":{"exon":1,"gene":2,"utr5":1,"intergenic":1},
                 "filterCounts":{"PASS":1,".":1,"q10":1},"qualityCounts":{"PRESENT":1,"MISSING":2},
                 "alleleFrequencyBins":{"0.01-0.05":1,"missing":1,">=0.5":1},"carrierBins":{"unknown":3}}
                """);
        SummaryEccBuilder builder = new SummaryEccBuilder();
        for (Path input : List.of(plain, compressed)) {
            Path output = directory.resolve(input.getFileName() + ".ecc");
            builder.buildIfVcf(List.of(input.toString()), output);
            assertEquals(expected, mapper.readTree(mapper.writeValueAsString(new SummaryEccReader().read(output))));
        }
    }

    /**
     * 验证读取使用精确 {@code int64} 而非浮点值，并保留 Unicode 类别和筛选状态。
     *
     * @throws Exception 测试 ECC 文件读写失败。
     */
    @Test
    void eccSummaryPreservesExactCountsAndCategories() throws Exception {
        Path output = directory.resolve("typed.ecc");
        long count = 9_007_199_254_740_993L;
        ECCOutputOption option = new ECCOutputOption(output.toFile())
                .addField("metric", FieldType.string).addField("dimension", FieldType.string)
                .addField("category", FieldType.string).addField("value", FieldType.float64)
                .addField("count", FieldType.int64).addField("denominator", FieldType.int64);
        try (ECCWriter writer = option.instance()) {
            BoxRecord record = writer.getRecord();
            record.set(0, "unused metric");
            record.set(1, "count");
            record.set(2, "类别甲");
            record.set(3, -1.0);
            record.set(4, count);
            record.set(5, count + 1);
            writer.write(record);
            record.set(1, "chromosome");
            record.set(2, "chr2");
            writer.write(record);
            record.set(2, "chr1");
            writer.write(record);
            record.set(1, "global");
            record.set(2, "total_length");
            writer.write(record);
            record.set(1, "filter");
            record.set(2, ".");
            writer.write(record);
        }
        var result = new SummaryEccReader().read(output);
        assertEquals(count + 1, result.getTotalVariants());
        assertEquals(count, result.getTotalLength());
        assertEquals(count, result.getSvTypeCounts().get("类别甲"));
        assertEquals(count, result.getUnassessedFilterCount());
        assertEquals(List.of("chr2", "chr1"), List.copyOf(result.getChromosomeCounts().keySet()));
        assertEquals(count / (double) (count + 1), result.getMeanLength());
    }

    /**
     * 按优化前的分割规则取得首个键值，作为差分预期。
     *
     * @param info 分号分隔的 INFO 文本。
     * @param key 不含等号的查询键。
     * @return 首个匹配值，缺失时返回 {@code null}。
     */
    private String splitValue(String info, String key) {
        String prefix = key + "=";
        for (String field : info.split(";", -1)) {
            if (field.startsWith(prefix)) return field.substring(prefix.length());
        }
        return null;
    }
}
