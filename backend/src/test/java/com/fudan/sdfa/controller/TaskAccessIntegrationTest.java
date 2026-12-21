package com.fudan.sdfa.controller;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import com.fudan.sdfa.service.TaskAccessService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import static org.junit.jupiter.api.Assertions.*;

// Access/persistence checks must not depend on this developer machine's disk utilization.
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:task-access-test;DB_CLOSE_DELAY=-1","spring.jpa.hibernate.ddl-auto=create-drop","sdfa.queue-poll-interval-ms=3600000","sdfa.cleanup-interval-ms=3600000","sdfa.disk-high-watermark=1.0","sdfa.disk-critical-watermark=1.0","svlink.limits.disk-high-watermark=1.0","svlink.limits.disk-critical-watermark=1.0"})
@AutoConfigureMockMvc
class TaskAccessIntegrationTest {
    static final Path directory=createDirectory();
    static Path createDirectory(){try{return Files.createTempDirectory("sdfa-access-test-");}catch(java.io.IOException e){throw new java.io.UncheckedIOException(e);}}
    @DynamicPropertySource static void properties(DynamicPropertyRegistry registry){registry.add("sdfa.result-dir",()->directory.resolve("results").toString());registry.add("sdfa.upload-dir",()->directory.resolve("uploads").toString());}
    @Autowired MockMvc mvc;
    @Autowired TaskRepository repository;
    @Autowired TaskAccessService access;
    @Autowired com.fudan.sdfa.service.TaskExportService exports;

    @Test void preparedExportExpiresOnHttpReadsAndKeepsAnAdmittedTransferIntact() throws Exception {
        var task = repository.save(Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.COMPLETED)
                .createdAt(LocalDateTime.now()).completedAt(LocalDateTime.now()).build());
        String exportId = java.util.UUID.randomUUID().toString();
        Path export = Files.createDirectories(directory.resolve("results").resolve(task.getId()).resolve("exports").resolve(exportId));
        Path artifact = Files.writeString(export.resolve("artifact.json"), "{}");
        new com.fasterxml.jackson.databind.ObjectMapper().writeValue(export.resolve("status.json").toFile(), java.util.Map.of(
                "taskId", task.getId(), "exportId", exportId, "status", "COMPLETED", "fileName", "artifact.json",
                "expiresAt", java.time.Instant.now().minusSeconds(30).toString()));
        String path = "/api/v1/tasks/" + task.getId() + "/exports/" + exportId;
        try (var admitted = access.lease(task.getId()); var input = Files.newInputStream(artifact)) {
            mvc.perform(get(path)).andExpect(status().isOk()).andExpect(jsonPath("$.status").value("EXPIRED"))
                    .andExpect(jsonPath("$.downloadUrl").doesNotExist())
                    .andExpect(jsonPath("$.artifactCleanupPending").doesNotExist());
            mvc.perform(get(path + "/data")).andExpect(status().isGone());
            mvc.perform(get(path + "/download")).andExpect(status().isGone());
            exports.cleanup();
            assertTrue(Files.isRegularFile(artifact));
            assertArrayEquals(new byte[]{'{', '}'}, input.readAllBytes());
        }
        exports.cleanup();
        assertFalse(Files.exists(artifact));
    }

    @Test void streamedExportUsesGzipResponseWithoutCreatingExportDirectory() throws Exception {
        Task task=Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.COMPLETED).createdAt(LocalDateTime.now()).completedAt(LocalDateTime.now()).build();
        task=repository.save(task);
        Path taskDirectory=directory.resolve("results").resolve(task.getId());Files.createDirectories(taskDirectory);
        Path database=taskDirectory.resolve("results.sqlite");
        try(var connection=java.sql.DriverManager.getConnection("jdbc:sqlite:"+database)) {
            var statement=connection.createStatement();
            statement.execute("CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL)");
            statement.execute("CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,resource_id TEXT,resource TEXT,record_id TEXT,json TEXT)");
            statement.execute("CREATE TABLE hits(variant_key TEXT,record_key TEXT,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,metric_status TEXT,type_match INTEGER,retained INTEGER)");
            statement.execute("INSERT INTO variants VALUES('v1',1,'sv1','1',100,200,'DEL',101,0.1)");
        }
        String path="/api/v1/tasks/"+task.getId()+"/exports/stream";
        var pending=mvc.perform(get(path).param("kind","variants")).andExpect(request().asyncStarted()).andReturn();
        String requestId=pending.getResponse().getHeader("X-Request-ID");
        assertNotNull(requestId);assertDoesNotThrow(()->java.util.UUID.fromString(requestId));
        var response=mvc.perform(asyncDispatch(pending)).andExpect(status().isOk()).andExpect(header().doesNotExist("Content-Encoding")).andExpect(header().string("Content-Type","application/gzip")).andReturn().getResponse();
        assertEquals(requestId,response.getHeader("X-Request-ID"));
        try(var gzip=new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(response.getContentAsByteArray()))) {
            String text=new String(gzip.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
            assertTrue(text.contains("variantKey\tid\tchrom"));assertTrue(text.contains("v1\tsv1\t1\t100"));
        }
        assertFalse(Files.exists(taskDirectory.resolve("exports")));
    }

    @Test void streamedExportRejectsInvalidFiltersBeforeStartingAsyncResponse() throws Exception {
        Task task=Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.COMPLETED).createdAt(LocalDateTime.now()).completedAt(LocalDateTime.now()).build();
        task=repository.save(task);
        Path taskDirectory=directory.resolve("results").resolve(task.getId());Files.createDirectories(taskDirectory);
        Path database=taskDirectory.resolve("results.sqlite");
        try(var connection=java.sql.DriverManager.getConnection("jdbc:sqlite:"+database)) {
            connection.createStatement().execute("CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL)");
        }
        String path="/api/v1/tasks/"+task.getId()+"/exports/stream";
        mvc.perform(get(path).param("minLength","not-a-number")).andExpect(status().isBadRequest());
    }

    @Test void nativeFormStreamsSelectedAggregatedColumnsAndResourceRecords() throws Exception {
        Task task=repository.save(Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.COMPLETED).createdAt(LocalDateTime.now()).completedAt(LocalDateTime.now()).build());
        Path taskDirectory=Files.createDirectories(directory.resolve("results").resolve(task.getId()));
        try(var c=java.sql.DriverManager.getConnection("jdbc:sqlite:"+taskDirectory.resolve("results.sqlite"))) {
            var s=c.createStatement();
            s.execute("CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL)");
            s.execute("CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,resource_id TEXT,resource TEXT,record_id TEXT,json TEXT)");
            s.execute("CREATE TABLE resources(resource_id TEXT,json TEXT)");
            s.execute("CREATE TABLE hits(variant_key TEXT,record_key TEXT,retained INTEGER)");
            s.execute("INSERT INTO variants VALUES('v1',1,'sv1','1',100,200,'DEL',101,NULL),('v2',2,'sv2','1',300,400,'DEL',101,NULL)");
            s.execute("INSERT INTO resources VALUES('gnomad_sv','{\"label\":\"gnomAD\",\"exportAttributes\":[\"AF\"]}')");
            s.execute("INSERT INTO reference_records VALUES('r1','gnomad_sv','gnomAD','known1','{\"recordId\":\"known1\",\"sourceEccRow\":1,\"referenceCoordinates\":{\"chrom\":\"1\",\"start\":90,\"end\":210},\"referenceType\":\"DEL\",\"parsedAttributes\":{\"AF\":\"0.1\"}}'),('r2','gnomad_sv','gnomAD','known2','{\"recordId\":\"known2\",\"sourceEccRow\":2,\"referenceCoordinates\":{\"chrom\":\"1\",\"start\":95,\"end\":205},\"referenceType\":\"DEL\",\"parsedAttributes\":{\"AF\":\"0.3\"}}')");
            s.execute("INSERT INTO hits VALUES('v1','r1',1),('v1','r2',1)");
        }
        String path="/api/v1/tasks/"+task.getId()+"/exports/stream";
        String body="{\"kind\":\"variants\",\"format\":\"tsv\",\"columns\":[\"id\"],\"filters\":{\"annotatedOnly\":true},\"annotationColumns\":[{\"resourceId\":\"gnomad_sv\",\"attribute\":\"AF\"}],\"separator\":\"|\"}";
        var pending=mvc.perform(post(path).contentType("application/x-www-form-urlencoded").param("request",body)).andExpect(request().asyncStarted()).andReturn();
        var response=mvc.perform(asyncDispatch(pending)).andExpect(status().isOk()).andExpect(header().string("Content-Type","application/gzip")).andExpect(header().string("Content-Disposition",org.hamcrest.Matchers.containsString(".tsv.gz"))).andReturn().getResponse();
        try(var gzip=new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(response.getContentAsByteArray()))) {
            assertEquals("id\tgnomAD@AF\nsv1\t0.1|0.3\n",new String(gzip.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8));
        }
        body="{\"kind\":\"references\",\"columns\":[],\"filters\":{\"variantKey\":\"v1\",\"resource\":\"gnomad_sv\"}}";
        pending=mvc.perform(post(path).contentType("application/json").content(body)).andExpect(request().asyncStarted()).andReturn();
        response=mvc.perform(asyncDispatch(pending)).andExpect(status().isOk()).andReturn().getResponse();
        try(var gzip=new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(response.getContentAsByteArray()))) {
            String text=new String(gzip.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
            assertEquals("variantKey\trecordKey\tresource\trecordId\tgnomAD@ID\tgnomAD@CHROM\tgnomAD@START\tgnomAD@END\tgnomAD@SVTYPE\tgnomAD@AF\n"
                    + "v1\tr1\tgnomAD\tknown1\tknown1\t1\t90\t210\tDEL\t0.1\n"
                    + "v1\tr2\tgnomAD\tknown2\tknown2\t1\t95\t205\tDEL\t0.3\n",text);
            assertFalse(text.contains("referenceAttributes"));assertFalse(text.contains("parsedAttributes"));assertFalse(text.contains("sv2"));
        }
        assertFalse(Files.exists(taskDirectory.resolve("exports")));
    }

    @Test void uploadedFileSubmissionPersistsTaskBeforeClearingUploadContext() throws Exception {
        var file=new org.springframework.mock.web.MockMultipartFile("file","demo.vcf","text/plain",
                ("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t100\tdemo\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=110\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        var mapper=new com.fasterxml.jackson.databind.ObjectMapper();
        var uploaded=mvc.perform(multipart("/api/v1/files/upload").file(file)).andExpect(status().isCreated()).andReturn().getResponse();
        var u=mapper.readTree(uploaded.getContentAsString());
        String id=u.path("fileId").asText(),uploadToken=u.path("accessToken").asText();
        assertFalse(id.isBlank());assertFalse(uploadToken.isBlank());
        var body=mapper.writeValueAsString(java.util.Map.of("inputFileIds",java.util.List.of(id),"uploadTokens",java.util.Map.of(id,uploadToken),"parameters",java.util.Map.of("assembly","GRCh38","_request_id","spoofed")));
        var submitted=mvc.perform(post("/api/v1/tasks/standardize").contentType("application/json").content(body)).andExpect(status().isCreated()).andReturn().getResponse();
        var task=mapper.readTree(submitted.getContentAsString());String taskId=task.path("taskId").asText();
        assertTrue(task.path("accessToken").isMissingNode() || task.path("accessToken").isNull(), "Task submission returns only the task ID, not a task access token");
        assertTrue(repository.findById(taskId).isPresent(),"Returned task ID must be committed despite upload claim clearing the persistence context");
        assertEquals(submitted.getHeader("X-Request-ID"),mapper.readTree(repository.findById(taskId).orElseThrow().getParameters()).path("_request_id").asText());
        mvc.perform(get("/api/v1/tasks/"+taskId)).andExpect(status().isOk());
    }

    @Test void taskIdAllowsMonitoringAndDownloadsButTaskMutationsAreForbidden() throws Exception {
        Task task=Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.COMPLETED).createdAt(LocalDateTime.now()).completedAt(LocalDateTime.now()).build();
        task=repository.save(task);String path="/api/v1/tasks/"+task.getId();
        Path output=directory.resolve("results").resolve(task.getId());Files.createDirectories(output.resolve("export/assets"));
        Files.writeString(output.resolve("export/index.html"),"<html><script src=assets/app.js></script></html>");
        Files.writeString(output.resolve("export/assets/app.js"),"window.ready=true;");
        Files.writeString(output.resolve("input.vcf"),"private input");
        Files.createSymbolicLink(output.resolve("export/input-link.vcf"), output.resolve("input.vcf"));
        mvc.perform(get(path)).andExpect(status().isOk()).andExpect(jsonPath("$.accessToken").doesNotExist());
        mvc.perform(get(path+"/export/html")).andExpect(status().isOk());
        var pending=mvc.perform(get(path+"/export/html/download")).andExpect(request().asyncStarted()).andReturn();
        var report=mvc.perform(asyncDispatch(pending)).andExpect(status().isOk()).andExpect(header().string("Content-Type","application/zip")).andReturn().getResponse();
        var entries=new java.util.HashSet<String>();
        try(var zip=new java.util.zip.ZipInputStream(new java.io.ByteArrayInputStream(report.getContentAsByteArray()))) {
            java.util.zip.ZipEntry entry;while((entry=zip.getNextEntry())!=null)entries.add(entry.getName());
        }
        assertEquals(java.util.Set.of("index.html","assets/app.js"),entries);
        assertFalse(Files.exists(output.resolve("report.zip")),"HTML downloads must not create another archive on disk");
        mvc.perform(get(path+"/download").param("includeSensitive","true")).andExpect(status().isForbidden());
        mvc.perform(post(path+"/keep").contentType("application/json").content("{\"days\":15}")).andExpect(status().isForbidden());
        mvc.perform(delete(path).header("X-Task-Token","legacy-token")).andExpect(status().isForbidden());
        mvc.perform(delete(path+"/exports/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")).andExpect(status().isForbidden());
        mvc.perform(post(path+"/exports/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/cancel")).andExpect(status().isForbidden());
        mvc.perform(post(path+"/access-session")).andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/tasks/stats")).andExpect(status().isForbidden());
    }
    @Test void unknownAndExpiredTasksHaveNoResultAccess() throws Exception {
        mvc.perform(get("/api/v1/tasks/unknown-task")).andExpect(status().isNotFound());
        Task task=repository.save(Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.EXPIRED)
                .createdAt(LocalDateTime.now()).build());
        String path="/api/v1/tasks/"+task.getId();
        mvc.perform(get(path)).andExpect(status().isOk()).andExpect(jsonPath("$.status").value("EXPIRED"));
        mvc.perform(get(path+"/download")).andExpect(status().isGone());
        mvc.perform(get(path+"/export/html/download")).andExpect(status().isGone());
        mvc.perform(post(path+"/exports").contentType("application/json").content("{}"))
                .andExpect(status().isGone());
    }

}
