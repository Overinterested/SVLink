package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/resources")
public class SnvResourceController {
    private final ObjectMapper mapper;

    public SnvResourceController(ObjectMapper mapper) { this.mapper = mapper; }

    @GetMapping("/snv")
    public JsonNode snv() {
        return mapper.createArrayNode();
    }
}
