package com.fudan.sdfa.service;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.util.Map;
import java.util.Set;
import java.util.List;
import java.util.zip.GZIPInputStream;
import java.lang.reflect.Field;
import com.fasterxml.jackson.databind.ObjectMapper;

import static org.junit.jupiter.api.Assertions.*;

class TaskStreamExportServiceTest {
    @TempDir Path directory;

    @Test void rejectsFiltersThatWouldBeSilentlyIgnoredForThisExportKind() {
        var service = new TaskStreamExportService();
        assertThrows(IllegalArgumentException.class,
                () -> service.validateRequest("variants", Map.of("query", "var-1"), Set.of("id")));
        assertThrows(IllegalArgumentException.class,
                () -> service.validateRequest("references", Map.of("query", "known-1", "variantKey", "v1", "resource", "gnomad_sv"), Set.of()));
        assertThrows(IllegalArgumentException.class,
                () -> service.validateRequest("associations", Map.of("resourceQuery", "known-1"), Set.of()));
        assertDoesNotThrow(() -> service.validateRequest("variants", Map.of("resourceQuery", "known-1"), Set.of("id")));
        assertDoesNotThrow(() -> service.validateRequest("associations", Map.of("query", "known-1"), Set.of()));
    }

    @Test void streamsLegacyRawSegdupWithEmptyExportMetadata() throws Exception {
        Path database=createDatabase();var mapper=new ObjectMapper();
        var source=mapper.readTree(getClass().getResourceAsStream("/reference-attributes/legacy-segdup-container.json"));
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            c.createStatement().execute("INSERT INTO resources VALUES('ucsc_segdup','{\"label\":\"UCSC genomicSuperDups\",\"exportAttributes\":[]}')");
            try(var insert=c.prepareStatement("INSERT INTO reference_records VALUES('sd1','ucsc_segdup','UCSC genomicSuperDups','chr10:10000',?)")) {
                insert.setString(1,source.toString());insert.executeUpdate();
            }
            c.createStatement().execute("INSERT INTO hits VALUES('v1','sd1','main',1,1,1,1,'calculated',1,1)");
        }
        var service=new TaskStreamExportService();setMapper(service);
        var columns=List.of(new TaskStreamExportService.AnnotationColumn("ucsc_segdup","otherStart"),
                new TaskStreamExportService.AnnotationColumn("ucsc_segdup","fracMatch"));
        assertDoesNotThrow(()->service.validateRequest(database,"variants",Map.of(),Set.of("id"),columns));
        var response=new ByteArrayOutputStream();
        service.stream(database,"variants",Map.of(),Set.of("id"),columns,response);
        assertEquals("id\tUCSC genomicSuperDups@otherStart\tUCSC genomicSuperDups@fracMatch\nvar-1\t10000\t0.979191\nvar-2\t.\t.\n",gunzip(response));
        response.reset();service.stream(database,"references",Map.of("variantKey","v1","resource","ucsc_segdup"),Set.of(),response);
        String exported=gunzip(response);
        assertTrue(exported.contains("UCSC genomicSuperDups@otherStart"));assertTrue(exported.contains("0.979191"));
        assertFalse(exported.contains("rawAttributes"));assertFalse(exported.contains("originalRecord"));assertFalse(exported.contains("sourceColumns"));
    }

    @Test
    void acceptsAllColumnsFromCurrentCatalogWhileBoundingRequestSize() {
        TaskStreamExportService service = new TaskStreamExportService();
        var columns = java.util.stream.IntStream.range(0, 1010)
                .mapToObj(i -> new TaskStreamExportService.AnnotationColumn("resource", "attribute" + i)).toList();
        assertDoesNotThrow(() -> service.validateRequest("variants", Map.of(), Set.of("id"), columns));
        var excessive = java.util.stream.IntStream.range(0, 10001)
                .mapToObj(i -> new TaskStreamExportService.AnnotationColumn("resource", "attribute" + i)).toList();
        assertThrows(IllegalArgumentException.class,
                () -> service.validateRequest("variants", Map.of(), Set.of("id"), excessive));
    }

    @Test
    void streamsAggregatedAttributesInSourceOrderWithMissingAndRepeatedValues() throws Exception {
        Path database = createDatabase();
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            c.createStatement().execute("UPDATE reference_records SET json='{\"sourceEccRow\":20,\"parsedAttributes\":{\"AF\":\"0.1\"}}' WHERE record_key='r1'");
            c.createStatement().execute("INSERT INTO reference_records VALUES('r3','gnomad_sv','gnomAD','known-3','{\"sourceEccRow\":10,\"parsedAttributes\":{\"AF\":\"0.3\"}}'),('r4','gnomad_sv','gnomAD','known-4','{\"sourceEccRow\":30}'),('r5','gnomad_sv','gnomAD','known-5','{\"sourceEccRow\":40,\"parsedAttributes\":{\"AF\":\"0.1\"}}'),('r6','gnomad_sv','gnomAD','known-6','{\"sourceEccRow\":50,\"parsedAttributes\":{\"AF\":\"0\"}}')");
            for (String key : List.of("r3", "r4", "r5", "r6")) c.createStatement().execute("INSERT INTO hits VALUES('v1','"+key+"','main',1,1,1,1,'calculated',1,1)");
        }
        TaskStreamExportService service = new TaskStreamExportService(); setMapper(service);
        ByteArrayOutputStream response = new ByteArrayOutputStream();
        service.stream(database,"variants",Map.of(),new java.util.LinkedHashSet<>(List.of("id","variantKey")),
                List.of(new TaskStreamExportService.AnnotationColumn("gnomad_sv","ID"), new TaskStreamExportService.AnnotationColumn("gnomad_sv","AF")),response);
        String[] lines = gunzip(response).stripTrailing().split("\n");
        assertEquals("id\tvariantKey\tgnomAD@ID\tgnomAD@AF",lines[0]);
        assertEquals("var-1\tv1\tknown-3,known-1,known-4,known-5,known-6\t0.3,0.1,.,0.1,0",lines[1]);
        assertEquals("var-2\tv2\t.\t.",lines[2]);
        assertFalse(Files.exists(directory.resolve("exports")));
    }

    @Test
    void customSeparatorEscapesEmbeddedValuesAndHonorsCombinedFilters() throws Exception {
        Path database = createDatabase();
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:"+database)) {
            c.createStatement().execute("CREATE TABLE genes(gene_id TEXT,json TEXT)");
            c.createStatement().execute("CREATE TABLE variant_genes(variant_key TEXT,gene_id TEXT)");
            c.createStatement().execute("INSERT INTO genes VALUES('ENSG1','{\"symbol\":\"ABC_1\"}')");
            c.createStatement().execute("INSERT INTO variant_genes VALUES('v1','ENSG1')");
            c.createStatement().execute("UPDATE reference_records SET json='{\"parsedAttributes\":{\"AF\":\"0.1|0.3\"}}' WHERE record_key='r1'");
            c.createStatement().execute("INSERT INTO variants VALUES('v3',3,'unannotated','1',600,700,'DEL',101,NULL)");
        }
        TaskStreamExportService service = new TaskStreamExportService();setMapper(service);
        ByteArrayOutputStream response = new ByteArrayOutputStream();
        service.streamAcquired(database,"variants",Map.of("gene","ABC_1","resource","gnomad_sv","resourceQuery","known-1","annotatedOnly","true"),
                new java.util.LinkedHashSet<>(List.of("id","genes")),List.of(new TaskStreamExportService.AnnotationColumn("gnomad_sv","AF")),"|",response);
        assertEquals("id\tgenes\tgnomAD@AF\nvar-1\tABC_1\t0.1\\|0.3\n",gunzip(response));
        response.reset();service.stream(database,"variants",Map.of("annotatedOnly","true"),Set.of(),response);
        assertEquals(3,gunzip(response).stripTrailing().split("\n").length);
    }

    @Test
    void resourceExportIncludesAllAttributesAndOnlyOneResourceAndSv() throws Exception {
        Path database=createDatabase();TaskStreamExportService service=new TaskStreamExportService();setMapper(service);
        ByteArrayOutputStream response=new ByteArrayOutputStream();
        service.stream(database,"references",Map.of("variantKey","v1","resource","gnomad_sv"),Set.of(),response);
        String[] lines=gunzip(response).stripTrailing().split("\n");
        assertEquals(2,lines.length,"repeated sub-event associations must not duplicate source records");
        assertFalse(lines[0].contains("referenceAttributes"));
        assertTrue(lines[0].contains("gnomAD@AF"));
        assertTrue(lines[1].contains("known-1"));assertFalse(lines[1].contains("parsedAttributes"));assertTrue(lines[1].contains("0.1"));
        assertFalse(lines[1].contains("gene-1"));
        response.reset();service.stream(database,"references",Map.of("variantKey","v2","resource","gnomad_sv"),Set.of(),response);
        assertEquals(1,gunzip(response).stripTrailing().split("\n").length);
        assertThrows(IllegalArgumentException.class,()->service.validateRequest("references",Map.of("resource","gnomad_sv"),Set.of()));
        assertThrows(IllegalArgumentException.class,()->service.validateRequest("references",Map.of("resource","gnomad_sv","variantKey","v1"),Set.of("recordId")));
        assertThrows(IllegalArgumentException.class,()->service.validateSeparator("\t"));
    }

    @Test
    void streamsExpandedSegdupAttributeFromLegacyCompleteMetadata() throws Exception {
        Path database = createDatabase();
        String original = "589 chr1 614573 626782 chr1:223888834 0 + chr1 223888834 223900984 12150 49 1000 N/A N/A N/A N/A align_both/0014/both0071908 12271 12 183 12088 11851 237 162 75 0.980394 0.979421 0.019867 0.0199042";
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            c.createStatement().execute("INSERT INTO resources VALUES('segdup','{\"label\":\"UCSC genomicSuperDups\",\"exportAttributes\":[\"originalRecord\",\"start\"]}')");
            try (var insert = c.prepareStatement("INSERT INTO reference_records VALUES('sd1','segdup','UCSC genomicSuperDups','sd1',?)")) {
                insert.setString(1, new ObjectMapper().writeValueAsString(Map.of("resourceId", "segdup", "parsedAttributes", Map.of("originalRecord", original))));
                insert.executeUpdate();
            }
            c.createStatement().execute("INSERT INTO hits VALUES('v1','sd1','main',1,1,1,1,'calculated',1,1)");
        }
        TaskStreamExportService service = new TaskStreamExportService(); setMapper(service);
        var columns = List.of(new TaskStreamExportService.AnnotationColumn("segdup", "otherStart"),
                new TaskStreamExportService.AnnotationColumn("segdup", "score"));
        assertDoesNotThrow(() -> service.validateRequest(database, "variants", Map.of(), Set.of("id"), columns));
        ByteArrayOutputStream response = new ByteArrayOutputStream();
        service.stream(database, "variants", Map.of(), Set.of("id"), columns, response);
        assertEquals("id\tUCSC genomicSuperDups@otherStart\tUCSC genomicSuperDups@score\nvar-1\t223888834\t0\nvar-2\t.\t.\n", gunzip(response));
        assertThrows(IllegalArgumentException.class, () -> service.validateRequest(database, "variants", Map.of(), Set.of("id"),
                List.of(new TaskStreamExportService.AnnotationColumn("segdup", "notASourceAttribute"))));
        assertThrows(IllegalArgumentException.class, () -> service.validateRequest(database, "variants", Map.of(), Set.of("id"),
                List.of(new TaskStreamExportService.AnnotationColumn("segdup", "start"))));
    }

    @Test
    void installedPolicyIsCheckedBeforeAnySelectedAttributeBytesAreWritten() throws Exception {
        Path database=createDatabase();String digest="a".repeat(64);
        try(var c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            c.createStatement().execute("UPDATE resources SET json='{\"label\":\"gnomAD\",\"exportAttributes\":[\"AF\"],\"packageDigest\":\""+digest+"\"}' WHERE resource_id='gnomad_sv'");
        }
        var repository=org.mockito.Mockito.mock(LocalResourceRepository.class);
        org.mockito.Mockito.when(repository.enabled()).thenReturn(true);
        org.mockito.Mockito.doThrow(new java.io.IOException("Resource license forbids detail")).when(repository).requireExportPolicy(digest,"detail");
        TaskStreamExportService service=new TaskStreamExportService();
        Field field=TaskStreamExportService.class.getDeclaredField("localRepository");field.setAccessible(true);field.set(service,repository);
        ByteArrayOutputStream response=new ByteArrayOutputStream();
        assertThrows(java.io.IOException.class,()->service.stream(database,"variants",Map.of(),Set.of("id"),List.of(new TaskStreamExportService.AnnotationColumn("gnomad_sv","AF")),response));
        assertEquals(0,response.size());assertTrue(service.tryAcquire());service.release();
    }

    @Test
    void streamsVariantSummaryWithoutCreatingArtifact() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        setMapper(service);
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        service.stream(database, "variants", Map.of(), Set.of(), response);

        String text = gunzip(response);
        String[] lines = text.stripTrailing().split("\\n");
        assertEquals("variantKey\tid\tchrom\tstart\tend\ttype\tlength", lines[0]);
        assertEquals("v1\tvar-1\t1\t100\t200\tDEL\t101", lines[1]);
        assertEquals("v2\tvar-2\t1\t300\t500\tDUP\t201", lines[2]);
        assertFalse(Files.exists(directory.resolve("exports")));
    }

    @Test
    void streamsAssociationRowsWithoutCollapsingRepeatedRelations() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        setMapper(service);
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        service.stream(database, "associations", Map.of(), Set.of(), response);

        String[] lines = gunzip(response).stripTrailing().split("\\n");
        assertEquals("variantKey\trecordKey\tresource\trecordId\tsubEvent\tbp\tinputFraction\treferenceFraction\treciprocalOverlap\tmetricStatus\ttypeMatch\tretained", lines[0]);
        assertEquals(4, lines.length);
        assertTrue(lines[1].startsWith("v1\tr1\tgnomAD\tknown-1\tmain\t50\t0.5"));
        assertTrue(lines[2].startsWith("v1\tr1\tgnomAD\tknown-1\tmain\t50\t0.5"));
    }

    @Test
    void streamsOnlySelectedAssociationAttributesAndKeepsRepeatedRows() throws Exception {
        Path database = createDatabase();
        try (Connection connection = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            connection.createStatement().execute("UPDATE reference_records SET json='{\"parsedAttributes\":{\"SVLEN\":\"42\",\"AF\":\"0.1\"},\"referenceCoordinates\":{\"chrom\":\"1\",\"start\":\"101\",\"end\":\"142\"},\"referenceType\":\"DEL\"}' WHERE record_key='r1'");
        }
        TaskStreamExportService service = new TaskStreamExportService();
        setMapper(service);
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        service.stream(database, "associations", Map.of(), Set.of(),
                List.of(new TaskStreamExportService.AnnotationColumn("gnomad_sv", "SVLEN")), response);

        String[] lines = gunzip(response).stripTrailing().split("\\n");
        assertEquals("variantKey\trecordKey\tresource\trecordId\tsubEvent\tbp\tinputFraction\treferenceFraction\treciprocalOverlap\tmetricStatus\ttypeMatch\tretained\tgnomAD@SVLEN", lines[0]);
        assertEquals(4, lines.length);
        assertTrue(lines[1].endsWith("\t42"));
        assertTrue(lines[2].endsWith("\t42"));
    }

    @Test
    void rejectsUnknownOrDuplicateAnnotationColumns() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        assertThrows(IllegalArgumentException.class, () -> service.stream(database, "associations", Map.of(), Set.of(),
                List.of(new TaskStreamExportService.AnnotationColumn("missing", "AF")), new ByteArrayOutputStream()));
        assertThrows(IllegalArgumentException.class, () -> service.stream(database, "associations", Map.of(), Set.of(),
                List.of(new TaskStreamExportService.AnnotationColumn("gnomad_sv", "AF"),
                        new TaskStreamExportService.AnnotationColumn("gnomad_sv", "AF")), new ByteArrayOutputStream()));
    }

    @Test
    void appliesVariantFiltersAndRejectsUnknownKind() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        service.stream(database, "variants", Map.of("chrom", "1", "minLength", "150"), Set.of(), response);
        String[] lines = gunzip(response).stripTrailing().split("\\n");
        assertEquals(2, lines.length);
        assertTrue(lines[1].startsWith("v2\t"));
        assertThrows(IllegalArgumentException.class, () -> service.stream(database, "unknown", Map.of(), Set.of(), new ByteArrayOutputStream()));
    }

    @Test
    void variantStreamHonorsResourceAndAnnotatedOnlyFilters() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        service.stream(database, "variants", Map.of("resource", "gnomAD"), Set.of(), response);
        assertEquals(2, gunzip(response).stripTrailing().split("\\n").length);
        response.reset();
        service.stream(database, "variants", Map.of("resource", "missing"), Set.of(), response);
        assertEquals(1, gunzip(response).stripTrailing().split("\\n").length);
    }

    @Test
    void rowBudgetFailureDoesNotFinalizeGzipAndReleasesAdmissionSlot() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        set(service, "maxRows", 1L);
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        assertThrows(TaskStreamExportService.StreamBudgetExceededException.class,
                () -> service.stream(database, "variants", Map.of(), Set.of(), response));
        assertThrows(java.io.IOException.class, () -> gunzip(response));
        assertTrue(service.tryAcquire(), "failed export must return its concurrency slot");
        service.release();
    }

    @Test
    void byteBudgetFailureDoesNotFinalizeGzip() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        set(service, "maxBytes", 50L);
        ByteArrayOutputStream response = new ByteArrayOutputStream();

        assertThrows(TaskStreamExportService.StreamBudgetExceededException.class,
                () -> service.stream(database, "variants", Map.of(), Set.of(), response));
        assertThrows(java.io.IOException.class, () -> gunzip(response));
    }

    @Test
    void interruptedExportRestoresInterruptFlagAndReleasesAdmissionSlot() throws Exception {
        Path database = createDatabase();
        TaskStreamExportService service = new TaskStreamExportService();
        ByteArrayOutputStream response = new ByteArrayOutputStream();
        Thread.currentThread().interrupt();

        try {
            assertThrows(TaskStreamExportService.StreamBudgetExceededException.class,
                    () -> service.stream(database, "variants", Map.of(), Set.of(), response));
            assertTrue(Thread.currentThread().isInterrupted());
            assertTrue(service.tryAcquire(), "interrupted export must return its concurrency slot");
            service.release();
        } finally {
            Thread.interrupted();
        }
    }

    private void set(TaskStreamExportService service, String name, long value) throws Exception {
        Field field = TaskStreamExportService.class.getDeclaredField(name);
        field.setAccessible(true);
        field.setLong(service, value);
    }

    private void setMapper(TaskStreamExportService service) throws Exception {
        Field field = TaskStreamExportService.class.getDeclaredField("mapper");
        field.setAccessible(true);
        field.set(service, new ObjectMapper());
    }

    private Path createDatabase() throws Exception {
        Path database = directory.resolve("results.sqlite");
        try (Connection connection = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            connection.createStatement().execute("CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL)");
            connection.createStatement().execute("CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,resource_id TEXT,resource TEXT,record_id TEXT,json TEXT)");
            connection.createStatement().execute("CREATE TABLE resources(resource_id TEXT PRIMARY KEY,json TEXT)");
            connection.createStatement().execute("CREATE TABLE hits(variant_key TEXT,record_key TEXT,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,metric_status TEXT,type_match INTEGER,retained INTEGER)");
            connection.createStatement().execute("INSERT INTO variants VALUES('v2',2,'var-2','1',300,500,'DUP',201,0.2)");
            connection.createStatement().execute("INSERT INTO variants VALUES('v1',1,'var-1','1',100,200,'DEL',101,0.1)");
            connection.createStatement().execute("INSERT INTO resources VALUES('gnomad_sv','{\"label\":\"gnomAD\",\"exportAttributes\":[\"SVLEN\",\"AF\"]}')");
            connection.createStatement().execute("INSERT INTO resources VALUES('gene','{\"label\":\"GENCODE\"}')");
            connection.createStatement().execute("INSERT INTO reference_records VALUES('r1','gnomad_sv','gnomAD','known-1','{\"parsedAttributes\":{\"SVLEN\":\"42\",\"AF\":\"0.1\"}}')");
            connection.createStatement().execute("INSERT INTO reference_records VALUES('r2','gene','GENCODE','gene-1','{}')");
            connection.createStatement().execute("INSERT INTO hits VALUES('v1','r1','main',50,0.5,0.1,0.1,'calculated',1,1)");
            connection.createStatement().execute("INSERT INTO hits VALUES('v1','r1','main',50,0.5,0.1,0.1,'calculated',1,1)");
            connection.createStatement().execute("INSERT INTO hits VALUES('v2','r2','main',NULL,NULL,NULL,NULL,'not_applicable',NULL,1)");
        }
        return database;
    }

    private String gunzip(ByteArrayOutputStream output) throws Exception {
        try (GZIPInputStream gzip = new GZIPInputStream(new ByteArrayInputStream(output.toByteArray()))) {
            return new String(gzip.readAllBytes(), StandardCharsets.UTF_8);
        }
    }
}
