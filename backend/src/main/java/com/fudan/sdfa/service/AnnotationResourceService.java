package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.fudan.sdfa.exception.SdfaException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

@Service
public class AnnotationResourceService {
    private final ObjectMapper mapper;
    @Value("${sdfa.annotation-catalog:../tools/annotation/resources.json}")
    private String catalog;
    @Value("${sdfa.annotation-resource-root:${sdfa.resource-root:}}")
    private String resourceRoot;

    @org.springframework.beans.factory.annotation.Autowired private LocalResourceRepository localRepository;

    public AnnotationResourceService(ObjectMapper mapper) { this.mapper = mapper; }

    public Path catalogPath() {
        Path configured = Paths.get(catalog).toAbsolutePath().normalize();
        if (Files.isRegularFile(configured)) return configured;
        Path local = Paths.get("tools/annotation/resources.json").toAbsolutePath().normalize();
        return Files.isRegularFile(local) ? local : configured;
    }

    public Path resourceRoot() {
        if (resourceRoot == null || resourceRoot.isBlank())
            throw new SdfaException("sdfa.annotation-resource-root is not configured");
        Path root = Paths.get(resourceRoot).toAbsolutePath().normalize();
        if (Files.isDirectory(root.resolve("ecc-rebuild"))) return root.resolve("ecc-rebuild");
        if (Files.isDirectory(root.resolve("ecc"))) return root.resolve("ecc");
        return root;
    }

    public ArrayNode catalog() throws IOException {
        if(localRepository!=null && localRepository.enabled()) return localRepository.catalog();
        JsonNode input = mapper.readTree(catalogPath().toFile());
        if (!input.isArray()) input = input.path("resources");
        if (!input.isArray()) throw new SdfaException("Annotation catalog must contain a resource array");
        ArrayNode result = mapper.createArrayNode();
        Path root = resourceRoot == null || resourceRoot.isBlank() ? null : resourceRoot();
        for (JsonNode entry : input) {
            if (entry.path("id").asText().toLowerCase(java.util.Locale.ROOT).contains("dbnsfp")) continue;
            ObjectNode item = entry.deepCopy();
            Path file = root == null ? null : root.resolve(entry.path("path").asText()).normalize();
            boolean available = entry.path("available").asBoolean(true) && file != null
                    && file.startsWith(root) && Files.isRegularFile(file)
                    && file.toRealPath().startsWith(root.toRealPath());
            item.put("available", available);
            item.put("defaultSelected", available && entry.path("defaultSelected").asBoolean(false));
            if (!available && item.path("unavailableReason").asText("").isBlank())
                item.put("unavailableReason", root == null ? "Annotation resource root is not configured" : "The reference file is not present in the configured bundle");
            result.add(item);
        }
        return result;
    }
}
