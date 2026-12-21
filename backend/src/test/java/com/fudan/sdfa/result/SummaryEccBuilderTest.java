package com.fudan.sdfa.result;

import com.fudan.sdfa.dto.SvSummaryResponse;
import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

public class SummaryEccBuilderTest {

    @Test
    public void indexedSummaryPreservesPublishedStatisticsAndSeparatesUnassessedFilters() throws Exception {
        Path directory = Files.createTempDirectory("svlink-summary-metadata");
        try (var db = java.sql.DriverManager.getConnection("jdbc:sqlite:" + directory.resolve("results.sqlite"));
             var statement = db.createStatement()) {
            statement.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,json TEXT)");
            statement.execute("INSERT INTO metadata VALUES('overview','{\"variantCount\":5,\"totalLength\":500,\"meanLength\":100,\"passCount\":0,\"filterCounts\":{\"PASS\":1,\".\":1,\"MISSING\":1,\"q10\":1,\"q10;LowQual\":1},\"lengthBins\":{\"50-999 bp\":5},\"alleleFrequencyBins\":{\"Missing\":5},\"carrierBins\":{\"Not calculable\":5},\"geneCount\":2}')");
        }
        var summary = new SummaryEccReader().readTask(directory);
        assertEquals(5, summary.getTotalVariants());
        assertEquals(1, summary.getPassCount());
        assertEquals(2, summary.getFilteredCount());
        assertEquals(2, summary.getUnassessedFilterCount());
        assertEquals(5L, summary.getLengthBins().get("50-999 bp"));
        assertEquals(5L, summary.getAlleleFrequencyBins().get("Missing"));
        assertEquals(5L, summary.getCarrierBins().get("Not calculable"));
    }

    @Test
    public void missingVcfFilterIsNotPassOrFailed() throws Exception {
        Path directory = Files.createTempDirectory("svlink-filter-summary");
        Path vcf = directory.resolve("input.vcf");
        Files.writeString(vcf, "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
                + "1\t100\ta\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200\n"
                + "1\t300\tb\tN\t<DEL>\t.\t.\tSVTYPE=DEL;END=400\n"
                + "1\t500\tc\tN\t<DEL>\t.\tq10;LowQual\tSVTYPE=DEL;END=600\n");
        new SummaryEccBuilder().buildIfVcf(List.of(vcf.toString()), directory.resolve("summary.ecc"));
        var summary = new SummaryEccReader().readTask(directory);
        assertEquals(1, summary.getPassCount());
        assertEquals(1, summary.getFilteredCount());
        assertEquals(1, summary.getUnassessedFilterCount());
    }

    @Test
    public void annotationSummaryUsesPublishedVariantIndexWithoutLegacySummaryFile() throws Exception {
        Path directory = Files.createTempDirectory("svlink-index-summary-test");
        try (var db = java.sql.DriverManager.getConnection("jdbc:sqlite:" + directory.resolve("results.sqlite"));
             var statement = db.createStatement()) {
            statement.execute("CREATE TABLE variants(ordinal INTEGER,chrom TEXT,type TEXT,length INTEGER)");
            statement.execute("INSERT INTO variants VALUES(1,'chr1','DEL',101)");
        }
        var summary = new SummaryEccReader().readTask(directory);
        assertEquals(1, summary.getTotalVariants());
        assertEquals(101, summary.getTotalLength());
        assertEquals(1L, summary.getSvTypeCounts().get("DEL"));
        assertEquals(1L, summary.getChromosomeCounts().get("chr1"));
        assertEquals(1, summary.getUnassessedFilterCount());
    }

    @Test public void historicalIndexWithoutOverviewUsesSavedVariantStatistics() throws Exception {
        Path directory = Files.createTempDirectory("svlink-old-index");
        try(var db=java.sql.DriverManager.getConnection("jdbc:sqlite:"+directory.resolve("results.sqlite"));
            var q=db.createStatement()) {
            q.execute("CREATE TABLE variants(ordinal INTEGER,chrom TEXT,type TEXT,length INTEGER,json TEXT)");
            q.execute("INSERT INTO variants VALUES(1,'1','DEL',100,'{\"filter\":\"PASS\",\"quality\":\"60\",\"af\":0}')");
            q.execute("INSERT INTO variants VALUES(2,'1','DEL',100,'{\"filter\":\".\",\"quality\":null,\"af\":\"NaN\"}')");
        }
        var summary=new SummaryEccReader().readTask(directory);
        assertEquals(1,summary.getPassCount());assertEquals(1,summary.getUnassessedFilterCount());
        assertEquals(1L,summary.getQualityCounts().get("PRESENT"));assertEquals(1L,summary.getQualityCounts().get("MISSING"));
        assertEquals(1L,summary.getAlleleFrequencyBins().get("<1%"));assertEquals(1L,summary.getAlleleFrequencyBins().get("Invalid/unavailable"));
    }

    @Test
    public void buildsSummaryEccFromVcfWithoutLoadingAllRecords() throws Exception {
        Path directory = Files.createTempDirectory("sdfa-summary-test");
        Path vcf = directory.resolve("input.vcf");
        List<String> lines = new ArrayList<>();
        lines.add("##fileformat=VCFv4.2");
        lines.add("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2");
        lines.add("chr1\t100\tSV1\tN\t<DEL>\t60\tPASS\tSVTYPE=DEL;END=199;AF=0.01;GENE=GENE1;EXON=1\tGT\t0/1\t0/0");
        lines.add("chr2\t200\tSV2\tN\t<DUP>\t20\tLowQual\tSVTYPE=DUP;END=1299;AF=0.5;GENE=GENE2;INTRON=1;UTR5=1\tGT\t1/1\t0/1");
        Files.write(vcf, lines, StandardCharsets.UTF_8);
        Path ecc = directory.resolve("summary.ecc");

        new SummaryEccBuilder().buildIfVcf(java.util.Collections.singletonList(vcf.toString()), ecc);
        SvSummaryResponse summary = new SummaryEccReader().read(ecc);

        assertEquals(2L, summary.getTotalVariants());
        assertEquals(1L, summary.getSvTypeCounts().get("DEL"));
        assertEquals(1L, summary.getSvTypeCounts().get("DUP"));
        assertEquals(1L, summary.getChromosomeCounts().get("chr1"));
        assertEquals(1L, summary.getGeneRegionCounts().get("exon"));
        assertEquals(1L, summary.getGeneRegionCounts().get("intron"));
        assertTrue(summary.getLengthBins().containsKey("100-499"));
        assertTrue(summary.getAlleleFrequencyBins().containsKey("0.01-0.05"));
    }
}
