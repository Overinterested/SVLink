package com.fudan.sdfa.result;

import com.fudan.sdfa.dto.SvSummaryResponse;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.sysu.pmglab.ecc.ECCInputOption;
import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/** 从已发布的 SQLite 任务索引或当前格式的 ECC 摘要读取统计。 */
@Component
public class SummaryEccReader {

    /**
     * 优先读取任务的已发布 SQLite 概览；没有索引文件时读取 ECC 摘要。
     *
     * @param directory 任务输出目录。
     * @return 本任务的变异统计。
     * @throws IOException 索引、概览或 ECC 摘要读取失败。
     */
    public SvSummaryResponse readTask(Path directory) throws IOException {
        Path database = directory.resolve("results.sqlite");
        if (!Files.isRegularFile(database)) return read(directory.resolve("summary.ecc"));
        SvSummaryResponse result = new SvSummaryResponse();
        try (var connection = java.sql.DriverManager.getConnection("jdbc:sqlite:file:" + database.toAbsolutePath() + "?mode=ro");
             var statement = connection.createStatement()) {
            // 已发布元数据与概览接口、HTML 报告使用相同的结果快照。
            try (var tables = statement.executeQuery("SELECT 1 FROM sqlite_master WHERE type='table' AND name='metadata'")) {
                if (tables.next()) {
                    try (var query = connection.createStatement();
                         var metadata = query.executeQuery("SELECT json FROM metadata WHERE key='overview'")) {
                        if (metadata.next()) {
                            ObjectMapper mapper = new ObjectMapper().disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES);
                            var overview = mapper.readTree(metadata.getString(1));
                            result = mapper.treeToValue(overview, SvSummaryResponse.class);
                            result.setTotalVariants(overview.path("variantCount").asLong());
                            if (!overview.has("qualityCounts")) supplementQuality(connection, result);
                            summarizeFilters(result);
                            return result;
                        }
                    }
                }
            }
            boolean hasJson = hasColumn(connection, "json");
            ObjectMapper mapper = new ObjectMapper();
            try (var rows = statement.executeQuery("SELECT chrom,type,length" + (hasJson ? ",json" : "") + " FROM variants ORDER BY ordinal")) {
            while (rows.next()) {
                long length = rows.getLong("length");
                result.setTotalVariants(result.getTotalVariants() + 1);
                result.setTotalLength(result.getTotalLength() + length);
                result.getSvTypeCounts().merge(rows.getString("type"), 1L, Long::sum);
                result.getChromosomeCounts().merge(rows.getString("chrom"), 1L, Long::sum);
                String bin = length < 50 ? "<50" : length < 100 ? "50-99" : length < 500 ? "100-499"
                        : length < 1000 ? "500-999" : length < 10000 ? "1k-9.9k" : length < 100000 ? "10k-99.9k" : ">=100k";
                result.getLengthBins().merge(bin, 1L, Long::sum);
                var value = hasJson ? mapper.readTree(rows.getString("json")) : mapper.createObjectNode();
                result.getFilterCounts().merge(FilterStatus.label(value.path("filter").asText(null)), 1L, Long::sum);
                result.getQualityCounts().merge(qualityPresent(value.path("quality").asText(null)) ? "PRESENT" : "MISSING", 1L, Long::sum);
                String afText = value.path("af").asText(null);
                String bucket = "Missing";
                if (afText != null && !afText.isBlank() && !".".equals(afText)) {
                    try {
                        double af = Double.parseDouble(afText);
                        bucket = !Double.isFinite(af) || af < 0 || af > 1 ? "Invalid/unavailable"
                                : af < .01 ? "<1%" : af < .05 ? "1-5%" : af < .5 ? "5-50%" : ">=50%";
                    } catch (NumberFormatException e) { bucket = "Invalid/unavailable"; }
                }
                result.getAlleleFrequencyBins().merge(bucket, 1L, Long::sum);
            }
            }
        } catch (java.sql.SQLException e) {
            throw new IOException("Unable to read indexed task summary", e);
        }
        if (result.getTotalVariants() > 0) result.setMeanLength(result.getTotalLength() / (double) result.getTotalVariants());
        result.getCarrierBins().put("Not calculable", result.getTotalVariants());
        summarizeFilters(result);
        return result;
    }

    /**
     * 检查变异表是否包含指定列。
     *
     * @param connection 当前任务索引连接。
     * @param name 要检查的列名。
     * @return 存在该列时为 {@code true}。
     * @throws java.sql.SQLException 表结构查询失败。
     */
    private boolean hasColumn(java.sql.Connection connection, String name) throws java.sql.SQLException {
        try (var query = connection.createStatement(); var columns = query.executeQuery("PRAGMA table_info(variants)")) {
            while (columns.next()) if (name.equals(columns.getString("name"))) return true;
        }
        return false;
    }

    /**
     * 判断质量值是否存在。
     *
     * @param value 原始质量文本。
     * @return 文本非空白且不是点时为 {@code true}。
     */
    private boolean qualityPresent(String value) { return value != null && !value.isBlank() && !".".equals(value); }

    /**
     * 从变异 JSON 的质量字段补全已发布概览缺失的质量统计。
     *
     * @param connection 当前任务索引连接。
     * @param result 需要补全的结果。
     * @throws java.sql.SQLException 质量分组查询失败。
     */
    private void supplementQuality(java.sql.Connection connection, SvSummaryResponse result) throws java.sql.SQLException {
        if (!hasColumn(connection, "json")) return;
        try (var query = connection.createStatement(); var rows = query.executeQuery(
                "SELECT json_extract(json,'$.quality') AS quality,count(*) AS n FROM variants GROUP BY quality")) {
            while (rows.next()) result.getQualityCounts().merge(qualityPresent(rows.getString("quality")) ? "PRESENT" : "MISSING", rows.getLong("n"), Long::sum);
        }
    }

    /**
     * 读取 {@link SummaryEccBuilder} 写出的摘要，仅解码四个统计必需列。
     * 记录的索引按投影顺序为维度、类别、计数和分母；计数列直接按 int64 取值。
     *
     * @param path ECC 文件路径，为 {@code null} 或非普通文件时返回空统计。
     * @return 保留记录分类顺序的摘要统计。
     * @throws IOException ECC 文件读取失败。
     */
    public SvSummaryResponse read(Path path) throws IOException {
        SvSummaryResponse result = new SvSummaryResponse();
        if (path == null || !Files.isRegularFile(path)) return result;
        ECCReader reader = new ECCInputOption(path.toFile(), false)
                .addFields("dimension", "category", "count", "denominator").instance();
        BoxRecord record = reader.getRecord();
        try {
            while (reader.read(record)) {
                String dimension = record.get(0);
                String category = record.get(1);
                long count = record.get(2);
                long denominator = record.get(3);
                if ("count".equals(dimension)) {
                    result.getSvTypeCounts().put(category, count);
                    result.setTotalVariants(denominator);
                } else if ("chromosome".equals(dimension)) {
                    result.getChromosomeCounts().put(category, count);
                } else if ("length_bin".equals(dimension)) {
                    result.getLengthBins().put(category, count);
                } else if ("gene_region".equals(dimension)) {
                    result.getGeneRegionCounts().put(category, count);
                } else if ("filter".equals(dimension)) {
                    result.getFilterCounts().put(category, count);
                } else if ("quality".equals(dimension)) {
                    result.getQualityCounts().put(category, count);
                } else if ("allele_frequency".equals(dimension)) {
                    result.getAlleleFrequencyBins().put(category, count);
                } else if ("carrier_count".equals(dimension)) {
                    result.getCarrierBins().put(category, count);
                } else if ("global".equals(dimension) && "total_length".equals(category)) {
                    result.setTotalLength(count);
                    result.setTotalVariants(denominator);
                }
            }
        } finally {
            reader.close();
        }
        if (result.getTotalVariants() > 0) {
            result.setMeanLength(result.getTotalLength() / (double) result.getTotalVariants());
        }
        summarizeFilters(result);
        return result;
    }

    /**
     * 按原始 FILTER 计数重新计算通过、失败和未评估数量。
     *
     * @param result 需要更新筛选统计的结果。
     */
    private void summarizeFilters(SvSummaryResponse result) {
        long pass = 0, failed = 0, unassessed = 0;
        for (var item : result.getFilterCounts().entrySet()) {
            if (FilterStatus.passed(item.getKey())) pass += item.getValue();
            else if (FilterStatus.unassessed(item.getKey())) unassessed += item.getValue();
            else failed += item.getValue();
        }
        result.setPassCount(pass);
        result.setFilteredCount(failed);
        result.setUnassessedFilterCount(unassessed);
    }
}
