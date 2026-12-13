package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.exception.SdfaException;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ResultServiceTest {
    @TempDir Path task;
    ResultService service;
    Path data;

    @BeforeEach void setup() throws Exception {
        FileService files = mock(FileService.class);
        when(files.getTaskOutputDirectory("task")).thenReturn(task);
        ObjectMapper mapper = new ObjectMapper();
        service = new ResultService(mapper, files, new AnnotationResourceService(mapper), new SqliteResultReader(mapper));
        data = Files.createDirectories(task.resolve("export/data"));
        Files.writeString(data.resolve("variants.json"), """
                [{"id":"a","row":1,"af":null,"type":"DEL","length":100,"note":"gnomAD ABC",
                   "annotations":[{"resource":"GENCODE","recordId":"g1","fields":[{"field":"gene_name","value":"ABC"}]}]},
                 {"id":"b","row":2,"af":"0","type":"DEL","length":200,
                   "annotations":[{"resource":"gnomAD","recordId":"r1","fields":[{"field":"attributes","value":"AF=0.01"}]},
                                  {"resource":"GENCODE","recordId":"g2","fields":[{"field":"gene_name","value":"DEF"}]}]},
                 {"id":"c","row":3,"af":"NaN","type":"INS","length":50,"annotations":[]}]
                """);
    }

    @Test void readyDbnsfpOnlyGeneratesSQLiteWithStableVariantKeys() throws Exception {
        Path python=Path.of("../build/dbnsfp-python/bin/python").toAbsolutePath().normalize();
        org.junit.jupiter.api.Assumptions.assumeTrue(Files.isExecutable(python),"Requires the project editable report runtime");
        org.springframework.test.util.ReflectionTestUtils.setField(service,"pythonCommand",python.toString());
        org.springframework.test.util.ReflectionTestUtils.setField(service,"reportScript",Path.of("../tools/result_export/build_report.py").toAbsolutePath().toString());
        Path vcf=task.resolve("input.vcf");StringBuilder text=new StringBuilder("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n");
        for(int n=1;n<=200;n++)text.append("1\t").append(n).append("\tsv").append(n).append("\tN\t<DEL>\t.\tPASS\tEND=").append(n+1).append(";SVTYPE=DEL\n");Files.writeString(vcf,text);
        Map<String,Object> parameters=Map.of("annotation_resources",List.of("dbnsfp"));
        assertThrows(SdfaException.class,()->service.generateReport("task",vcf,null,task,parameters));
        Files.writeString(task.resolve("dbnsfp.json"),"{\"status\":\"READY\",\"generation\":\""+"a".repeat(64)+"\"}");
        DbnsfpInputNormalizer.ensure(new ObjectMapper(),vcf,task,Path.of("libs"),parameters);
        service.generateReport("task",vcf,null,task,parameters);
        assertTrue(Files.isRegularFile(task.resolve("results.sqlite")));assertTrue(Files.isRegularFile(task.resolve("export/index.html")));
        try(var db=java.sql.DriverManager.getConnection("jdbc:sqlite:"+task.resolve("results.sqlite"));var q=db.createStatement();var rows=q.executeQuery("SELECT id FROM variants WHERE variant_key='v000000171'")){assertTrue(rows.next());assertEquals("sv171",rows.getString(1));}
    }

    Map<String, Object> filter(String resource, String query, Double minAf, Double maxAf, boolean missing) throws Exception {
        return service.variants("task", 1, 25, null, null, null, null, null, resource, false, minAf, maxAf, missing, query);
    }

    @Test void resourceFilterMatchesExactResourceAndOnlyItsEvidence() throws Exception {
        assertEquals(1, filter("gnomAD", null, null, null, false).get("total"));
        assertEquals(0, filter("gnom", null, null, null, false).get("total"));
        assertEquals(0, filter("gnomAD", "DEF", null, null, false).get("total"));
        assertEquals(1, filter("gnomad", "AF=0.01", null, null, false).get("total"));
        assertEquals(0, service.variants("task", 1, 25, null, null, null, null, "gnomAD", null, false).get("total"));
    }

    @Test void afFiltersUseInputFrequencyAndPreserveTrueZero() throws Exception {
        assertEquals(1, filter(null, null, 0.0, 0.0, false).get("total"));
        assertEquals(2, filter(null, null, null, null, true).get("total"));
        assertEquals(0, filter(null, null, .001, null, false).get("total"));
        assertEquals(0, filter(null, null, 0.0, null, true).get("total"));
    }

    @Test void largePageDoesNotOverflow() throws Exception {
        Map<String, Object> result = service.variants("task", Integer.MAX_VALUE, 500, null, null, null, null, null, null, false);
        assertTrue(((List<?>) result.get("items")).isEmpty());
    }

    @Test void filteredVcfRecordsArePagedByReasonAndExposeTheFirstFiveColumns() throws Exception {
        Path file = task.resolve("filtered-vcf-records.tsv.gz");
        try (var output = new java.util.zip.GZIPOutputStream(Files.newOutputStream(file))) {
            output.write(("invalid_interval\t1\t0\tbad-pos\tN\tN[2:0[\n" +
                    "length\t2\t100\tlong-del\tN\t<DEL>\n" +
                    "length\t3\t200\tlong-ins\tA\tACGT\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }

        Map<String, Object> page = service.filteredInputRecords("task", "length", 2, 1);
        assertEquals(2L, page.get("total"));
        assertEquals(2, page.get("page"));
        @SuppressWarnings("unchecked") List<Map<String, String>> items = (List<Map<String, String>>) page.get("items");
        assertEquals(1, items.size());
        assertEquals(Map.of("chrom", "3", "pos", "200", "id", "long-ins", "ref", "A", "alt", "ACGT"), items.get(0));
        assertFalse((Boolean) page.get("hasNext"));
        assertEquals(List.of(Map.of("chrom", "1", "pos", "0", "id", "bad-pos", "ref", "N", "alt", "N[2:0[")),
                service.filteredInputRecords("task", "invalid_interval", 1, 25).get("items"));
    }

    @Test void legacyFilteredVcfRecordsDoNotInventAlt() throws Exception {
        try (var output = new java.util.zip.GZIPOutputStream(
                Files.newOutputStream(task.resolve("filtered-vcf-records.tsv.gz")))) {
            output.write("length\t2\t100\tlong-del\tN\n".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        assertEquals(List.of(Map.of("chrom", "2", "pos", "100", "id", "long-del", "ref", "N")),
                service.filteredInputRecords("task", "length", 1, 25).get("items"));
    }

    @Test void legacyGeneLookupPrefersExactIdAndRequiresUniqueSymbol() throws Exception {
        Files.writeString(data.resolve("genes.json"), """
                [{"id":"g1","symbol":"CFAP74","openTargetsGeneId":"ENSG00000999999"},
                 {"id":"CFAP74","symbol":"CFAP74","openTargetsGeneId":"ENSG00000142609"},
                 {"id":"g2","symbol":"DUPLICATE"},
                 {"id":"g3","symbol":"DUPLICATE"},
                 {"id":"g4","symbol":"UNIQUE"}]
                """);

        assertEquals("ENSG00000142609", service.findById("task", "genes.json", "CFAP74")
                .path("openTargetsGeneId").asText());
        assertNull(service.findById("task", "genes.json", "DUPLICATE"));
        assertEquals("g4", service.findById("task", "genes.json", "UNIQUE").path("id").asText());
    }

    @Test void locusUsesPinnedSharedModelAndAttachesOnlySelectedTaskVariant() throws Exception {
        Path storeRoot = task.resolve("gene-models");
        var ref = SharedGeneLocusStoreTest.install(storeRoot, false);
        var reader = new SharedGeneLocusStore(new ObjectMapper()); reader.configure(storeRoot);
        org.springframework.test.util.ReflectionTestUtils.setField(service, "sharedGeneLocus", reader);
        Files.writeString(data.resolve("manifest.json"), "{\"sharedGeneLoci\":{\"gencode\":" + ref + "}}");
        Files.writeString(data.resolve("variants.json"), "[{\"id\":\"v1\",\"chrom\":\"1\",\"start\":100,\"end\":150}]");
        JsonNode result = service.locus("task", "G1.4", "GENCODE", "v1");
        assertEquals("chr1", result.path("chrom").asText());
        assertEquals("v1", result.path("selectedSv").path("id").asText());
        assertTrue(result.path("region").path("end").asLong()>150);
        assertFalse(reader.read(ref, "G1", "1").has("selectedSv"));
        assertFalse(Files.exists(data.resolve("loci/gencode/G1.json")));
    }

    @Test void locusDoesNotAttachVariantFromAnotherContig() throws Exception {
        Path loci = Files.createDirectories(data.resolve("loci/gencode"));
        Files.writeString(loci.resolve("G1.json"), """
                {"geneId":"G1","symbol":"GENE","chrom":"chr1","start":100,"end":200,
                 "region":{"chrom":"chr1","start":100,"end":200},"transcripts":[]}
                """);
        Files.writeString(data.resolve("manifest.json"), "{\"locusSources\":{\"gencode\":1}}");
        Files.writeString(data.resolve("variants.json"), "[{\"id\":\"v1\",\"variantKey\":\"vk1\",\"chrom\":\"2\",\"start\":100,\"end\":150,\"type\":\"DEL\"}]");

        JsonNode result = service.locus("task", "G1", "GENCODE", "vk1");
        assertEquals("chr1", result.path("chrom").asText());
        assertTrue(result.path("selectedSvOutsideContig").asBoolean());
        assertFalse(result.has("selectedSv"));
        assertEquals(200, result.path("region").path("end").asLong());
    }

    @Test void dataReadCannotEscapeViaTraversalOrSymlink() throws Exception {
        Path outside = task.resolve("outside.json");
        Files.writeString(outside, "[]");
        assertThrows(SdfaException.class, () -> service.read("task", "../../outside.json"));
        Files.createSymbolicLink(data.resolve("linked.json"), outside);
        assertThrows(SdfaException.class, () -> service.read("task", "linked.json"));
        assertNotNull(service.read("task", "variants.json"));
    }

    @Test void privateLocusRequiresTaskPinnedSourceAndSupportsOlderManifestAliases() throws Exception {
        Path storeRoot = task.resolve("private-models");
        var ref = SharedGeneLocusStoreTest.install(storeRoot, false);
        var reader = new SharedGeneLocusStore(new ObjectMapper()); reader.configure(storeRoot);
        org.springframework.test.util.ReflectionTestUtils.setField(service, "sharedGeneLocus", reader);
        Files.writeString(data.resolve("variants.json"), "[{\"id\":\"v1\",\"chrom\":\"1\",\"start\":100,\"end\":150}]");
        for (String key : List.of("private_gene", "gencode")) {
            Files.writeString(data.resolve("manifest.json"), "{\"sharedGeneLoci\":{\"" + key + "\":" + ref
                    + "},\"resourceRuns\":[{\"id\":\"private_gene\",\"status\":\"SUCCEEDED\",\"sharedGeneLocus\":" + ref + "}]}");
            JsonNode result = service.locus("task", "G1.4", "private_gene", "v1");
            assertEquals("chr1", result.path("chrom").asText());
            assertEquals("v1", result.path("selectedSv").path("id").asText());
            assertFalse(reader.read(ref, "G1", "1").has("selectedSv"));
        }
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "unselected_gene", "v1"));
        Files.writeString(data.resolve("manifest.json"), "{\"resourceRuns\":[{\"id\":\"private_gene\",\"sharedGeneLocus\":" + ref + "}]}");
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "private_gene", "v1"));
    }

    @Test void locusRejectsTraversalEvenWhenDeclaredInManifest() throws Exception {
        for (String source : List.of("../private_gene", "/private_gene", "a/b", "a\\b", "..")) {
            var manifest = new ObjectMapper().createObjectNode();
            manifest.putObject("sharedGeneLoci").putObject(source).put("schema", "svevi-gene-locus/v1");
            Files.writeString(data.resolve("manifest.json"), manifest.toString());
            assertThrows(SdfaException.class, () -> service.locus("task", "G1", source, null));
        }
    }

    @Test void privateMaterializedLocusRequiresTaskDeclaredSourceAndSafeFile() throws Exception {
        Path source = Files.createDirectories(data.resolve("loci/private_models"));
        Path model = source.resolve("G1.json");
        Files.writeString(model, "{\"geneId\":\"G1\",\"source\":\"Private models\",\"transcripts\":[{\"id\":\"T1\"}]}");
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "private_models", null));
        Files.writeString(data.resolve("manifest.json"), "{\"locusSources\":{\"Private models\":0}}");
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "private_models", null));
        Files.writeString(data.resolve("manifest.json"), "{\"locusSources\":{\"Private models\":1}}");
        assertEquals("T1", service.locus("task", "G1", "private_models", null).path("transcripts").get(0).path("id").asText());
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "unselected_models", null));
        Path outside = Files.writeString(task.resolve("outside-model.json"), "{\"geneId\":\"secret\"}");
        Files.delete(model); Files.createSymbolicLink(model, outside);
        assertNull(service.locus("task", "G1", "private_models", null));
    }

    @Test void privateRegistryLocusUsesOnlyTaskPinnedPackageDigest() throws Exception {
        String digest = "b".repeat(64);
        var mapper = new ObjectMapper();
        var repository = mock(LocalResourceRepository.class);
        when(repository.enabled()).thenReturn(true);
        when(repository.locus(digest, "G1")).thenReturn(mapper.createObjectNode().put("geneId", "G1"));
        var reader = new SqliteResultReader(mapper);
        org.springframework.test.util.ReflectionTestUtils.setField(reader, "localRepository", repository);
        org.springframework.test.util.ReflectionTestUtils.setField(service, "sqlite", reader);
        try (var db = java.sql.DriverManager.getConnection("jdbc:sqlite:" + task.resolve("results.sqlite"));
             var statement = db.createStatement()) {
            statement.execute("CREATE TABLE metadata(key TEXT,json TEXT)");
            statement.execute("INSERT INTO metadata VALUES('manifest','{\"sharedLoci\":{\"private_models\":\"" + digest + "\"}}')");
        }
        assertEquals("G1", service.locus("task", "G1", "private_models", null).path("geneId").asText());
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "unselected_models", null));
        try (var db = java.sql.DriverManager.getConnection("jdbc:sqlite:" + task.resolve("results.sqlite"));
             var statement = db.createStatement()) {
            statement.execute("UPDATE metadata SET json='{\"sharedLoci\":{\"private_models\":\"../invalid\"}}'");
        }
        assertThrows(SdfaException.class, () -> service.locus("task", "G1", "private_models", null));
        verify(repository).locus(digest, "G1");
        verifyNoMoreInteractions(ignoreStubs(repository));
    }

    @Test void rawIntermediatesAreRemovedOnlyWhenEveryReferenceUsesSharedStorage() throws Exception {
        Path database = task.resolve("results.sqlite");
        try (var connection = java.sql.DriverManager.getConnection("jdbc:sqlite:" + database);
             var statement = connection.createStatement()) {
            statement.execute("CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,json TEXT NOT NULL)");
            statement.execute("INSERT INTO reference_records VALUES('r1','{\"sharedRef\":{\"packageDigest\":\"abc\",\"recordKey\":\"r1\"}}')");
        }
        Path raw = Files.createDirectories(task.resolve("raw/known"));
        Files.writeString(raw.resolve("hits.tsv.gz"), "intermediate");
        Files.writeString(task.resolve("resource-runs.json"), "[{\"id\":\"known\",\"recordsFile\":\"raw/known/records.jsonl.gz\",\"hitsFile\":\"raw/known/hits.tsv.gz\"}]");

        assertTrue(service.cleanupSharedRawIntermediates(task));
        assertFalse(Files.exists(task.resolve("raw")));
        JsonNode runs = new ObjectMapper().readTree(task.resolve("resource-runs.json").toFile());
        assertTrue(runs.get(0).path("recordsFile").isNull());
        assertFalse(runs.get(0).path("intermediateFilesRetained").asBoolean(true));
    }

    @Test void rawIntermediatesRemainWhenAnyReferenceUsesLegacyObjectStorage() throws Exception {
        Path database = task.resolve("results.sqlite");
        try (var connection = java.sql.DriverManager.getConnection("jdbc:sqlite:" + database);
             var statement = connection.createStatement()) {
            statement.execute("CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,json TEXT NOT NULL)");
            statement.execute("INSERT INTO reference_records VALUES('r1','{\"objectRef\":{\"path\":\"objects/r1.gz\"}}')");
        }
        Path raw = Files.createDirectories(task.resolve("raw/known"));
        Files.writeString(raw.resolve("hits.tsv.gz"), "intermediate");

        assertFalse(service.cleanupSharedRawIntermediates(task));
        assertTrue(Files.isRegularFile(raw.resolve("hits.tsv.gz")));
    }

    @Test void annotationDetailRequiresVariantResourceAndRecordIdentity() throws Exception {
        assertNull(service.annotation("task", "a", "gnomAD", "r1"));
        assertNull(service.annotation("task", "b", "gnomAD", "other"));
        assertEquals("b", service.annotation("task", "b", "gnomAD", "r1").path("variantId").asText());
    }

    @Test void fallbackDoesNotInventExonsTranscriptsOrSourceCoordinates() throws Exception {
        Files.writeString(data.resolve("genes.json"), """
                [{"id":"gene1","symbol":"ABC","features":[
                  {"resource":"GENCODE","chrom":"1","start":100,"end":200,"label":"protein_coding"},
                  {"resource":"RefSeq","chrom":"1","start":300,"end":400,"label":"gene","coordinateStatus":"reference_reported"}]}]
                """);
        assertNull(service.locus("task", "gene1", "GENCODE", null));
        JsonNode result = service.locus("task", "gene1", "RefSeq", null);
        assertEquals(300, result.path("start").asInt());
        assertTrue(result.path("transcripts").isEmpty());
        assertEquals("GENE", result.path("overlapFeatures").get(0).path("kind").asText());
        assertFalse(result.path("modelAvailable").asBoolean());
        assertTrue(result.path("assembly").isNull());
    }
}
