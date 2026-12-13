package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fudan.sdfa.config.TaskAccessInterceptor;
import com.fudan.sdfa.service.TaskExportService;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.web.bind.annotation.*;
import org.springframework.http.ResponseEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.Map;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

@RestController
@RequestMapping("/api/v1/tasks/{taskId}/exports")
public class ExportController {
    private final TaskExportService exports;
    public ExportController(TaskExportService exports){this.exports=exports;}
    @PostMapping public ResponseEntity<JsonNode> create(@PathVariable String taskId,@RequestBody Map<String,Object> request) throws IOException {return ResponseEntity.accepted().body(exports.create(taskId,request));}
    @org.springframework.beans.factory.annotation.Autowired private com.fudan.sdfa.service.SqliteResultReader reader;
    @GetMapping("/fields") public JsonNode fields(@PathVariable String taskId) throws IOException {return exports.fields(taskId,reader);}
    @GetMapping("/{exportId}") public JsonNode get(@PathVariable String taskId,@PathVariable String exportId) throws IOException {return exports.get(taskId,exportId);}
    @GetMapping public JsonNode list(@PathVariable String taskId) throws IOException {return exports.list(taskId);}
    @org.springframework.beans.factory.annotation.Autowired private com.fudan.sdfa.service.TaskStreamExportService streamExports;
    @org.springframework.beans.factory.annotation.Autowired private com.fasterxml.jackson.databind.ObjectMapper mapper;
    // A native form response lets the browser save a streamed attachment without buffering a Blob.
    @PostMapping(value="/stream", consumes=MediaType.APPLICATION_FORM_URLENCODED_VALUE)
    public ResponseEntity<StreamingResponseBody> streamForm(@PathVariable String taskId,
            @RequestParam String request, HttpServletRequest httpRequest) throws IOException {
        return streamPost(taskId, mapper.readValue(request, new com.fasterxml.jackson.core.type.TypeReference<Map<String,Object>>() {}), httpRequest);
    }
    @PostMapping(value="/stream", consumes=MediaType.APPLICATION_JSON_VALUE) public ResponseEntity<StreamingResponseBody> streamPost(@PathVariable String taskId,
            @RequestBody Map<String,Object> request, HttpServletRequest httpRequest) throws IOException {
        String kind = String.valueOf(request.getOrDefault("kind", "variants"));
        String format = String.valueOf(request.getOrDefault("format", "tsv"));
        Set<String> columns = new LinkedHashSet<>();
        Object rawColumns = request.get("columns");
        if (rawColumns instanceof List<?> list) for (Object value : list) columns.add(String.valueOf(value));
        else if (rawColumns instanceof String value && !value.isBlank()) for (String column : value.split(",", -1)) if (!column.isBlank()) columns.add(column);
        Map<String,String> filters = new LinkedHashMap<>();
        Object rawFilters = request.get("filters");
        if (rawFilters instanceof Map<?,?> map) for (Map.Entry<?,?> entry : map.entrySet()) filters.put(String.valueOf(entry.getKey()), String.valueOf(entry.getValue()));
        List<com.fudan.sdfa.service.TaskStreamExportService.AnnotationColumn> annotationColumns = new ArrayList<>();
        Object rawAnnotations = request.get("annotationColumns");
        if (rawAnnotations instanceof List<?> list) for (Object item : list) {
            if (!(item instanceof Map<?,?> map)) throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.BAD_REQUEST, "Invalid annotation column");
            annotationColumns.add(new com.fudan.sdfa.service.TaskStreamExportService.AnnotationColumn(
                    String.valueOf(map.get("resourceId")), String.valueOf(map.get("attribute"))));
        }
        return streamResponse(taskId, kind, format, columns, filters, annotationColumns, String.valueOf(request.getOrDefault("separator", ",")), httpRequest);
    }
    @GetMapping("/stream") public ResponseEntity<StreamingResponseBody> stream(@PathVariable String taskId,
            @RequestParam(defaultValue="variants") String kind,
            @RequestParam(defaultValue="tsv") String format,
            @RequestParam(required=false) String columns,
            @RequestParam Map<String,String> request, HttpServletRequest httpRequest) throws IOException {
        Set<String> selected = new LinkedHashSet<>();
        if (columns != null && !columns.isBlank()) for (String column : columns.split(",", -1)) {
            if (!column.isBlank()) selected.add(column);
        }
        Map<String,String> filters = new LinkedHashMap<>(request);
        filters.remove("kind"); filters.remove("format"); filters.remove("columns");
        return streamResponse(taskId, kind, format, selected, filters, List.of(), ",", httpRequest);
    }

    private ResponseEntity<StreamingResponseBody> streamResponse(String taskId, String kind, String format,
            Set<String> selected, Map<String,String> filters,
            List<com.fudan.sdfa.service.TaskStreamExportService.AnnotationColumn> annotationColumns, String separator,
            HttpServletRequest request) throws IOException {
        if (!format.equalsIgnoreCase("tsv")) throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.BAD_REQUEST,"Stream export format must be tsv");
        synchronized (access) { access.requireFinished(taskId); }
        Path database = files.getTaskOutputDirectory(taskId).resolve("results.sqlite");
        try { streamExports.validateRequest(database, kind, filters, selected, annotationColumns); streamExports.validateSeparator(separator); }
        catch (IllegalArgumentException e) { throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.BAD_REQUEST,e.getMessage(),e); }
        if (!Files.isRegularFile(database)) throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.CONFLICT,"Indexed task results are unavailable");
        if (!streamExports.tryAcquire()) throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.TOO_MANY_REQUESTS,"Stream export capacity is full; retry shortly");
        com.fudan.sdfa.service.TaskAccessService.Lease lease;
        try {
            synchronized (access) {
                access.requireFinished(taskId);
                lease = access.lease(taskId);
            }
        }
        catch (RuntimeException e) { streamExports.release(); throw e; }
        Runnable release = () -> {
            streamExports.release();
            lease.close();
        };
        AtomicBoolean claimed = new AtomicBoolean();
        TaskAccessInterceptor.onRequestCompletion(request, () -> {
            if (claimed.compareAndSet(false, true)) release.run();
        });
        Map<String,String> logContext = new java.util.HashMap<>();
        if (org.slf4j.MDC.getCopyOfContextMap() != null) logContext.putAll(org.slf4j.MDC.getCopyOfContextMap());
        logContext.put("taskId", taskId);
        StreamingResponseBody body = output -> {
            if (!claimed.compareAndSet(false, true)) return;
            try (var scope = com.fudan.sdfa.util.LogContext.restore(logContext)) { streamExports.streamAcquired(database, kind, filters, selected, annotationColumns, separator, output); }
            finally { release.run(); }
        };
        return ResponseEntity.ok().header(HttpHeaders.CONTENT_DISPOSITION,
                "attachment; filename=\"" + taskId + "-" + kind + ".tsv.gz\"")
                .contentType(MediaType.parseMediaType("application/gzip"))
                .body(body);
    }

    @org.springframework.beans.factory.annotation.Autowired private com.fudan.sdfa.service.FileService files;
    @DeleteMapping("/{exportId}") public JsonNode delete(@PathVariable String taskId,@PathVariable String exportId) throws IOException {return exports.cancel(taskId,exportId);}
    @PostMapping("/{exportId}/cancel") public JsonNode cancel(@PathVariable String taskId,@PathVariable String exportId) throws IOException {return exports.cancel(taskId,exportId);}
    @GetMapping("/{exportId}/data") public JsonNode data(@PathVariable String taskId,@PathVariable String exportId) throws IOException {return exports.data(taskId,exportId);}
    @org.springframework.beans.factory.annotation.Autowired private com.fudan.sdfa.service.DownloadBudget downloads;
    @org.springframework.beans.factory.annotation.Autowired private com.fudan.sdfa.service.TaskAccessService access;
    @GetMapping("/{exportId}/download") public void download(@PathVariable String taskId,@PathVariable String exportId,jakarta.servlet.http.HttpServletRequest request,jakarta.servlet.http.HttpServletResponse response) throws IOException {
        java.nio.file.Path artifact;com.fudan.sdfa.service.TaskAccessService.Lease lease;
        synchronized(access){artifact=exports.artifact(taskId,exportId);lease=access.lease(taskId);}
        downloads.send(artifact,request,response,lease::close);
    }
}
