package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fudan.sdfa.service.DbnsfpContextService;
import org.springframework.web.bind.annotation.*;
import org.springframework.http.ResponseEntity;
import org.springframework.web.context.request.WebRequest;
import com.fudan.sdfa.service.TaskAccessService;
import java.io.IOException;
import java.util.*;

@RestController
@RequestMapping("/api/v1/tasks/{taskId}")
public class DbnsfpContextController {
    private final DbnsfpContextService service;
    public DbnsfpContextController(DbnsfpContextService service){this.service=service;}
    @GetMapping("/dbnsfp/fields") public JsonNode fields(@PathVariable String taskId) throws IOException {return service.fields(taskId);}
    @GetMapping("/dbnsfp/summary") public ResponseEntity<JsonNode> summary(@PathVariable String taskId,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="25") int pageSize,WebRequest request) throws IOException {
        JsonNode body=service.summaryPage(taskId,page,pageSize);String etag="\""+TaskAccessService.digest(body.toString())+"\"";
        if(request.checkNotModified(etag))return ResponseEntity.status(304).eTag(etag).build();
        return ResponseEntity.ok().eTag(etag).header("Cache-Control","private, no-cache").body(body);
    }
    @PostMapping("/dbnsfp/summary") public JsonNode summaryBatch(@PathVariable String taskId,@RequestBody JsonNode body) throws IOException {
        JsonNode raw=body.path("variantKeys");if(!raw.isArray()||raw.size()>100)throw new IllegalArgumentException("Select at most 100 SV keys");
        List<String> keys=new ArrayList<>();for(JsonNode key:raw){if(!key.isTextual())throw new IllegalArgumentException("SV keys must be strings");keys.add(key.asText());}return service.summary(taskId,keys);
    }
    @GetMapping("/variants/{variantKey}/dbnsfp/records") public JsonNode records(@PathVariable String taskId,@PathVariable String variantKey,
            @RequestParam(required=false) String subEvent,@RequestParam(required=false) String cursor,@RequestParam(defaultValue="50") int pageSize,@RequestParam(defaultValue="CADD_raw") String fields) throws IOException {
        return service.records(taskId,variantKey,subEvent,cursor,pageSize,fields);
    }
}
