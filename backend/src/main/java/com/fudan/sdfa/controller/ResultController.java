package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fudan.sdfa.service.ResultService;
import com.fudan.sdfa.service.TaskService;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.io.IOException;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/tasks")
public class ResultController {

    private final ResultService resultService;
    private final TaskService taskService;

    public ResultController(ResultService resultService, TaskService taskService) {
        this.resultService = resultService;
        this.taskService = taskService;
    }

    @GetMapping("/{taskId}/overview")
    public ResponseEntity<JsonNode> overview(@PathVariable String taskId) throws IOException {
        return result(taskId, "overview.json");
    }

    @GetMapping("/{taskId}/resources")
    public ResponseEntity<JsonNode> resources(@PathVariable String taskId) throws IOException {
        return result(taskId, "resources.json");
    }

    @GetMapping("/{taskId}/resource-runs")
    public ResponseEntity<JsonNode> resourceRuns(@PathVariable String taskId) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        return ResponseEntity.ok().cacheControl(org.springframework.http.CacheControl.noStore())
                .body(resultService.resourceRuns(taskId));
    }

    @GetMapping("/{taskId}/manifest")
    public ResponseEntity<JsonNode> manifest(@PathVariable String taskId) throws IOException {
        return result(taskId, "manifest.json");
    }

    @GetMapping("/{taskId}/gwas")
    public ResponseEntity<JsonNode> gwas(@PathVariable String taskId) throws IOException { return result(taskId, "gwas.json"); }

    @GetMapping("/{taskId}/filtering")
    public ResponseEntity<JsonNode> filtering(@PathVariable String taskId) throws IOException { return result(taskId, "filtering.json"); }

    @GetMapping("/{taskId}/filtered-input-records")
    public ResponseEntity<Map<String,Object>> filteredInputRecords(@PathVariable String taskId,
            @RequestParam String reason, @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "25") int pageSize) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        if (!java.util.Set.of("length", "invalid_interval").contains(reason) || page < 1 || pageSize < 1)
            return ResponseEntity.badRequest().build();
        Map<String,Object> records = resultService.filteredInputRecords(taskId, reason, page, pageSize);
        return records == null ? ResponseEntity.notFound().build()
                : ResponseEntity.ok().cacheControl(org.springframework.http.CacheControl.noStore()).body(records);
    }

    @GetMapping("/{taskId}/variants")
    public ResponseEntity<Map<String, Object>> variants(@PathVariable String taskId,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "25") int pageSize,
            @RequestParam(required = false) String chrom,
            @RequestParam(required = false) String svType,
            @RequestParam(required = false) Long minLength,
            @RequestParam(required = false) Long maxLength,
            @RequestParam(required = false) String gene,
            @RequestParam(required = false) String geneEvidence,
            @RequestParam(required = false) String resource,
            @RequestParam(defaultValue = "false") boolean annotatedOnly,
            @RequestParam(required = false) Double minAf,
            @RequestParam(required = false) Double maxAf,
            @RequestParam(defaultValue = "false") boolean afMissing,
            @RequestParam(required = false) String resourceQuery,
            @RequestParam(required = false) Boolean requireTypeMatch,
            @RequestParam(required = false) Long minOverlapBp,
            @RequestParam(required = false) Double minInputFraction,
            @RequestParam(required = false) Double minReferenceFraction,
            @RequestParam(required = false) Double minReciprocalOverlap) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        if ((minAf != null && (!Double.isFinite(minAf) || minAf < 0 || minAf > 1))
                || (maxAf != null && (!Double.isFinite(maxAf) || maxAf < 0 || maxAf > 1))
                || (minAf != null && maxAf != null && minAf > maxAf)
                || (minLength != null && minLength < 0) || (maxLength != null && maxLength < 0)
                || (minLength != null && maxLength != null && minLength > maxLength)
                || (minOverlapBp != null && minOverlapBp < 0)
                || invalidFraction(minInputFraction) || invalidFraction(minReferenceFraction)
                || invalidFraction(minReciprocalOverlap)) {
            return ResponseEntity.badRequest().build();
        }
        return ResponseEntity.ok(resultService.variants(taskId, page, pageSize, chrom, svType, minLength, maxLength, gene, resource, annotatedOnly, minAf, maxAf, afMissing, resourceQuery, requireTypeMatch, minOverlapBp, minInputFraction, minReferenceFraction, minReciprocalOverlap, geneEvidence));
    }

    private boolean invalidFraction(Double value) {
        return value != null && (!Double.isFinite(value) || value < 0 || value > 1);
    }

    @GetMapping("/{taskId}/variants/{variantId}")
    public ResponseEntity<JsonNode> variant(@PathVariable String taskId, @PathVariable String variantId) throws IOException {
        return detail(taskId, "variants.json", variantId);
    }

    @GetMapping("/{taskId}/variants/by-key/{variantKey}")
    public ResponseEntity<JsonNode> variantByKey(@PathVariable String taskId, @PathVariable String variantKey) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        JsonNode item = resultService.findById(taskId, "variants.json", variantKey);
        return item == null ? ResponseEntity.notFound().build() : ResponseEntity.ok(item);
    }

    @GetMapping("/{taskId}/variants/{variantId}/annotations/{resource}/{recordId}")
    public ResponseEntity<JsonNode> annotation(@PathVariable String taskId, @PathVariable String variantId,
                                                @PathVariable String resource, @PathVariable String recordId) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        JsonNode result = resultService.annotation(taskId, variantId, resource, recordId);
        return result == null ? ResponseEntity.notFound().build() : ResponseEntity.ok(result);
    }

    @GetMapping("/{taskId}/variants/by-key/{variantKey}/annotations/{resource}/{recordId}")
    public ResponseEntity<JsonNode> annotationByKey(@PathVariable String taskId, @PathVariable String variantKey,
            @PathVariable String resource, @PathVariable String recordId) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        JsonNode item = resultService.annotation(taskId, variantKey, resource, recordId);
        return item == null ? ResponseEntity.notFound().build() : ResponseEntity.ok(item);
    }

    @GetMapping("/{taskId}/genes")
    public ResponseEntity<Map<String,Object>> genes(@PathVariable String taskId,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="25") int pageSize) throws IOException {
        return ResponseEntity.ok(resultService.entities(taskId,"genes.json",page,pageSize));
    }

    @GetMapping("/{taskId}/genes/{geneId}")
    public ResponseEntity<JsonNode> gene(@PathVariable String taskId, @PathVariable String geneId) throws IOException {
        return detail(taskId, "genes.json", geneId);
    }

    @GetMapping("/{taskId}/genes/{geneId}/locus")
    public ResponseEntity<JsonNode> locus(@PathVariable String taskId, @PathVariable String geneId,
                                          @RequestParam(defaultValue = "GENCODE") String source,
                                          @RequestParam(required = false) String variantId) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        JsonNode result = resultService.locus(taskId, geneId, source, variantId);
        return result == null ? ResponseEntity.notFound().build() : ResponseEntity.ok(result);
    }

    @GetMapping("/{taskId}/variants/by-key/{variantKey}/genome-locus")
    public ResponseEntity<JsonNode> genomeLocus(@PathVariable String taskId,@PathVariable String variantKey,
            @RequestParam(required=false) String resource,@RequestParam(defaultValue="1") int page,
            @RequestParam(defaultValue="100") int pageSize) throws IOException {
        if(taskService.getTaskById(taskId).isEmpty())return ResponseEntity.notFound().build();
        JsonNode result=resultService.genomeLocus(taskId,variantKey,resource,page,pageSize);
        return result==null?ResponseEntity.notFound().build():ResponseEntity.ok(result);
    }

    @GetMapping("/{taskId}/known-svs")
    public ResponseEntity<Map<String,Object>> knownSvs(@PathVariable String taskId,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="25") int pageSize) throws IOException {
        return ResponseEntity.ok(resultService.entities(taskId,"known-svs.json",page,pageSize));
    }

    @GetMapping("/{taskId}/variants/by-key/{variantId}/reference-records")
    public ResponseEntity<Map<String,Object>> referenceRecords(@PathVariable String taskId,@PathVariable String variantId,
            @RequestParam String resource,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="25") int pageSize) throws IOException {
        if(taskService.getTaskById(taskId).isEmpty())return ResponseEntity.notFound().build();
        if(resource.isBlank())return ResponseEntity.badRequest().build();
        var result=resultService.referenceRecords(taskId,variantId,resource,page,pageSize);
        return result==null?ResponseEntity.notFound().build():ResponseEntity.ok(result);
    }

    @GetMapping({"/{taskId}/variants/{variantId}/annotations","/{taskId}/variants/by-key/{variantId}/annotations"})
    public ResponseEntity<Map<String,Object>> annotations(@PathVariable String taskId,@PathVariable String variantId,
            @RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="100") int pageSize) throws IOException {
        Map<String,Object> hits=resultService.annotations(taskId,variantId,page,pageSize);
        return hits==null?ResponseEntity.notFound().build():ResponseEntity.ok(hits);
    }

    @GetMapping("/{taskId}/known-svs/{knownSvId}")
    public ResponseEntity<JsonNode> knownSv(@PathVariable String taskId, @PathVariable String knownSvId) throws IOException {
        return detail(taskId, "known-svs.json", knownSvId);
    }

    @GetMapping(value = "/{taskId}/export/html", produces = MediaType.TEXT_HTML_VALUE)
    public ResponseEntity<Resource> html(@PathVariable String taskId) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        java.nio.file.Path path = resultService.htmlReport(taskId);
        if (!resultService.safeResultFile(path.getParent(), path)) return ResponseEntity.notFound().build();
        return ResponseEntity.ok(new FileSystemResource(path));
    }

    @GetMapping("/{taskId}/export/assets/{*assetName}")
    public ResponseEntity<Resource> asset(@PathVariable String taskId, @PathVariable String assetName) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        java.nio.file.Path root = resultService.htmlReport(taskId).getParent().resolve("assets").normalize();
        // Spring's catch-all path variable includes a leading slash.
        String relativeName = assetName.replaceFirst("^/+", "");
        java.nio.file.Path path = root.resolve(relativeName).normalize();
        if (!resultService.safeResultFile(root, path)) return ResponseEntity.notFound().build();
        MediaType type = assetName.endsWith(".css") ? MediaType.valueOf("text/css")
                : assetName.endsWith(".js") ? MediaType.valueOf("application/javascript")
                : assetName.endsWith(".png") ? MediaType.IMAGE_PNG : MediaType.APPLICATION_OCTET_STREAM;
        return ResponseEntity.ok().contentType(type).body(new FileSystemResource(path));
    }

    private ResponseEntity<JsonNode> result(String taskId, String file) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        return ResponseEntity.ok(resultService.read(taskId, file));
    }

    private ResponseEntity<JsonNode> detail(String taskId, String file, String id) throws IOException {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        JsonNode item = resultService.findById(taskId, file, id);
        return item == null ? ResponseEntity.notFound().build() : ResponseEntity.ok(item);
    }
}
