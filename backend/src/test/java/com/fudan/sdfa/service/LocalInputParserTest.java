package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.BufferedWriter;
import java.io.StringWriter;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.*;

class LocalInputParserTest {
    @TempDir Path root;

    @Test void keepsSeparateBreakendIdentitiesWhenPositionsCoincideOrSortInReverse() throws Exception {
        var mapper = new ObjectMapper();
        var schema = mapper.readTree("{\"contigs\":{\"chr1\":1000},\"aliases\":{\"1\":\"chr1\"}}");
        Path input = Files.writeString(root.resolve("breakends.vcf"),
            "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
            + "chr1\t100\tcoincident\tN\tN[chr1:100[\t.\tPASS\tSVTYPE=BND\n"
            + "1\t200\treverse\tN\tN[chr1:100[\t.\tPASS\t.\n");
        var text = new StringWriter();
        try (var parser = new LocalInputParser(mapper, Path.of("libs"));
             var writer = new BufferedWriter(text)) {
            var result = parser.read(input, "GRCh38", schema, null, null, writer);
            assertEquals(4, result.events().size());
            assertEquals("local", result.events().get(0).subEvent());
            assertEquals("remote", result.events().get(1).subEvent());
            for (var event : result.events().subList(2, 4)) {
                assertEquals(event.start() == 200 ? "local" : "remote", event.subEvent());
            }
        }
        var reverse = mapper.readTree(text.toString().split("\\R")[1]);
        assertEquals("BND", reverse.path("type").asText());
        assertEquals(200, reverse.path("end").asInt());
    }

    @Test void missingOptionalInfoValuesPreserveMissingFrequencyAndUseIntervalLength() throws Exception {
        var mapper = new ObjectMapper();
        var schema = mapper.readTree("{\"contigs\":{\"chr1\":1000000},\"aliases\":{\"1\":\"chr1\"}}");
        for (String suffix : new String[]{";AF=.", ";SVLEN=.", ";AF=.;SVLEN=."}) {
            Path input = Files.writeString(root.resolve("input.vcf"),
                "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
                + "chr1\t100\tsv1\tN\t<DEL>\t.\t.\tSVTYPE=DEL;END=200" + suffix + "\n");
            var text = new StringWriter();
            try (var parser = new LocalInputParser(mapper, Path.of("libs"));
                 var writer = new BufferedWriter(text)) {
                var result = parser.read(input, "GRCh38", schema, null, null, writer);
                assertEquals(1, result.records());
                assertEquals(200, result.events().get(0).end());
            }
            var variant = mapper.readTree(text.toString());
            assertTrue(variant.path("af").isNull());
            assertEquals(101, variant.path("length").asLong());
            assertEquals("reference_interval_span", variant.path("lengthSource").asText());
            assertEquals(".", variant.path("filter").asText());
        }
    }
}
