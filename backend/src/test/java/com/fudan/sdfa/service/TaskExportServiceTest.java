package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.util.Map;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.util.ReflectionTestUtils;

class TaskExportServiceTest {
    @TempDir Path directory;
    @Test void corruptedExportStatesDoNotBlockOtherExpiryOrRecovery() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        var mapper=new ObjectMapper();
        for(String name:java.util.List.of("broken-json","bad-date","expired")){
            Path export=Files.createDirectories(task.resolve("exports").resolve(name));
            Files.writeString(export.resolve("export.log"),"diagnostic");
            if(name.equals("broken-json")){Files.writeString(export.resolve("status.json"),"{bad-json");continue;}
            var state=mapper.createObjectNode().put("taskId","task").put("exportId",name).put("status","COMPLETED")
                    .put("expiresAt",name.equals("bad-date")?"invalid-date":java.time.Instant.now().minusSeconds(1).toString());
            mapper.writeValue(export.resolve("status.json").toFile(),state);
        }
        var service=new TaskExportService(mapper,files,mock(TaskAccessService.class),mock(TaskStorageService.class));
        try{
            assertDoesNotThrow(service::recover);
            Path expired=task.resolve("exports/expired");
            assertEquals("EXPIRED",mapper.readTree(expired.resolve("status.json").toFile()).path("status").asText());
            assertFalse(Files.exists(expired.resolve("export.log")));
            var state=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(expired.resolve("status.json").toFile());state.put("status","COMPLETED");
            mapper.writeValue(expired.resolve("status.json").toFile(),state);Files.writeString(expired.resolve("export.log"),"diagnostic");
            assertDoesNotThrow(service::cleanup);assertFalse(Files.exists(expired.resolve("export.log")));
            assertTrue(Files.exists(task.resolve("exports/broken-json/status.json")));
        }finally{service.stop();}
    }
    @Test void queuedTaskLeaseSurvivesUntilCancelAndIsRestoredOnRecovery() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));Files.createFile(task.resolve("results.sqlite"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);when(storage.stats("task")).thenReturn(Map.of("quotaBytes",20000000000L,"storageBytes",0L));
        var entity=new com.fudan.sdfa.entity.Task();entity.setStatus(com.fudan.sdfa.entity.Task.TaskStatus.COMPLETED);
        var tasks=mock(com.fudan.sdfa.repository.TaskRepository.class);when(tasks.findById("task")).thenReturn(java.util.Optional.of(entity));
        var access=new TaskAccessService(tasks);var first=new TaskExportService(new ObjectMapper(),files,access,storage);first.recover();
        String id=first.create("task",Map.of("format","tsv.gz")).path("exportId").asText();assertTrue(access.isLeased("task"));
        assertEquals(id,first.create("task",Map.of("format","tsv.gz")).path("exportId").asText());first.stop();assertFalse(access.isLeased("task"));
        var recovered=new TaskExportService(new ObjectMapper(),files,access,storage);
        try{recovered.recover();assertTrue(access.isLeased("task"));recovered.cancel("task",id);assertFalse(access.isLeased("task"));
            String failed=recovered.create("task",Map.of("format","tsv")).path("exportId").asText();assertTrue(access.isLeased("task"));
            Files.delete(task.resolve("exports").resolve(failed).resolve("status.json"));recovered.poll();assertFalse(access.isLeased("task"));
        }finally{recovered.stop();}
    }
    @Test void rejectsUnsupportedFormatsAndFilterKeysBeforeStartingAProcess() {
        TaskExportService service=new TaskExportService(new ObjectMapper(),mock(FileService.class),mock(TaskAccessService.class),mock(TaskStorageService.class));
        assertThrows(IllegalArgumentException.class,()->service.validate(Map.of("format","vcf")));
        assertThrows(IllegalArgumentException.class,()->service.validate(Map.of("format","tsv","filters",Map.of("command","rm"))));
        assertThrows(IllegalArgumentException.class,()->service.validate(Map.of("format","tsv","filters",Map.of("minAf",2))));
        assertThrows(IllegalArgumentException.class,()->service.validate(Map.of("format","tsv","columns",java.util.List.of("genotypes"))));
        assertThrows(IllegalArgumentException.class,()->service.validate(Map.of("format","tsv.gz","separator","\t")));
        assertThrows(IllegalArgumentException.class,()->service.validate(Map.of("format","tsv.gz","annotationColumns",java.util.List.of(Map.of("resourceId","gnomad")))));
        assertDoesNotThrow(()->service.validate(Map.of("format","tsv.gz","separator",",","annotationColumns",java.util.List.of(Map.of("resourceId","gnomad","attribute","AF")))));
    }

    @Test void queuedExportStreamsTheSqliteSelectionIntoAnAtomicChecksummedArtifact() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));
        try(var connection=DriverManager.getConnection("jdbc:sqlite:"+task.resolve("results.sqlite"))) {
            connection.createStatement().execute("CREATE TABLE variants(variant_key TEXT,ordinal INTEGER,chrom TEXT,type TEXT,length INTEGER,af REAL,id TEXT,json TEXT)");
            connection.createStatement().execute("CREATE TABLE genes(gene_id TEXT,json TEXT)");
            connection.createStatement().execute("CREATE TABLE variant_genes(variant_key TEXT,gene_id TEXT)");
            connection.createStatement().execute("INSERT INTO variants VALUES('v1',1,'1','DEL',101,NULL,'example','{\"variantKey\":\"v1\",\"id\":\"example\",\"chrom\":\"1\",\"start\":100,\"end\":200,\"type\":\"DEL\",\"length\":101}')");
        }
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);
        TaskExportService service=new TaskExportService(new ObjectMapper(),files,mock(TaskAccessService.class),storage);
        ReflectionTestUtils.setField(service,"script",Path.of("../tools/result_export/export_results.py").toAbsolutePath().toString());
        service.recover();
        try {
            var queued=service.create("task",Map.of("format","tsv.gz","filters",Map.of("chrom","1"),"columns",java.util.List.of("variantKey","id")));
            assertEquals("QUEUED",queued.path("status").asText());
            service.poll();String id=queued.path("exportId").asText();
            var result=service.get("task",id);
            for(int i=0;i<100 && java.util.List.of("QUEUED","RUNNING").contains(result.path("status").asText());i++){Thread.sleep(50);result=service.get("task",id);}
            assertEquals("COMPLETED",result.path("status").asText(),result.toString());
            assertEquals(64,result.path("sha256").asText().length());
            assertTrue(result.path("sizeBytes").asLong()>0);
            assertEquals("variants.tsv.gz",service.artifact("task",id).getFileName().toString());
            try(var gzip=new java.util.zip.GZIPInputStream(Files.newInputStream(service.artifact("task",id)))) {
                assertTrue(new String(gzip.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8).contains("v1\texample"));
            }
            assertFalse(result.has("request"));
        }finally{service.stop();}
    }

    @Test void queuedRequestsDeduplicateCancelAndRecover() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));Files.createFile(task.resolve("results.sqlite"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);
        when(storage.stats("task")).thenReturn(Map.of("quotaBytes",20000000000L,"storageBytes",0L));
        var service=new TaskExportService(new ObjectMapper(),files,mock(TaskAccessService.class),storage);service.recover();
        try {
            var first=service.create("task",Map.of("format","tsv.gz"));
            assertEquals(first.path("exportId"),service.create("task",Map.of("format","tsv.gz")).path("exportId"));
            assertThrows(org.springframework.web.server.ResponseStatusException.class,()->service.create("task",Map.of("format","tsv")));
            String id=first.path("exportId").asText();assertEquals("CANCELLED",service.cancel("task",id).path("status").asText());
            assertEquals(1,service.list("task").size());
            var next=service.create("task",Map.of("format","tsv"));service.recover();
            assertEquals("QUEUED",service.get("task",next.path("exportId").asText()).path("status").asText());
        } finally {service.stop();}
    }
    @Test void sharedHeavySlotHasOneIdempotentLease() {
        HeavyIoBudget budget=new HeavyIoBudget();var lease=budget.tryAcquire();assertNotNull(lease);
        assertNull(budget.tryAcquire());lease.close();lease.close();
        try(var second=budget.tryAcquire()){assertNotNull(second);assertNull(budget.tryAcquire());}
    }

    @Test void dbnsfpCancellationInterruptsWriterAndDoesNotPublishPartialArtifacts() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));Files.createFile(task.resolve("results.sqlite"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);when(storage.stats("task")).thenReturn(Map.of("quotaBytes",20000000000L,"storageBytes",0L));
        var service=new TaskExportService(new ObjectMapper(),files,mock(TaskAccessService.class),storage);
        var context=mock(DbnsfpContextService.class);ReflectionTestUtils.setField(service,"dbnsfp",context);
        when(context.validateExport(anyString(),any())).thenAnswer(call->call.getArgument(1));
        java.util.concurrent.CountDownLatch started=new java.util.concurrent.CountDownLatch(1),stopped=new java.util.concurrent.CountDownLatch(1);
        when(context.export(anyString(),any(),any(),any(),anyLong())).thenAnswer(call->{
            Path output=call.getArgument(2);Files.writeString(output.resolve("variants.tsv.gz.partial"),"partial");started.countDown();
            try{Thread.sleep(30000);throw new AssertionError("writer did not cancel");}finally{stopped.countDown();}
        });
        service.recover();try{
            var created=service.create("task",Map.of("format","tsv.gz","mode","dbnsfp-records","variantKeys",java.util.List.of("v1")));String id=created.path("exportId").asText();service.poll();assertTrue(started.await(3,java.util.concurrent.TimeUnit.SECONDS));
            service.cancel("task",id);assertTrue(stopped.await(3,java.util.concurrent.TimeUnit.SECONDS));
            for(int i=0;i<100&&Files.exists(task.resolve("exports").resolve(id).resolve("variants.tsv.gz.partial"));i++)Thread.sleep(10);
            assertEquals("CANCELLED",service.get("task",id).path("status").asText());assertFalse(Files.exists(task.resolve("exports").resolve(id).resolve("variants.tsv.gz.partial")));
        }finally{service.stop();}
    }
    @Test void noSpaceRejectsBeforeCreatingStatusAndBusyHeavySlotLeavesQueued() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));Files.createFile(task.resolve("results.sqlite"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);when(storage.stats("task")).thenReturn(Map.of("quotaBytes",100L,"storageBytes",99L));
        var service=new TaskExportService(new ObjectMapper(),files,mock(TaskAccessService.class),storage);service.recover();
        try{
            assertThrows(org.springframework.web.server.ResponseStatusException.class,()->service.create("task",Map.of("format","tsv.gz")));assertFalse(Files.exists(task.resolve("exports")));
            when(storage.stats("task")).thenReturn(Map.of("quotaBytes",20000000000L,"storageBytes",0L));
            var heavy=new HeavyIoBudget();ReflectionTestUtils.setField(service,"heavyIo",heavy);
            try(var lease=heavy.tryAcquire()){
                var queued=service.create("task",Map.of("format","tsv.gz"));service.poll();assertEquals("QUEUED",service.get("task",queued.path("exportId").asText()).path("status").asText());
            }
        }finally{service.stop();}
    }

    @Test void restartFailsInterruptedWriterRecoversQueuedAndExpiresCompletedArtifacts() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));Files.createFile(task.resolve("results.sqlite"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);when(storage.stats("task")).thenReturn(Map.of("quotaBytes",20000000000L,"storageBytes",0L));
        ObjectMapper mapper=new ObjectMapper();var service=new TaskExportService(mapper,files,mock(TaskAccessService.class),storage);service.recover();
        String interrupted=service.create("task",Map.of("format","tsv.gz")).path("exportId").asText();service.stop();
        Path interruptedDir=task.resolve("exports").resolve(interrupted);var state=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(interruptedDir.resolve("status.json").toFile());state.put("status","RUNNING");mapper.writeValue(interruptedDir.resolve("status.json").toFile(),state);Files.writeString(interruptedDir.resolve("failed.partial"),"partial");
        Files.writeString(interruptedDir.resolve("export.log"),"x".repeat(100000)+"diagnostic-tail");
        var restarted=new TaskExportService(mapper,files,mock(TaskAccessService.class),storage);restarted.recover();
        try {
            assertEquals("FAILED",restarted.get("task",interrupted).path("status").asText());assertFalse(Files.exists(interruptedDir.resolve("failed.partial")));
            assertEquals(65536,Files.size(interruptedDir.resolve("export.log")));
            assertTrue(Files.readString(interruptedDir.resolve("export.log")).endsWith("diagnostic-tail"));
            state=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(interruptedDir.resolve("status.json").toFile());
            assertTrue(state.hasNonNull("diagnosticsExpiresAt"));
            state.put("diagnosticsExpiresAt",java.time.Instant.now().minusSeconds(1).toString());
            mapper.writeValue(interruptedDir.resolve("status.json").toFile(),state);
            assertEquals("FAILED",restarted.get("task",interrupted).path("status").asText());
            assertFalse(Files.exists(interruptedDir.resolve("export.log")));
            String id=restarted.create("task",Map.of("format","tsv.gz")).path("exportId").asText();Path dir=task.resolve("exports").resolve(id);
            state=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(dir.resolve("status.json").toFile());state.put("status","COMPLETED");state.put("completedAt",java.time.Instant.now().minusSeconds(200000).toString());state.put("fileName","variants.tsv.gz");mapper.writeValue(dir.resolve("status.json").toFile(),state);Files.writeString(dir.resolve("variants.tsv.gz"),"artifact");
            assertEquals("EXPIRED",restarted.get("task",id).path("status").asText());assertFalse(Files.exists(dir.resolve("variants.tsv.gz")));
        }finally{restarted.stop();}
    }

    @Test void deletionOfQueuedTaskReleasesReservationAndHeavyLease() throws Exception {
        Path task=Files.createDirectories(directory.resolve("task"));Files.createFile(task.resolve("results.sqlite"));
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(task);when(files.resultRoot()).thenReturn(directory);
        TaskStorageService storage=mock(TaskStorageService.class);when(storage.mayStart()).thenReturn(true);when(storage.stats("task")).thenReturn(Map.of("quotaBytes",20000000000L,"storageBytes",0L));
        var service=new TaskExportService(new ObjectMapper(),files,mock(TaskAccessService.class),storage);var heavy=new HeavyIoBudget();ReflectionTestUtils.setField(service,"heavyIo",heavy);service.recover();
        try {
            service.create("task",Map.of("format","tsv.gz"));try(var paths=Files.walk(task)){for(Path path:paths.sorted(java.util.Comparator.reverseOrder()).toList())Files.delete(path);}
            assertDoesNotThrow(service::poll);assertTrue(((Map<?,?>)ReflectionTestUtils.getField(service,"reservations")).isEmpty());assertFalse(((java.util.concurrent.atomic.AtomicBoolean)ReflectionTestUtils.getField(service,"active")).get());
            try(var lease=heavy.tryAcquire()){assertNotNull(lease);}
        }finally{service.stop();}
    }
    @Test void waitingExportPreventsAnnotationPollOrderStarvation() {
        var budget=new HeavyIoBudget();var annotation=budget.tryAcquire("annotation");assertNull(budget.tryAcquire("export"));annotation.close();
        assertNull(budget.tryAcquire("annotation"));try(var export=budget.tryAcquire("export")){assertNotNull(export);assertNull(budget.tryAcquire("annotation"));}
        try(var next=budget.tryAcquire("annotation")){assertNotNull(next);}
    }

    @Test void exportFieldDiscoveryReadsSourceAttributesAndDistinguishesCompleteSchemas() throws Exception {
        Path database=directory.resolve("fields.sqlite");
        try(var connection=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            var statement=connection.createStatement();
            statement.execute("CREATE TABLE resources(resource_id TEXT,json TEXT)");
            statement.execute("CREATE TABLE reference_records(resource_id TEXT,json TEXT)");
            statement.execute("INSERT INTO resources VALUES('gnomad','{\"label\":\"gnomAD\"}')");
            statement.execute("INSERT INTO resources VALUES('clinvar','{\"label\":\"ClinVar\",\"exportAttributes\":[\"CLNSIG\"]}')");
            statement.execute("INSERT INTO reference_records VALUES('gnomad','{\"parsedAttributes\":{\"AF\":0,\"AF_eas\":0.1},\"fields\":[{\"field\":\"source_record_id\"},{\"field\":\"attributes\"}]}')");
        }
        var fields=new SqliteResultReader(new ObjectMapper()).exportFields(database);
        assertEquals("clinvar",fields.get(0).path("resourceId").asText());
        assertTrue(fields.get(0).path("complete").asBoolean());
        assertTrue(fields.get(0).path("attributes").toString().contains("CLNSIG"));
        assertFalse(fields.get(1).path("complete").asBoolean());
        assertTrue(fields.get(1).path("attributes").toString().contains("AF_eas"));
        assertFalse(fields.get(1).path("attributes").toString().contains("\"attributes\""));
    }
}
