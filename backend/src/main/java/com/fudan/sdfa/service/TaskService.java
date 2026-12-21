package com.fudan.sdfa.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.JsonNode;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.entity.Task.TaskStatus;
import com.fudan.sdfa.entity.Task.TaskType;
import com.fudan.sdfa.exception.SdfaException;
import com.fudan.sdfa.repository.TaskRepository;
import com.fudan.sdfa.util.SdfaJarInvoker;
import com.fudan.sdfa.result.SummaryEccBuilder;
import com.fudan.sdfa.config.SvlinkLimitsProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import com.fudan.sdfa.util.LogContext;
import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.context.ApplicationEventPublisher;

import java.io.IOException;
import java.io.InputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

@Service
public class TaskService {

    private static final Logger log = LoggerFactory.getLogger(TaskService.class);
    private static final TypeReference<Map<String, Object>> PARAMETERS_TYPE =
            new TypeReference<Map<String, Object>>() {};

    private final TaskRepository taskRepository;
    private final FileService fileService;
    private final SdfaJarInvoker sdfaJarInvoker;
    private final ApplicationEventPublisher eventPublisher;
    private final ObjectMapper objectMapper;
    private final SummaryEccBuilder summaryEccBuilder;
    private final ResultService resultService;
    private final AnnotationResourceService annotationResourceService;
    private final TaskAccessService taskAccess;
    private final TaskStorageService storage;
    private final LocalAnnotationService localAnnotation;
    @Value("${sdfa.local-repository:}") private String localRepository;
    @Value("${sdfa.local-cli:../tools/local/svlink_local/cli.py}") private String localCli;
    @Value("${sdfa.report-python:python3}") private String localPython;
    private final SvlinkLimitsProperties limits;
    private int maxQueuedTasks;
    private long maxInputRecords;
    @org.springframework.beans.factory.annotation.Autowired private DbnsfpContextService dbnsfp;

    @org.springframework.beans.factory.annotation.Autowired
    public TaskService(TaskRepository taskRepository, FileService fileService,
                       SdfaJarInvoker sdfaJarInvoker, ApplicationEventPublisher eventPublisher,
                       ObjectMapper objectMapper, SummaryEccBuilder summaryEccBuilder,
                       ResultService resultService, AnnotationResourceService annotationResourceService,
                       TaskAccessService taskAccess,TaskStorageService storage,LocalAnnotationService localAnnotation,
                       SvlinkLimitsProperties limits) {
        this.taskRepository = taskRepository;
        this.fileService = fileService;
        this.sdfaJarInvoker = sdfaJarInvoker;
        this.eventPublisher = eventPublisher;
        this.objectMapper = objectMapper;
        this.summaryEccBuilder = summaryEccBuilder;
        this.resultService = resultService;
        this.annotationResourceService = annotationResourceService;
        this.taskAccess=taskAccess;this.storage=storage;this.localAnnotation=localAnnotation;
        this.limits=limits; this.maxQueuedTasks=limits.getMaxQueuedTasks(); this.maxInputRecords=limits.getMaxInputRecords();
    }

    public TaskService(TaskRepository repository, FileService files, SdfaJarInvoker invoker, ApplicationEventPublisher publisher, ObjectMapper mapper, SummaryEccBuilder builder, ResultService results, AnnotationResourceService resources, TaskAccessService access, TaskStorageService storage, LocalAnnotationService local) { this(repository,files,invoker,publisher,mapper,builder,results,resources,access,storage,local,new SvlinkLimitsProperties()); }

    private TransactionTemplate admissionTransaction;
    @org.springframework.beans.factory.annotation.Autowired
    public void configureTransactions(PlatformTransactionManager manager) {
        admissionTransaction=new TransactionTemplate(manager);
        admissionTransaction.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
    }
    private Task admit(java.util.function.Supplier<Task> submission) {
        synchronized(taskAccess) {
            // Commit before releasing admission: a following count must see this row.
            Task task = admissionTransaction==null?submission.get():admissionTransaction.execute(status->submission.get());
            log.info("event=task_submitted taskId={} type={} status={}", task.getId(), task.getTaskType(), task.getStatus());
            return task;
        }
    }
    public Task createTask(TaskType taskType, List<String> inputFiles, Map<String, Object> parameters) {
        List<String> resolvedFiles = fileService.resolveInputFiles(null, inputFiles);
        return admit(()->createResolvedTask(taskType, resolvedFiles, parameters, -1, true));
    }

    public Task createTaskFromFileIds(TaskType taskType, List<String> fileIds,
                                      Map<String, Object> parameters) {
        List<String> resolvedFiles = fileService.resolveInputFiles(fileIds, null);
        long recordCount = taskType == TaskType.ANNOTATE ? fileService.uploadedRecordCount(fileIds) : -1;
        return admit(()->{
            Task task=createResolvedTask(taskType, resolvedFiles, parameters, recordCount, recordCount < 0);
            fileService.assignUploads(fileIds,task.getId());
            return task;
        });
    }

    private Task createResolvedTask(TaskType taskType, List<String> inputFiles,
                                    Map<String, Object> parameters, long recordCount, boolean validateContent) {
        validateScope(taskType, parameters);
        Object selected = parameters == null ? null : parameters.get("annotation_resources");
        if (selected instanceof List<?> ids && ids.stream().anyMatch(id ->
                String.valueOf(id).toLowerCase(java.util.Locale.ROOT).contains("dbnsfp")))
            throw new IllegalArgumentException("dbNSFP is unavailable for new annotation tasks");
        if(taskRepository.countByStatus(TaskStatus.QUEUED)>=maxQueuedTasks){
            log.warn("event=capacity_rejected budget=computation_queue limit={}",maxQueuedTasks);
            throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.TOO_MANY_REQUESTS,"The computation queue is full; retry later");
        }
        long validatedRecords=validateInputs(taskType, inputFiles, validateContent);
        if(recordCount<0)recordCount=validatedRecords;
        try {
            Map<String,JsonNode> snapshot=taskType==TaskType.ANNOTATE?validateAnnotationSelection(parameters):Map.of();
            Map<String, Object> taskParameters = new HashMap<>(parameters == null ? Map.of() : parameters);
            taskParameters.remove("_request_id");
            if (MDC.get("requestId") != null) taskParameters.put("_request_id", MDC.get("requestId"));
            taskParameters.remove("resource_packages");
            taskParameters.remove("dbnsfp_generation");
            if(taskType==TaskType.ANNOTATE) {
                taskParameters.put("assembly",canonicalAssembly(parameters));
                taskParameters.put("engine_profile","web_public");
                Map<String,JsonNode> indexed=snapshot;
                List<String> packages=new ArrayList<>();
                for(Object id:(List<?>)taskParameters.get("annotation_resources")){JsonNode item=indexed.get(String.valueOf(id));if(item!=null&&item.has("packageDigest"))packages.add(item.path("packageDigest").asText());}
                if(!packages.isEmpty())taskParameters.put("resource_packages",packages);
                boolean geneModel=((List<?>)taskParameters.get("annotation_resources")).stream()
                        .anyMatch(id->indexed.get(String.valueOf(id)).path("geneModelSchema").asText().startsWith("svevi-gene-rna/"));
                if(geneModel)for(String key:List.of("gene_upstream_bp","gene_downstream_bp"))
                    taskParameters.put(key,((Number)taskParameters.getOrDefault(key,1000)).intValue());
            }
            if (recordCount > 0) {
                taskParameters.put("input_record_count", recordCount);
                taskParameters.put("queue_weight", recordCount > 25000 ? 2 : 1);
            }
            Task task = Task.builder()
                    .taskType(taskType)
                    .status(TaskStatus.QUEUED)
                    .inputFiles(objectMapper.writeValueAsString(inputFiles))
                    .parameters(objectMapper.writeValueAsString(taskParameters))
                    .progressPercent(0)
                    .createdAt(LocalDateTime.now())
                    .warningMessage(taskType==TaskType.ANNOTATE && recordCount>maxInputRecords ? "Input contains "+recordCount+" SV records; annotation will use the first "+maxInputRecords+"." : null)
                    .build();
            task = taskRepository.save(task);
            if(taskType==TaskType.ANNOTATE&&localRepository!=null&&!localRepository.isBlank()&&taskParameters.get("resource_packages") instanceof List<?> digests) {
                String pinnedOwner=task.getId();localAnnotation.reserve(pinnedOwner,digests.stream().map(String::valueOf).toList());
                if(org.springframework.transaction.support.TransactionSynchronizationManager.isSynchronizationActive())org.springframework.transaction.support.TransactionSynchronizationManager.registerSynchronization(new org.springframework.transaction.support.TransactionSynchronization(){
                    @Override public void afterCompletion(int status){if(status!=STATUS_COMMITTED)try{localAnnotation.release(pinnedOwner);}catch(IOException error){log.error("Unable to release rolled-back task reference pins",error);}}
                });
            }
            return task;
        } catch (IOException e) {
            throw new SdfaException("Unable to save task parameters", e);
        }
    }

    private void validateScope(TaskType taskType, Map<String,Object> parameters) {
        if (taskType == TaskType.GWAS) throw new IllegalArgumentException("GWAS and family inputs are disabled in this release");
        if (parameters != null && parameters.keySet().stream().anyMatch(key ->
                key.toLowerCase(java.util.Locale.ROOT).matches(".*(pedigree|ped_path|fam_path|family_file).*")))
            throw new IllegalArgumentException("FAM/PED inputs are disabled");
        if(parameters!=null)for(String key:List.of("gene_upstream_bp","gene_downstream_bp"))if(parameters.containsKey(key)){
            Object value=parameters.get(key);
            if(!(value instanceof Number number)||!Double.isFinite(number.doubleValue())||number.doubleValue()!=Math.rint(number.doubleValue())||number.doubleValue()<0||number.doubleValue()>1000000)
                throw new IllegalArgumentException(key+" must be an integer from 0 to 1000000 bp");
            if(localRepository!=null&&!localRepository.isBlank())throw new IllegalArgumentException("Gene flank settings currently require the gene/RNA ECC engine");
        }
    }

    private String canonicalAssembly(Map<String,Object> parameters) {
        String requested=parameters==null||parameters.get("assembly")==null?"GRCh38":String.valueOf(parameters.get("assembly"));
        for(String assembly:List.of("GRCh37","GRCh38","T2T-CHM13v2.0"))
            if(assembly.equalsIgnoreCase(requested))return assembly;
        throw new IllegalArgumentException("Unsupported input assembly; choose GRCh37, GRCh38 or T2T-CHM13v2.0");
    }

    private Map<String,JsonNode> validateAnnotationSelection(Map<String, Object> parameters) throws IOException {
        String assembly=canonicalAssembly(parameters);
        Object value = parameters == null ? null : parameters.get("annotation_resources");
        if (!(value instanceof List<?>) || ((List<?>) value).isEmpty())
            throw new IllegalArgumentException("Select at least one available annotation resource");
        Map<String, JsonNode> byId = new HashMap<>();
        for (JsonNode resource : annotationResourceService.catalog()) {
            String id=resource.path("id").asText();
            if(byId.containsKey(id)&&(localRepository==null||localRepository.isBlank()))
                throw new IllegalArgumentException("Ordinary ECC catalogs require globally unique resource IDs across assemblies; duplicate ID: "+id+". Ask the administrator to assign distinct resource IDs.");
            if(!byId.containsKey(id)||assembly.equalsIgnoreCase(resource.path("assembly").asText()))byId.put(id,resource);
        }
        for (Object id : (List<?>) value) {
            JsonNode resource = byId.get(String.valueOf(id));
            if (resource == null) throw new IllegalArgumentException("Unknown annotation resource: " + id);
            if (!resource.path("available").asBoolean())
                throw new IllegalArgumentException("Annotation resource unavailable: " + resource.path("label").asText(id.toString()));
            if (!assembly.equalsIgnoreCase(resource.path("assembly").asText())
                    && !(resource.path("kind").asText().equals("lookup") && resource.path("assembly").asText().equals("Independent")))
                throw new IllegalArgumentException("Annotation resource assembly does not match " + assembly + ": " + id);
        }
        boolean geneModel=((List<?>)value).stream().anyMatch(id->byId.get(String.valueOf(id))
                .path("geneModelSchema").asText().startsWith("svevi-gene-rna/"));
        boolean lookup=((List<?>)value).stream().anyMatch(id->byId.get(String.valueOf(id)).path("kind").asText().equals("lookup"));
        boolean geneSelected=((List<?>)value).stream().anyMatch(id->byId.get(String.valueOf(id)).path("category").asText().equals("gene"));
        if(lookup&&!geneSelected)throw new IllegalArgumentException("Identifier resources require a selected gene/transcript annotation resource");
        if(!geneModel&&(parameters.containsKey("gene_upstream_bp")||parameters.containsKey("gene_downstream_bp")))
            throw new IllegalArgumentException("Gene flank settings require a selected gene/RNA ECC resource");
        return byId;
    }

    public void executeTask(String taskId) {
        try (var scope = LogContext.task(taskId)) { executeTaskInContext(taskId); }
    }

    private void executeTaskInContext(String taskId) {
        long started = System.nanoTime();
        long stageStarted = started;
        String stage = "claim";
        Task task;
        synchronized(taskAccess) {
            if(taskRepository.claimQueued(taskId,LocalDateTime.now(),TaskStatus.QUEUED,TaskStatus.RUNNING)!=1)return;
            task = taskRepository.findById(taskId).orElseThrow();
        }

        try {
            List<String> inputFiles = objectMapper.readValue(task.getInputFiles(),
                    new TypeReference<List<String>>() {});
            Map<String, Object> parameters = objectMapper.readValue(task.getParameters(), PARAMETERS_TYPE);
            Object requestId = parameters.get("_request_id");
            if (requestId instanceof String id && id.matches("[a-f0-9-]{36}")) MDC.put("requestId", id);
            log.info("event=task_started type={} queueWaitMs={} resourceCount={} resourceThreads={} javaHeap={}",
                    task.getTaskType(), task.getCreatedAt() == null ? -1 : Math.max(0, java.time.Duration.between(task.getCreatedAt(), LocalDateTime.now()).toMillis()),
                    annotationResources(parameters).length, limits.getMaxResourceThreads(), limits.getJavaMaxHeap());
            stage = "prepare_input"; stageStarted = System.nanoTime();
            validateScope(task.getTaskType(), parameters);
            Path outputDirectory = fileService.generateTaskOutputDirectory(task.getId());
            String outputFile = outputDirectory.resolve("result.sdf").toString();
            Path reportInput = null;
            boolean dbnsfpFailed = false;
            storage.checkpoint(taskId);

            if (task.getTaskType() != TaskType.ANNOTATE) summaryEccBuilder.buildIfVcf(inputFiles, outputDirectory.resolve("summary.ecc"));
            storage.checkpoint(taskId);

            if (task.getTaskType() == TaskType.STANDARDIZE) {
                for (int i = 0; i < inputFiles.size(); i++) {
                    String standardizeInput = inputFiles.get(i);
                    if (isBed(standardizeInput)) {
                        Path converted = outputDirectory.resolve("standardize-input-" + (i + 1) + ".vcf");
                        resultService.convertBedToVcf(Paths.get(standardizeInput), converted);
                        standardizeInput = converted.toString();
                    }
                    Path legacyInput = outputDirectory.resolve("standardize-sdfa-input-" + (i + 1) + ".vcf");
                    fileService.prepareSdfaVcf(Paths.get(standardizeInput), legacyInput);
                    standardizeInput = legacyInput.toString();
                    outputFile = outputDirectory.resolve(inputFiles.size() == 1
                            ? "result.sdf" : "result-" + String.format("%02d", i + 1) + ".sdf").toString();
                    sdfaJarInvoker.convertToSDF(standardizeInput, outputFile, parameters);
                    updateProgress(taskId, 10 + (int) ((i + 1) * 80.0 / inputFiles.size()));
                }
                if (inputFiles.size() > 1) {
                    Map<String, Object> manifest = new HashMap<>();
                    manifest.put("operation", "STANDARDIZE");
                    List<Map<String, String>> outputs = new ArrayList<>();
                    for (int i = 0; i < inputFiles.size(); i++) {
                        Path inputPath = Paths.get(inputFiles.get(i));
                        Path outputPath = outputDirectory.resolve("result-" + String.format("%02d", i + 1) + ".sdf");
                        outputs.add(Map.of("input", inputPath.getFileName().toString(), "inputSha256", sha256(inputPath),
                                "output", outputPath.getFileName().toString(), "outputSha256", sha256(outputPath)));
                    }
                    manifest.put("outputs", outputs);
                    manifest.put("parameters", parameters == null ? Map.of() : parameters);
                    Files.writeString(outputDirectory.resolve("standardize-manifest.json"), objectMapper.writeValueAsString(manifest));
                    outputFile = outputDirectory.resolve("standardize-manifest.json").toString();
                }
            } else if (task.getTaskType() == TaskType.MERGE) {
                List<String> mergeInputs = new ArrayList<>();
                for (int i = 0; i < inputFiles.size(); i++) {
                    String source = inputFiles.get(i);
                    if (isBed(source)) {
                        Path converted = outputDirectory.resolve("merge-input-" + (i + 1) + ".vcf");
                        resultService.convertBedToVcf(Paths.get(source), converted);
                        source = converted.toString();
                    }
                    if (isVcf(source)) {
                        Path legacyInput = outputDirectory.resolve("merge-sdfa-input-" + (i + 1) + ".vcf");
                        fileService.prepareSdfaVcf(Paths.get(source), legacyInput);
                        source = legacyInput.toString();
                        Path sdf = outputDirectory.resolve("merge-input-" + (i + 1) + ".sdf");
                        sdfaJarInvoker.convertToSDF(source, sdf.toString(), parameters);
                        source = sdf.toString();
                    }
                    mergeInputs.add(source);
                }
                sdfaJarInvoker.mergeSDF(mergeInputs.toArray(new String[mergeInputs.size()]), outputFile, parameters);
                updateProgress(taskId, 90);
            } else if (task.getTaskType() == TaskType.ANNOTATE) {
                String[] selectedResources = annotationResources(parameters);
                boolean withDbnsfp=java.util.Arrays.asList(selectedResources).contains("dbnsfp");
                String[] resources=java.util.Arrays.stream(selectedResources).filter(id->!id.equals("dbnsfp")).toArray(String[]::new);
                Path sourcePath=Paths.get(inputFiles.get(0));
                Path truncatedTarget=outputDirectory.resolve(isBed(sourcePath.toString())?"annotation-input-truncated.bed":"annotation-input-truncated.vcf");
                long originalRecordCount=((Number)parameters.getOrDefault("input_record_count",-1L)).longValue();
                FileService.AnnotationInput prepared=fileService.prepareAnnotationInput(sourcePath, truncatedTarget, maxInputRecords,originalRecordCount);
                String annotationInput = prepared.path().toString();
                reportInput=Paths.get(annotationInput);
                Map<String,Object> inputFiltering=new LinkedHashMap<>();
                inputFiltering.put("originalRecords",prepared.totalRecords());
                inputFiltering.put("consideredRecords",Math.min(prepared.totalRecords(),maxInputRecords));
                inputFiltering.put("annotatedRecords",prepared.keptRecords());
                inputFiltering.put("limit",maxInputRecords);
                inputFiltering.put("lastIncludedSvId",prepared.lastIncludedId());
                inputFiltering.put("removedByLength",prepared.removedByLength());
                inputFiltering.put("skippedByRecordLimit",Math.max(0,prepared.totalRecords()-maxInputRecords));
                inputFiltering.put("maxSvLengthBp",limits.getMaxSvLengthBp());
                inputFiltering.put("removedByInvalidInterval",prepared.removedByInvalidInterval());
                inputFiltering.put("filteredVcfRecordsAvailable",isVcf(sourcePath.toString()));
                inputFiltering.put("order","first_n_then_invalid_interval_then_length_filter");
                Files.writeString(outputDirectory.resolve("input-filtering.json"),objectMapper.writeValueAsString(inputFiltering));
                if(prepared.truncated()) {
                    Files.writeString(outputDirectory.resolve("input-truncation.json"),objectMapper.writeValueAsString(inputFiltering));
                }
                if(prepared.truncated() || prepared.removedByLength()>0 || prepared.removedByInvalidInterval()>0) {
                    task.setWarningMessage("Input contained "+prepared.totalRecords()+" SV records. Selected the first "+Math.min(prepared.totalRecords(),maxInputRecords)+
                            "; removed "+prepared.removedByLength()+" with length > "+limits.getMaxSvLengthBp()+" bp; removed "+
                            prepared.removedByInvalidInterval()+" with invalid intervals; annotated "+prepared.keptRecords()+
                            ". Last included SV ID: "+prepared.lastIncludedId());
                    taskRepository.save(task);
                }
                log.info("event=input_prepared originalRecords={} consideredRecords={} annotatedRecords={} removedByLength={} removedByInvalidInterval={} truncated={} elapsedMs={}",
                        prepared.totalRecords(), Math.min(prepared.totalRecords(), maxInputRecords), prepared.keptRecords(),
                        prepared.removedByLength(), prepared.removedByInvalidInterval(), prepared.truncated(), LogContext.elapsedMs(stageStarted));
                stage = "annotation"; stageStarted = System.nanoTime();
                if(resources.length>0&&(isVcf(annotationInput) || isBed(annotationInput))) {
                    if (localRepository != null && !localRepository.isBlank()) {
                        Object packages=parameters.get("resource_packages");
                        if (!(packages instanceof List<?> list) || list.isEmpty()) throw new SdfaException("No pinned local resource packages selected");
                        Map<String,Object> localParameters=new HashMap<>(parameters);localParameters.put("task_id",taskId);
                        localParameters.put("engine_profile","web_public");
                        localParameters.put("input_truncated",prepared.truncated());localParameters.put("max_records",maxInputRecords);localParameters.put("original_records",prepared.totalRecords());localParameters.put("source_input_sha256",sha256(sourcePath));
                        localAnnotation.annotate(Paths.get(annotationInput), outputDirectory, list.stream().map(String::valueOf).toArray(String[]::new), localParameters);
                    } else sdfaJarInvoker.annotateEcc(annotationInput, outputDirectory, resources, parameters);
                }
                else if(resources.length>0)sdfaJarInvoker.annotate(annotationInput, outputFile, resources);
                if(resources.length>0)resultService.requireSuccessfulResources(outputDirectory);
                if (withDbnsfp) {
                    String assembly = canonicalAssembly(parameters);
                    try {
                        if (dbnsfp == null) throw new IOException("dbNSFP context service unavailable");
                        dbnsfp.requireGeneration(String.valueOf(parameters.get("dbnsfp_generation")));
                        dbnsfp.normalizeInput(prepared.path(), outputDirectory, parameters);
                        dbnsfp.annotate(prepared.path(), outputDirectory, assembly);
                    } catch (IOException | RuntimeException error) {
                        if (Thread.currentThread().isInterrupted() || error instanceof TaskStorageService.StorageQuotaException) {
                            throw error;
                        }
                        try {
                            recordDbnsfpFailure(outputDirectory, assembly);
                        } catch (IOException stateError) {
                            error.addSuppressed(stateError);
                            throw error;
                        }
                        if (resources.length == 0) throw error;
                        dbnsfpFailed = true;
                        log.warn("event=resource_finished resourceId=dbnsfp status=FAILED errorType={}",
                                error.getClass().getSimpleName(), error);
                    }
                }
            } else if (task.getTaskType() == TaskType.GWAS) {
                Path input = Paths.get(inputFiles.get(0));
                if (isVcf(input.toString())) {
                    Object pedigreeFileId = parameters.get("pedigree_file_id");
                    if (pedigreeFileId instanceof String && !((String) pedigreeFileId).isBlank()) {
                        List<String> pedigreeFiles = fileService.resolveInputFiles(List.of((String) pedigreeFileId), null);
                        parameters.put("pedigree_path", pedigreeFiles.get(0));
                    }
                    resultService.generateGwasReport(taskId, input, parameters, outputDirectory);
                    updateProgress(taskId, 95);
                } else {
                    throw new SdfaException("GWAS tasks require a population VCF input");
                }
            }

            log.info("event=task_stage_completed stage={} elapsedMs={}", stage, LogContext.elapsedMs(stageStarted));
            stage = "report_and_index"; stageStarted = System.nanoTime();
            storage.checkpoint(taskId);
            if (task.getTaskType() != TaskType.GWAS && reportInput != null && isVcf(reportInput.toString())) {
                Path annotationPath = outputDirectory.resolve("unified.annot");
                resultService.generateReport(taskId, reportInput,
                        Files.isRegularFile(annotationPath) ? annotationPath : null, outputDirectory, parameters);
                updateProgress(taskId, 95);
            } else if (task.getTaskType() == TaskType.ANNOTATE && reportInput != null && isBed(reportInput.toString())) {
                Path convertedVcf = reportInput;
                if (!Files.isRegularFile(outputDirectory.resolve("input-variants.jsonl.gz"))) {
                    convertedVcf = outputDirectory.resolve("annotation-input.vcf");
                    resultService.convertBedToVcf(reportInput, convertedVcf);
                }
                Path annotationPath = outputDirectory.resolve("unified.annot");
                resultService.generateReport(taskId, convertedVcf,
                        Files.isRegularFile(annotationPath) ? annotationPath : null, outputDirectory, parameters);
                updateProgress(taskId, 95);
            }

            log.info("event=task_stage_completed stage={} elapsedMs={}", stage, LogContext.elapsedMs(stageStarted));
            stage = "publish"; stageStarted = System.nanoTime();
            storage.checkpoint(taskId);
            Task completed = taskRepository.findById(taskId).orElseThrow();
            completed.setWarningMessage(task.getWarningMessage());
            completed.setResultFilePath(outputFile);
            completed.setResultFileName(outputDirectory.getFileName().toString());
            completed.setStatus(dbnsfpFailed || resultService.hasResourceErrors(outputDirectory)
                    ? TaskStatus.COMPLETED_WITH_ERRORS : TaskStatus.COMPLETED);
            completed.setProgressPercent(100);
            completed.setCompletedAt(LocalDateTime.now());
            storage.completed(completed);
            taskRepository.save(completed);
            log.info("event=task_completed status={} elapsedMs={} storageBytes={}",
                    completed.getStatus(), LogContext.elapsedMs(started), completed.getStorageBytes());
        } catch (Exception e) {
            log.error("event=task_failed stage={} stageElapsedMs={} elapsedMs={} errorType={}",
                    stage, LogContext.elapsedMs(stageStarted), LogContext.elapsedMs(started), e.getClass().getSimpleName(), e);
            Task failed = taskRepository.findById(taskId).orElse(task);
            failed.setStatus(e instanceof TaskStorageService.StorageQuotaException
                    ? TaskStatus.STORAGE_QUOTA_EXCEEDED : TaskStatus.FAILED);
            failed.setErrorMessage(publicFailure(e, stage));
            failed.setCompletedAt(LocalDateTime.now());
            try{storage.completed(failed);}catch(IOException storageError){log.warn("Unable to measure failed task storage",storageError);}
            taskRepository.save(failed);
            if(localRepository!=null&&!localRepository.isBlank())try{localAnnotation.release(taskId);}catch(IOException releaseError){log.warn("Unable to release failed task reference pins",releaseError);}
        }
    }

    private void recordDbnsfpFailure(Path outputDirectory, String assembly) throws IOException {
        Path partial = outputDirectory.resolve("dbnsfp.json.partial");
        objectMapper.writeValue(partial.toFile(), Map.of(
                "status", "FAILED",
                "assembly", assembly,
                "error", "dbNSFP reference background could not be computed for this task."));
        Files.move(partial, outputDirectory.resolve("dbnsfp.json"),
                StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }

    private String[] annotationResources(Map<String, Object> parameters) {
        Object value = parameters.get("annotation_resources");
        if (!(value instanceof List<?>)) return new String[0];
        List<?> input = (List<?>) value;
        List<String> resources = new ArrayList<>(input.size());
        for (int i = 0; i < input.size(); i++) {
            Object item = input.get(i);
            if (item instanceof String && !((String) item).isBlank()) resources.add((String) item);
        }
        return resources.toArray(new String[resources.size()]);
    }

    private long validateInputs(TaskType taskType, List<String> inputFiles, boolean validateContent) {
        if (inputFiles == null || inputFiles.isEmpty()) {
            throw new IllegalArgumentException("At least one input file is required");
        }
        if (taskType == TaskType.ANNOTATE && inputFiles.size() != 1) {
            throw new IllegalArgumentException("An annotation task accepts exactly one input file");
        }
        if (taskType == TaskType.GWAS && inputFiles.size() != 1) {
            throw new IllegalArgumentException("A GWAS task accepts exactly one population input file");
        }
        if (taskType == TaskType.MERGE && inputFiles.size() < 2) {
            throw new IllegalArgumentException("A merge task requires at least two input files");
        }
        long records=0;
        for (int i = 0; i < inputFiles.size(); i++) {
            if (!Files.isRegularFile(Paths.get(inputFiles.get(i)))) {
                throw new IllegalArgumentException("Input file does not exist");
            }
            if(taskType==TaskType.ANNOTATE && validateContent) {
                try{records+=fileService.validateSiteInput(Paths.get(inputFiles.get(i)));}
                catch(IOException e){throw new IllegalArgumentException("Unable to validate annotation input",e);}
            }
        }
        return records;
    }

    private void updateProgress(String taskId, int percent) {
        Task task = taskRepository.findById(taskId).orElseThrow();
        task.setProgressPercent(percent);
        taskRepository.save(task);
    }

    private String sha256(Path path) throws IOException {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (InputStream input = Files.newInputStream(path)) {
                byte[] buffer = new byte[1024 * 1024];
                int read;
                while ((read = input.read(buffer)) >= 0) if (read > 0) digest.update(buffer, 0, read);
            }
            return java.util.HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException e) {
            throw new IOException("SHA-256 is unavailable", e);
        }
    }

    static String publicFailure(Exception error, String stage) {
        if (error instanceof FileService.AnnotationInputException || error instanceof TaskStorageService.StorageQuotaException) {
            return error.getMessage();
        }
        return stageFailure(stage);
    }

    private static String stageFailure(String stage) {
        return switch (stage) {
            case "prepare_input" -> "The server could not prepare the input file.";
            case "annotation" -> "The annotation engine could not complete the analysis.";
            case "report_and_index" -> "The server could not build the result report.";
            case "publish" -> "The server could not save the result.";
            default -> "The server could not start the task.";
        } + " Contact support with your Task ID if the problem persists.";
    }

    public static String persistedFailure(String value) {
        if (value == null || value.isBlank()) return null;
        if (value.matches("No SV records remain\\. All [0-9,]+ considered (VCF|BED) records exceed this deployment's maximum SV length of [0-9,]+ bp\\.")
                || List.of("The uploaded file contains no usable SV records.",
                           "Unable to determine SV length. Check BED coordinates or VCF SVLEN and END.",
                           "Task storage quota exceeded", "Task cancelled by the user",
                           "Server restarted while the task was running; submit a new task").contains(value)) {
            return value;
        }
        for (String stage : List.of("claim", "prepare_input", "annotation", "report_and_index", "publish")) {
            if (stageFailure(stage).equals(value)) return value;
        }
        return "The task failed. Contact support with your Task ID for details.";
    }

    private boolean isVcf(String input) {
        String name = input.toLowerCase();
        return name.endsWith(".vcf") || name.endsWith(".vcf.gz") || name.endsWith(".vcf.bgz") || name.endsWith(".bgz");
    }

    private boolean isBed(String input) {
        String name = input.toLowerCase();
        return name.endsWith(".bed") || name.endsWith(".bed.gz");
    }

    public Optional<Task> getTaskById(String taskId) {
        return taskRepository.findById(taskId);
    }

    public List<Task> getRecentTasks(int limit) {
        int boundedLimit = Math.max(1, Math.min(limit, 50));
        List<Task> all = taskRepository.findTop50ByOrderByCreatedAtDesc();
        if (all.size() <= boundedLimit) return all;
        return new ArrayList<>(all.subList(0, boundedLimit));
    }

    public long countByStatus(TaskStatus status) {
        return status == null ? taskRepository.count() : taskRepository.countByStatus(status);
    }

    public void cancelTask(String taskId) {
        Optional<Task> found = taskRepository.findById(taskId);
        if (found.isEmpty()) return;
        Task task = found.get();
        if (task.getStatus() == TaskStatus.QUEUED) {
            task.setStatus(TaskStatus.FAILED);
            task.setErrorMessage("Task cancelled by the user");
            if(localRepository!=null&&!localRepository.isBlank())try{localAnnotation.release(taskId);}catch(IOException releaseError){throw new SdfaException("Unable to release cancelled task references",releaseError);}
            task.setCompletedAt(LocalDateTime.now());
            taskRepository.save(task);
        }
    }
}
