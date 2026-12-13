package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.sql.DriverManager;
import java.util.HexFormat;
import java.util.zip.GZIPOutputStream;
import static org.junit.jupiter.api.Assertions.*;

class SharedGeneLocusStoreTest {
    @TempDir Path root;
    static final ObjectMapper MAPPER = new ObjectMapper();

    static String sha(byte[] bytes) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    }

    static ObjectNode install(Path root, boolean corrupt) throws Exception {
        ObjectNode identity = MAPPER.createObjectNode().put("schema", "svevi-gene-locus/v1")
                .put("sourceSha256", "a".repeat(64)).put("assembly", "GRCh38")
                .put("release", "fixture").put("source", "GENCODE");
        Path database = root.resolve("building.sqlite");
        Files.createDirectories(root);
        try (var db = DriverManager.getConnection("jdbc:sqlite:" + database);
             var q = db.createStatement()) {
            q.execute("CREATE TABLE metadata(json TEXT)");
            q.execute("CREATE TABLE models(gene_id TEXT,chrom TEXT,chrom_key TEXT,model BLOB,sha256 TEXT,PRIMARY KEY(gene_id,chrom))");
            q.execute("CREATE TABLE aliases(key TEXT,gene_id TEXT,chrom TEXT,PRIMARY KEY(key,gene_id,chrom))");
            try (var insert = db.prepareStatement("INSERT INTO metadata VALUES(?)")) {
                insert.setString(1, identity.toString()); insert.executeUpdate();
            }
            for (String chrom : new String[]{"1", "2"}) {
                ObjectNode model = MAPPER.createObjectNode().put("geneId", "G1").put("chrom", "chr" + chrom)
                        .put("source", "GENCODE").put("assembly", "GRCh38").put("start", 100).put("end", 200);
                model.putObject("region").put("chrom", "chr" + chrom).put("start", 100).put("end", 200);
                byte[] raw = model.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8);
                var member = new ByteArrayOutputStream();
                try (var gz = new GZIPOutputStream(member)) { gz.write(raw); }
                try (var insert = db.prepareStatement("INSERT INTO models VALUES(?,?,?,?,?)")) {
                    insert.setString(1, "G1"); insert.setString(2, "chr" + chrom); insert.setString(3, chrom);
                    insert.setBytes(4, member.toByteArray()); insert.setString(5, corrupt ? "0".repeat(64) : sha(raw)); insert.executeUpdate();
                }
                q.execute("INSERT INTO aliases VALUES('G1','G1','chr" + chrom + "')");
                q.execute("INSERT INTO aliases VALUES('GENE','G1','chr" + chrom + "')");
            }
        }
        ObjectNode ref = identity.deepCopy().put("indexSha256", sha(Files.readAllBytes(database)))
                .put("indexBytes", Files.size(database)).put("models", 2).put("sourceFeatures", 4);
        Path folder = Files.createDirectories(root.resolve(ref.path("sourceSha256").asText()).resolve(ref.path("indexSha256").asText()));
        Files.move(database, folder.resolve("loci.sqlite"));
        Files.writeString(folder.resolve("manifest.json"), ref.toString());
        return ref;
    }

    @Test void indexedQueriesUseContigAndDoNotShareTaskState() throws Exception {
        JsonNode ref = install(root, false);
        var store = new SharedGeneLocusStore(MAPPER); store.configure(root);
        ObjectNode first = (ObjectNode)store.read(ref, "G1.4", "1");
        first.put("selectedSv", "task-one");
        JsonNode second = store.read(ref, "GENE", "chr1");
        assertEquals("chr1", second.path("chrom").asText());
        assertFalse(second.has("selectedSv"));
        assertEquals("chr2", store.read(ref, "G1", "2").path("chrom").asText());
        assertNull(store.read(ref, "G1", "3"));
        assertNull(store.read(ref, "missing", "1"));
        assertThrows(IOException.class, () -> store.read(ref, "G1", null));
    }

    @Test void pinsManifestAndVerifiesModelChecksum() throws Exception {
        ObjectNode ref = install(root, true);
        var store = new SharedGeneLocusStore(MAPPER); store.configure(root);
        assertThrows(IOException.class, () -> store.read(ref, "G1", "1"));
        ObjectNode changed = ref.deepCopy().put("release", "different");
        assertThrows(IOException.class, () -> store.read(changed, "G1", "1"));
        assertThrows(IOException.class, () -> store.read(ref.deepCopy().put("indexSha256", "../escape"), "G1", "1"));
    }

    @Test void concurrentReadsKeepIndependentTaskOverlays() throws Exception {
        JsonNode ref = install(root, false);
        var store = new SharedGeneLocusStore(MAPPER); store.configure(root);
        var executor = java.util.concurrent.Executors.newFixedThreadPool(4);
        try {
            var calls = new java.util.ArrayList<java.util.concurrent.Callable<JsonNode>>();
            for (int i = 0; i < 32; i++) {
                final int task = i;
                calls.add(() -> {
                    ObjectNode result = (ObjectNode)store.read(ref, "G1", task % 2 == 0 ? "1" : "2");
                    assertFalse(result.has("selectedSv"));
                    result.put("selectedSv", "task-" + task);
                    return result;
                });
            }
            var results = executor.invokeAll(calls);
            for (int i = 0; i < results.size(); i++)
                assertEquals("task-" + i, results.get(i).get().path("selectedSv").asText());
            assertFalse(store.read(ref, "G1", "1").has("selectedSv"));
        } finally { executor.shutdownNow(); }
    }
}
