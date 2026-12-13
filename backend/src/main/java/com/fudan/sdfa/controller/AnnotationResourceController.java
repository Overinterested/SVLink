package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fudan.sdfa.service.AnnotationResourceService;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import java.io.IOException;

@RestController
@RequestMapping("/api/v1/resources")
public class AnnotationResourceController {
    private final AnnotationResourceService resources;
    public AnnotationResourceController(AnnotationResourceService resources) { this.resources = resources; }
    @GetMapping("/annotation")
    public JsonNode annotation() throws IOException { return resources.catalog(); }
}
