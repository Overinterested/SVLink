package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.file.*;
import java.util.Map;
import java.util.zip.GZIPInputStream;
import static org.junit.jupiter.api.Assertions.*;

class DbnsfpInputNormalizerTest {
    @TempDir Path directory;
    final ObjectMapper mapper=new ObjectMapper();

    @Test void grch37OnlyTaskUsesTheRequestedChromosomeLengths() throws Exception {
        Path input = directory.resolve("grch37.bed");
        Files.writeString(input, "chr1\t249250619\t249250621\tgrch37-tail\n");
        Path result = DbnsfpInputNormalizer.ensure(mapper, input, directory.resolve("grch37"),
                Path.of("libs"), Map.of("assembly", "GRCh37"));
        try (var lines = new BufferedReader(new InputStreamReader(new GZIPInputStream(Files.newInputStream(result))))) {
            var record = mapper.readTree(lines.readLine());
            assertEquals("GRCh37", record.path("assembly").asText());
            assertEquals(249250621, record.path("subEvents").get(0).path("end").asInt());
        }
        assertThrows(java.io.IOException.class, () -> DbnsfpInputNormalizer.ensure(
                mapper, input, directory.resolve("grch38"), Path.of("libs"), Map.of("assembly", "GRCh38")));
    }

    @Test void explicitBedTypeColumnKeepsInsertionPointAndUnknownBedTypeStaysUnknown() throws Exception {
        Path input=directory.resolve("sites.bed");
        Files.writeString(input,"chr1\t99\t200\tins\t800\t+\tINS\nchrM\t0\t2\tdel\t900\t+\tDEL\n");
        Path result=DbnsfpInputNormalizer.ensure(mapper,input,directory.resolve("typed"),Path.of("libs"),Map.of("bed_type_column",6));
        try(var lines=new BufferedReader(new InputStreamReader(new GZIPInputStream(Files.newInputStream(result))))){
            var ins=mapper.readTree(lines.readLine());var event=ins.path("subEvents").get(0);
            assertEquals("v000000001",ins.path("variantKey").asText());
            assertEquals(1,ins.path("inputSchemaVersion").asInt());
            assertTrue(ins.get("format").isNull());assertTrue(ins.get("genotypes").isNull());
            assertTrue(ins.get("quality").isNull());
            assertEquals("INS",ins.path("type").asText());assertEquals("INS",event.path("type").asText());
            assertEquals("1",event.path("chrom").asText());assertEquals(100,event.path("start").asInt());assertEquals(100,event.path("end").asInt());
            var del=mapper.readTree(lines.readLine()).path("subEvents").get(0);
            assertEquals("MT",del.path("chrom").asText());assertEquals(1,del.path("start").asInt());assertEquals(2,del.path("end").asInt());
        }
        Path unknown=DbnsfpInputNormalizer.ensure(mapper,input,directory.resolve("untyped"),Path.of("libs"),Map.of());
        try(var lines=new BufferedReader(new InputStreamReader(new GZIPInputStream(Files.newInputStream(unknown))))){
            var event=mapper.readTree(lines.readLine()).path("subEvents").get(0);
            assertEquals("UNKNOWN",event.path("type").asText());assertEquals(200,event.path("end").asInt());
        }
    }
    @Test void malformedOrUnsupportedInputNeverPublishesNormalizedSnapshot() throws Exception {
        Path input=directory.resolve("sites.bed"),output=directory.resolve("bad");
        Files.writeString(input,"chrUn\t0\t10\tx\n");
        assertThrows(Exception.class,()->DbnsfpInputNormalizer.ensure(mapper,input,output,Path.of("libs"),Map.of()));
        assertFalse(Files.exists(output.resolve("input-variants.jsonl.gz")));
        try(var files=Files.list(output)){assertEquals(0,files.count());}
        assertThrows(Exception.class,()->DbnsfpInputNormalizer.ensure(mapper,input,output,Path.of("libs"),Map.of("bed_type_column",-1)));
    }
    @Test void breakendNormalizationRetainsBothIndependentQueryEndpoints() throws Exception {
        Path input=directory.resolve("breakend.vcf");
        Files.writeString(input,"##fileformat=VCFv4.2\n##source=CuteSV\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t2325086\tBND1\tN\t]chr15:64952886]N\t0\tPASS\tSVTYPE=BND\n");
        Path result=DbnsfpInputNormalizer.ensure(mapper,input,directory.resolve("breakend"),Path.of("libs"),Map.of("assembly","GRCh38"));
        try(var lines=new BufferedReader(new InputStreamReader(new GZIPInputStream(Files.newInputStream(result))))) {
            var record=mapper.readTree(lines.readLine());var events=record.path("subEvents");
            assertEquals("v000000001",record.path("variantKey").asText());assertEquals(2,events.size());
            assertEquals(2325086,record.path("start").asInt());assertEquals(2325086,record.path("end").asInt());
            assertEquals("local",events.get(0).path("subEvent").asText());assertEquals("1",events.get(0).path("chrom").asText());assertEquals(2325086,events.get(0).path("start").asInt());
            assertEquals("remote",events.get(1).path("subEvent").asText());assertEquals("15",events.get(1).path("chrom").asText());assertEquals(64952886,events.get(1).path("start").asInt());
        }
    }
}
