package com.fudan.sdfa.controller;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.LinkedHashMap;
import java.util.Map;

/** Human-readable API root for health checks and public deployment probes. */
@RestController
public class RootController {
    @GetMapping({"", "/"})
    public Map<String, Object> root() {
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("name", "SVLink");
        response.put("description", "Explainable population structural-variant annotation and GWAS web server");
        response.put("status", "ok");
        response.put("api", "/svlink/api/v1");
        response.put("openapi", "/svlink/api-docs");
        response.put("frontend", "http://localhost:5173/");
        return response;
    }
}
