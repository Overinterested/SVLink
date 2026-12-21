package com.fudan.sdfa.controller;

import com.fudan.sdfa.dto.TaskRequest;
import com.fudan.sdfa.dto.TaskResponse;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.entity.Task.TaskStatus;
import com.fudan.sdfa.entity.Task.TaskType;
import com.fudan.sdfa.service.FileService;
import com.fudan.sdfa.service.TaskService;
import com.fudan.sdfa.service.TaskAccessService;
import com.fudan.sdfa.service.TaskStorageService;
import com.fudan.sdfa.service.AnnotationResourceService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.FileVisitResult;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.Map;
import java.util.Optional;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

@RestController
@RequestMapping("/api/v1/tasks")
@Tag(name = "Tasks", description = "Submit, monitor and download structural-variant analyses")
public class TaskController {
    private static final org.slf4j.Logger log=org.slf4j.LoggerFactory.getLogger(TaskController.class);

    private final TaskService taskService;
    private final FileService fileService;
    private final TaskAccessService access;
    private final TaskStorageService storage;
    private final AnnotationResourceService resources;

    public TaskController(TaskService taskService, FileService fileService,TaskAccessService access,TaskStorageService storage,AnnotationResourceService resources) {
        this.taskService = taskService;
        this.fileService = fileService;
        this.access=access;this.storage=storage;this.resources=resources;
    }

    @PostMapping("/standardize")
    @Operation(summary = "Submit standardization task")
    public ResponseEntity<TaskResponse> submitStandardize(@RequestBody TaskRequest request) {
        return submit(TaskType.STANDARDIZE, request);
    }

    @PostMapping("/merge")
    @Operation(summary = "Submit population merge task")
    public ResponseEntity<TaskResponse> submitMerge(@RequestBody TaskRequest request) {
        return submit(TaskType.MERGE, request);
    }

    @PostMapping("/annotate")
    @Operation(summary = "Submit annotation task")
    public ResponseEntity<TaskResponse> submitAnnotate(@RequestBody TaskRequest request) {
        return submit(TaskType.ANNOTATE, request);
    }

    @PostMapping("/gwas")
    @Operation(summary = "Submit population SV GWAS task")
    public ResponseEntity<TaskResponse> submitGwas(@RequestBody TaskRequest request) {
        return submit(TaskType.GWAS, request);
    }

    @PostMapping("/{taskType}/example")
    @Operation(summary = "Submit built-in example task")
    public ResponseEntity<TaskResponse> submitExample(@PathVariable String taskType) throws IOException {
        TaskType type = parseTaskType(taskType);
        String exampleFile = fileService.prepareExampleFile();
        java.util.List<String> exampleInputs = new java.util.ArrayList<>();
        exampleInputs.add(exampleFile);
        if (type == TaskType.MERGE) exampleInputs.add(fileService.prepareExampleFile());
        Map<String,Object> parameters=new java.util.HashMap<>();parameters.put("assembly","GRCh38");
        if(type==TaskType.ANNOTATE) {
            java.util.List<String> selection=new java.util.ArrayList<>();
            for(var resource:resources.catalog())if(resource.path("available").asBoolean()&&resource.path("assembly").asText().equals("GRCh38"))selection.add(resource.path("id").asText());
            if(selection.isEmpty())throw new IllegalArgumentException("No GRCh38 annotation resources are available for the example");
            parameters.put("annotation_resources",selection);
        }
        Task task = taskService.createTask(type, exampleInputs, parameters);
        TaskResponse response=toResponse(task,"Example task submitted");
        return ResponseEntity.status(HttpStatus.CREATED).body(response);
    }

    @GetMapping("/{taskId}")
    @Operation(summary = "Get task status")
    public ResponseEntity<TaskResponse> getTaskStatus(@PathVariable String taskId) {
        Optional<Task> found = taskService.getTaskById(taskId);
        if (found.isEmpty()) return ResponseEntity.notFound().build();
        return ResponseEntity.ok().cacheControl(org.springframework.http.CacheControl.noStore())
                .body(toResponse(found.get(), TaskService.persistedFailure(found.get().getErrorMessage())));
    }

    @GetMapping("/{taskId}/download")
    @Operation(summary = "Download complete task output")
    public ResponseEntity<StreamingResponseBody> downloadResult(@PathVariable String taskId,@RequestParam(defaultValue="false") boolean includeSensitive) {
        if(includeSensitive) throw new org.springframework.web.server.ResponseStatusException(HttpStatus.FORBIDDEN,"Input and intermediate file downloads are disabled");
        Optional<Task> found = taskService.getTaskById(taskId);
        if (found.isEmpty() || (found.get().getStatus() != TaskStatus.COMPLETED
                && found.get().getStatus() != TaskStatus.COMPLETED_WITH_ERRORS)) {
            return ResponseEntity.notFound().build();
        }
        Path directory = fileService.getTaskOutputDirectory(taskId);
        if (!Files.isDirectory(directory)) return ResponseEntity.notFound().build();

        StreamingResponseBody body = zipDirectory(taskId, directory, false);
        return ResponseEntity.ok()
                .contentType(MediaType.APPLICATION_OCTET_STREAM)
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"sdfa_" + taskId + ".zip\"")
                .body(body);
    }

    @GetMapping("/{taskId}/export/html/download")
    @Operation(summary = "Stream the existing HTML report and its assets as a ZIP")
    public ResponseEntity<StreamingResponseBody> downloadHtml(@PathVariable String taskId) {
        access.requireFinished(taskId);
        Path directory = fileService.getTaskOutputDirectory(taskId).resolve("export");
        if (Files.isSymbolicLink(directory) || !Files.isRegularFile(directory.resolve("index.html")))
            return ResponseEntity.notFound().build();
        return ResponseEntity.ok().contentType(MediaType.parseMediaType("application/zip"))
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"svlink_" + taskId + "_report.zip\"")
                .body(zipDirectory(taskId, directory, true));
    }

    private StreamingResponseBody zipDirectory(String taskId, Path directory, boolean reportOnly) {
        Map<String,String> context=new java.util.HashMap<>();
        if(org.slf4j.MDC.getCopyOfContextMap()!=null)context.putAll(org.slf4j.MDC.getCopyOfContextMap());
        context.put("taskId",taskId);
        return output -> {
            try(var scope=com.fudan.sdfa.util.LogContext.restore(context)){
            long started=System.nanoTime();long[] entries={0};
            var counter=new org.apache.commons.io.output.CountingOutputStream(output);
            String outcome="FAILED",errorType="none";
            try {
            try (var lease=access.lease(taskId); ZipOutputStream zip = new ZipOutputStream(counter)) {
                Path root=directory.toRealPath();
                Files.walkFileTree(directory, new SimpleFileVisitor<Path>() {
                    @Override
                    public FileVisitResult visitFile(Path path, BasicFileAttributes attributes) throws IOException {
                        String relative = directory.relativize(path).toString().replace('\\', '/');
                        if (!attributes.isRegularFile() || Files.isSymbolicLink(path) || !path.toRealPath().startsWith(root)) return FileVisitResult.CONTINUE;
                        if (!reportOnly && !safeDefaultDownload(relative)) return FileVisitResult.CONTINUE;
                        zip.putNextEntry(new ZipEntry(relative));
                        Files.copy(path, zip);
                        zip.closeEntry();
                        entries[0]++;
                        return FileVisitResult.CONTINUE;
                    }
                });
                zip.finish();
            }
            outcome="COMPLETED";
            }
            catch(IOException|RuntimeException error){errorType=error.getClass().getSimpleName();throw error;}
            finally{
                log.atLevel(outcome.equals("COMPLETED")?org.slf4j.event.Level.INFO:org.slf4j.event.Level.WARN)
                        .log("event=zip_download_finished kind={} outcome={} entriesWritten={} bytesWritten={} elapsedMs={} errorType={}",
                        reportOnly?"html":"task",outcome,entries[0],counter.getByteCount(),com.fudan.sdfa.util.LogContext.elapsedMs(started),errorType);
            }
            }
        };
    }

    @DeleteMapping("/{taskId}")
    public ResponseEntity<Void> deleteDisabled(@PathVariable String taskId) {
        throw new org.springframework.web.server.ResponseStatusException(HttpStatus.FORBIDDEN,"Task cancellation and deletion are disabled");
    }
    @PostMapping({"/{taskId}/keep", "/{taskId}/access-session"})
    public ResponseEntity<Void> mutationDisabled(@PathVariable String taskId) {
        throw new org.springframework.web.server.ResponseStatusException(HttpStatus.FORBIDDEN,"Task mutations and access sessions are disabled");
    }
    @GetMapping("/{taskId}/storage")
    public ResponseEntity<Map<String,Object>> storage(@PathVariable String taskId) throws IOException {return ResponseEntity.ok(storage.stats(taskId));}
    static boolean safeDefaultDownload(String relative) {
        String lower=relative.toLowerCase(java.util.Locale.ROOT);
        return !(lower.startsWith("input/") || lower.startsWith("inputs/") || lower.startsWith("work/") || lower.startsWith("temp/") || lower.startsWith("tmp/") || lower.startsWith("raw/")
                || lower.startsWith("exports/") || lower.endsWith(".vcf") || lower.endsWith(".vcf.gz") || lower.endsWith(".vcf.bgz") || lower.endsWith(".bed") || lower.endsWith(".bed.gz") || lower.endsWith(".ped") || lower.endsWith(".log") || lower.endsWith(".config"));
    }

    @GetMapping("/stats")
    @Operation(summary = "Get task statistics")
    public ResponseEntity<Map<String, Long>> getTaskStats() {
        return ResponseEntity.ok(Map.of(
                "total", taskService.countByStatus(null),
                "queued", taskService.countByStatus(TaskStatus.QUEUED),
                "running", taskService.countByStatus(TaskStatus.RUNNING),
                "completed", taskService.countByStatus(TaskStatus.COMPLETED),
                "completedWithErrors", taskService.countByStatus(TaskStatus.COMPLETED_WITH_ERRORS),
                "failed", taskService.countByStatus(TaskStatus.FAILED),
                "storageQuotaExceeded", taskService.countByStatus(TaskStatus.STORAGE_QUOTA_EXCEEDED)
        ));
    }

    private ResponseEntity<TaskResponse> submit(TaskType type, TaskRequest request) {
        if (request == null) throw new IllegalArgumentException("Task request cannot be empty");
        Task task;
        if (request.getInputFileIds() != null && !request.getInputFileIds().isEmpty()) {
            fileService.authorizeUploads(request.getInputFileIds(),request.getUploadTokens());
            task = taskService.createTaskFromFileIds(type, request.getInputFileIds(), request.getParameters());
        } else {
            throw new IllegalArgumentException("Submit uploaded file IDs and their uploadTokens");
        }
        TaskResponse response=toResponse(task,"Task submitted");
        return ResponseEntity.status(HttpStatus.CREATED).body(response);
    }

    private TaskType parseTaskType(String value) {
        try {
            return TaskType.valueOf(value.toUpperCase());
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("Unknown task type: " + value);
        }
    }

    private TaskResponse toResponse(Task task, String message) {
        TaskResponse response = new TaskResponse(task.getId(), task.getStatus().name(),
                task.getTaskType().name(), task.getProgressPercent(), message);
        response.setCreatedAt(task.getCreatedAt());
        response.setCompletedAt(task.getCompletedAt());
        response.setErrorMessage(TaskService.persistedFailure(task.getErrorMessage()));
        response.setWarningMessage(task.getWarningMessage());
        response.setExpiresAt(task.getExpiresAt());response.setKeptUntil(task.getKeptUntil());response.setStorageBytes(task.getStorageBytes());
        response.setResultUrl("/svlink/api/v1/tasks/" + task.getId() + "/download");
        return response;
    }
}
