package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import com.fudan.sdfa.result.SummaryEccBuilder;
import com.fudan.sdfa.util.SdfaJarInvoker;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.*;
import org.springframework.transaction.support.SimpleTransactionStatus;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class TaskAdmissionTest {
    @TempDir Path root;
    final TaskRepository repository=mock(TaskRepository.class);
    final FileService files=mock(FileService.class);
    final ResultService results=mock(ResultService.class);
    final TaskAccessService access=mock(TaskAccessService.class);
    final DbnsfpContextService dbnsfp=mock(DbnsfpContextService.class);
    TaskService service(){
        var service=new TaskService(repository,files,mock(SdfaJarInvoker.class),mock(ApplicationEventPublisher.class),new ObjectMapper(),mock(SummaryEccBuilder.class),results,mock(AnnotationResourceService.class),access,mock(TaskStorageService.class),mock(LocalAnnotationService.class));
        ReflectionTestUtils.setField(service,"dbnsfp",dbnsfp);return service;
    }
    @Test void concurrentAdmissionCommitsBeforeReleasingSharedLock() throws Exception {
        Path input=Files.writeString(root.resolve("input.vcf"),"input");when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        var service=service();ReflectionTestUtils.setField(service,"maxQueuedTasks",1);
        AtomicInteger committed=new AtomicInteger(),commits=new AtomicInteger();ThreadLocal<Boolean> inserted=ThreadLocal.withInitial(()->false);
        when(repository.countByStatus(Task.TaskStatus.QUEUED)).thenAnswer(call->(long)committed.get());
        when(repository.save(any())).thenAnswer(call->{inserted.set(true);return call.getArgument(0);});
        PlatformTransactionManager manager=new PlatformTransactionManager(){
            public TransactionStatus getTransaction(TransactionDefinition definition){assertTrue(Thread.holdsLock(access));return new SimpleTransactionStatus();}
            public void commit(TransactionStatus status){assertTrue(Thread.holdsLock(access),"Queue admission lock must cover the commit boundary");if(inserted.get())committed.incrementAndGet();commits.incrementAndGet();inserted.remove();}
            public void rollback(TransactionStatus status){inserted.remove();}
        };
        service.configureTransactions(manager);
        var executor=Executors.newFixedThreadPool(2);var start=new CountDownLatch(1);
        try {
            List<Future<Boolean>> attempts=new ArrayList<>();for(int i=0;i<2;i++)attempts.add(executor.submit(()->{start.await();try{service.createTask(Task.TaskType.STANDARDIZE,List.of(input.toString()),Map.of());return true;}catch(org.springframework.web.server.ResponseStatusException full){assertEquals(429,full.getStatusCode().value());return false;}}));
            start.countDown();int accepted=0;for(var attempt:attempts)if(attempt.get(5,TimeUnit.SECONDS))accepted++;
            assertEquals(1,accepted);assertEquals(1,committed.get());assertEquals(1,commits.get());
        }finally{executor.shutdownNow();}
    }
    @Test void geneModelDefaultsArePersistedAndFlatResourcesRejectFlankSettings() throws Exception {
        Path input=Files.writeString(root.resolve("gene-input.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));when(files.validateSiteInput(any())).thenReturn(1L);
        when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        var service=service();var resources=(AnnotationResourceService)ReflectionTestUtils.getField(service,"annotationResourceService");
        var mapper=new ObjectMapper();var catalog=mapper.createArrayNode();catalog.addObject().put("id","gene").put("available",true).put("assembly","GRCh38").put("geneModelSchema","svevi-gene-rna/v2");
        when(resources.catalog()).thenReturn(catalog);
        var task=service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("annotation_resources",List.of("gene")));
        var parameters=mapper.readTree(task.getParameters());assertEquals(1000,parameters.path("gene_upstream_bp").asInt(-1));assertEquals(1000,parameters.path("gene_downstream_bp").asInt(-1));
        ((com.fasterxml.jackson.databind.node.ObjectNode)catalog.get(0)).remove("geneModelSchema");
        var error=assertThrows(IllegalArgumentException.class,()->service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("annotation_resources",List.of("gene"),"gene_upstream_bp",1000)));
        assertTrue(error.getMessage().contains("gene/RNA ECC"),error.getMessage());
    }
    @Test void geneFlankDistancesRejectInvalidValuesBeforeQueueAdmission() throws Exception {
        Path input=Files.writeString(root.resolve("gene-input.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        var service=service();
        for(Object value:List.of(-1,1000001,1.5,"1000",Double.NaN)){
            var error=assertThrows(IllegalArgumentException.class,()->service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("gene_upstream_bp",value)));
            assertTrue(error.getMessage().contains("gene_upstream_bp"),error.getMessage());
        }
        verify(repository,never()).save(any());
    }

    @Test void identifierResourcesAreAssemblyIndependentButRequireGeneAnnotations() throws Exception {
        Path input=Files.writeString(root.resolve("lookup.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        when(files.validateSiteInput(any())).thenReturn(1L);when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        var service=service();var resources=(AnnotationResourceService)ReflectionTestUtils.getField(service,"annotationResourceService");
        var catalog=new ObjectMapper().createArrayNode();
        catalog.addObject().put("id","gene").put("category","gene").put("assembly","GRCh37").put("available",true);
        catalog.addObject().put("id","hgnc").put("kind","lookup").put("category","lookup").put("assembly","Independent").put("available",true);
        when(resources.catalog()).thenReturn(catalog);
        assertNotNull(service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("assembly","GRCh37","annotation_resources",List.of("gene","hgnc"))));
        var error=assertThrows(IllegalArgumentException.class,()->service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("assembly","GRCh37","annotation_resources",List.of("hgnc"))));
        assertTrue(error.getMessage().contains("require a selected gene"),error.getMessage());
        ((com.fasterxml.jackson.databind.node.ObjectNode)catalog.get(1)).put("kind","interval");
        assertThrows(IllegalArgumentException.class,()->service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("assembly","GRCh37","annotation_resources",List.of("gene","hgnc"))));
    }

    @Test void eachPublicAdmissionPathPersistsCanonicalAssemblyAndRejectsMixedResources() throws Exception {
        Path input=Files.writeString(root.resolve("assemblies.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        when(files.validateSiteInput(any())).thenReturn(1L);
        when(files.uploadedRecordCount(any())).thenReturn(1L);
        when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        var service=service();var resources=(AnnotationResourceService)ReflectionTestUtils.getField(service,"annotationResourceService");
        var mapper=new ObjectMapper();var catalog=mapper.createArrayNode();
        for(String assembly:List.of("GRCh37","GRCh38","T2T-CHM13v2.0"))
            catalog.addObject().put("id",assembly).put("available",true).put("assembly",assembly);
        when(resources.catalog()).thenReturn(catalog);
        for(boolean fileIds:List.of(false,true))for(String assembly:List.of("GRCh37","GRCh38","T2T-CHM13v2.0")) {
            var parameters=Map.<String,Object>of("assembly",assembly.toLowerCase(Locale.ROOT),"annotation_resources",List.of(assembly),"engine_profile","local_custom");
            var task=fileIds?service.createTaskFromFileIds(Task.TaskType.ANNOTATE,List.of("upload"),parameters)
                :service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),parameters);
            var saved=mapper.readTree(task.getParameters());
            assertEquals(assembly,saved.path("assembly").asText());
            assertEquals("web_public",saved.path("engine_profile").asText());
            var mismatch=Map.<String,Object>of("assembly",assembly,"annotation_resources",List.of("GRCh37","GRCh38"));
            var error=assertThrows(IllegalArgumentException.class,()->{
                if(fileIds)service.createTaskFromFileIds(Task.TaskType.ANNOTATE,List.of("upload"),mismatch);
                else service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),mismatch);
            });
            assertTrue(error.getMessage().contains("assembly does not match"),error.getMessage());
        }
        for(String unsupported:List.of("hg19","hg38","CHM13","unknown",""))
            assertThrows(IllegalArgumentException.class,()->service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),
                Map.of("assembly",unsupported,"annotation_resources",List.of("GRCh38"))));
    }
    @Test void dbnsfpAndReportUseTheSamePreparedBedSnapshot() throws Exception {
        Path source=Files.writeString(root.resolve("input.bed"),"1\t0\t2\n1\t3\t5\n"),prepared=Files.writeString(root.resolve("prepared.bed"),"1\t0\t2\n");Path output=Files.createDirectory(root.resolve("output"));
        var task=Task.builder().id("task").taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.QUEUED).inputFiles(new ObjectMapper().writeValueAsString(List.of(source.toString()))).parameters("{\"annotation_resources\":[\"dbnsfp\"],\"dbnsfp_generation\":\"g\",\"input_record_count\":2}").build();
        when(repository.claimQueued(eq("task"),any(),any(),any())).thenReturn(1);when(repository.findById("task")).thenReturn(Optional.of(task));when(files.generateTaskOutputDirectory("task")).thenReturn(output);
        when(files.prepareAnnotationInput(eq(source),any(),anyLong(),eq(2L))).thenReturn(new FileService.AnnotationInput(prepared,2,1,true,"v1",0,0));
        var service=service();ReflectionTestUtils.setField(service,"localRepository",root.resolve("repository").toString());service.executeTask("task");
        verify(dbnsfp).annotate(prepared,output,"GRCh38");verify(results).convertBedToVcf(prepared,output.resolve("annotation-input.vcf"));verify(results,never()).convertBedToVcf(eq(source),any());assertEquals(Task.TaskStatus.COMPLETED,task.getStatus());
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(booleans = {true, false})
    void dbnsfpFailurePublishesOnlySuccessfulOrdinaryResults(boolean hasOrdinaryResource) throws Exception {
        Path source = Files.writeString(root.resolve("input.vcf"), """
                ##fileformat=VCFv4.2
                #CHROM	POS	ID	REF	ALT	QUAL	FILTER	INFO
                1	100	complex	N	<CSV>	.	PASS	SVTYPE=CSV;END=300;BKPS=DEL:50-100,DUP:50-200
                """);
        Path output = Files.createDirectory(root.resolve("results"));
        var mapper = new ObjectMapper();
        var task = Task.builder().id("task").taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.QUEUED)
                .inputFiles(mapper.writeValueAsString(List.of(source.toString())))
                .parameters(mapper.writeValueAsString(Map.of(
                        "annotation_resources", hasOrdinaryResource ? List.of("gene", "dbnsfp") : List.of("dbnsfp"),
                        "dbnsfp_generation", "g", "input_record_count", 1))).build();
        when(repository.claimQueued(eq("task"), any(), any(), any())).thenReturn(1);
        when(repository.findById("task")).thenReturn(Optional.of(task));
        when(files.generateTaskOutputDirectory("task")).thenReturn(output);
        when(files.getTaskOutputDirectory("task")).thenReturn(output);
        when(files.prepareAnnotationInput(eq(source), any(), anyLong(), eq(1L)))
                .thenReturn(new FileService.AnnotationInput(source, 1, 1, false, "complex", 0, 0));
        doThrow(new java.io.IOException("dbNSFP context requires one normalized subevent per input SV"))
                .when(dbnsfp).annotate(source, output, "GRCh38");

        service().executeTask("task");

        var state = new DbnsfpContextService(mapper, files).summary("task", List.of("v000000001"));
        assertEquals("FAILED", state.path("status").asText());
        assertEquals("GRCh38", state.path("assembly").asText());
        assertTrue(state.path("items").isEmpty());
        assertFalse(state.path("error").asText().isBlank());
        if (hasOrdinaryResource) {
            assertEquals(Task.TaskStatus.COMPLETED_WITH_ERRORS, task.getStatus());
            assertEquals(100, task.getProgressPercent());
            verify(results).generateReport(eq("task"), eq(source), isNull(), eq(output), anyMap());
        } else {
            assertEquals(Task.TaskStatus.FAILED, task.getStatus());
            verify(results, never()).generateReport(anyString(), any(), any(), any(), anyMap());
        }
    }

    @Test void newTasksCannotSelectDbnsfpEvenIfAnOldCatalogOffersIt() throws Exception {
        Path input=Files.writeString(root.resolve("dbnsfp.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        when(files.validateSiteInput(any())).thenReturn(1L);when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        var service=service();var resources=(AnnotationResourceService)ReflectionTestUtils.getField(service,"annotationResourceService");
        var mapper=new ObjectMapper();var catalog=mapper.createArrayNode();
        for(String assembly:List.of("GRCh38","GRCh37"))
            catalog.addObject().put("id","dbnsfp").put("assembly",assembly).put("available",true).put("generation","generation-"+assembly);
        when(resources.catalog()).thenReturn(catalog);
        for(String assembly:List.of("GRCh37","GRCh38")) {
            var error=assertThrows(IllegalArgumentException.class,()->service.createTask(Task.TaskType.ANNOTATE,
                    List.of(input.toString()),Map.of("assembly",assembly,"annotation_resources",List.of("dbnsfp"))));
            assertTrue(error.getMessage().contains("dbNSFP"));
        }
    }

    @Test void sameResourceIdAcrossAssembliesPinsTheMatchingPackageRatherThanTheLastCatalogEntry() throws Exception {
        Path input=Files.writeString(root.resolve("same-id.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        when(files.validateSiteInput(any())).thenReturn(1L);when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        var service=service();var resources=(AnnotationResourceService)ReflectionTestUtils.getField(service,"annotationResourceService");
        ReflectionTestUtils.setField(service,"localRepository",root.resolve("shared-repository").toString());
        var mapper=new ObjectMapper();var catalog=mapper.createArrayNode();
        for(String assembly:List.of("GRCh37","GRCh38","T2T-CHM13v2.0"))
            catalog.addObject().put("id","gene").put("assembly",assembly).put("available",true).put("packageDigest","package-"+assembly);
        when(resources.catalog()).thenReturn(catalog);
        for(String assembly:List.of("GRCh37","GRCh38","T2T-CHM13v2.0")) {
            var task=service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),Map.of("assembly",assembly,"annotation_resources",List.of("gene")));
            assertEquals("package-"+assembly,mapper.readTree(task.getParameters()).path("resource_packages").get(0).asText());
        }
    }

    @Test void ordinaryEccRejectsDuplicateCatalogIdsBeforeQueueingEvenAcrossAssemblies() throws Exception {
        Path input=Files.writeString(root.resolve("duplicate-ecc.vcf"),"input");
        when(files.resolveInputFiles(any(),any())).thenReturn(List.of(input.toString()));
        when(files.validateSiteInput(any())).thenReturn(1L);when(files.uploadedRecordCount(any())).thenReturn(1L);
        when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        var service=service();var resources=(AnnotationResourceService)ReflectionTestUtils.getField(service,"annotationResourceService");
        var catalog=new ObjectMapper().createArrayNode();
        catalog.addObject().put("id","gene").put("assembly","GRCh37").put("available",true);
        catalog.addObject().put("id","gene").put("assembly","GRCh38").put("available",true);
        when(resources.catalog()).thenReturn(catalog);
        for(boolean fileIds:List.of(false,true)) {
            var parameters=Map.<String,Object>of("assembly","GRCh37","annotation_resources",List.of("gene"));
            var error=assertThrows(IllegalArgumentException.class,()->{
                if(fileIds)service.createTaskFromFileIds(Task.TaskType.ANNOTATE,List.of("upload"),parameters);
                else service.createTask(Task.TaskType.ANNOTATE,List.of(input.toString()),parameters);
            });
            assertTrue(error.getMessage().contains("globally unique"),error.getMessage());
            assertTrue(error.getMessage().contains("gene"),error.getMessage());
        }
        verify(repository,never()).save(any());
    }

    @Test void sharedBedReportKeepsTheExactNormalizedSourceSnapshot() throws Exception {
        Path source=Files.writeString(root.resolve("source.bed"),"1\t99\t200\n");
        Path output=Files.createDirectory(root.resolve("shared-output"));
        var task=Task.builder().id("bed-task").taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.QUEUED)
            .inputFiles(new ObjectMapper().writeValueAsString(List.of(source.toString())))
            .parameters("{\"annotation_resources\":[\"interval\"],\"resource_packages\":[\"pinned\"],\"input_record_count\":1}").build();
        when(repository.claimQueued(eq("bed-task"),any(),any(),any())).thenReturn(1);
        when(repository.findById("bed-task")).thenReturn(Optional.of(task));when(files.generateTaskOutputDirectory("bed-task")).thenReturn(output);
        when(files.prepareAnnotationInput(eq(source),any(),anyLong(),eq(1L)))
            .thenReturn(new FileService.AnnotationInput(source,1,1,false,"bed",0,0));
        var service=service();ReflectionTestUtils.setField(service,"localRepository",root.resolve("repository").toString());
        var local=(LocalAnnotationService)ReflectionTestUtils.getField(service,"localAnnotation");
        doAnswer(call->{Files.writeString(output.resolve("input-variants.jsonl.gz"),"normalized snapshot");return null;})
            .when(local).annotate(eq(source),eq(output),any(),any());
        service.executeTask("bed-task");
        verify(results).generateReport(eq("bed-task"),eq(source),any(),eq(output),any());
        verify(results,never()).convertBedToVcf(any(),any());
        assertEquals(Task.TaskStatus.COMPLETED,task.getStatus());
    }
}
