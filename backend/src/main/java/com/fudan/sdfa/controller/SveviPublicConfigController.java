package com.fudan.sdfa.controller;

import com.fudan.sdfa.config.SveviLimitsProperties;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import java.util.LinkedHashMap;
import java.util.Map;

/** Product-facing limits only; internal paths, heaps and locks stay private. */
@RestController
@RequestMapping("/api/v1/system")
public class SveviPublicConfigController {
    private final SveviLimitsProperties limits;
    private final String productName;
    public SveviPublicConfigController(SveviLimitsProperties limits, @Value("${svevi.product-name:SVEvi}") String productName) {
        this.limits = limits; this.productName = productName;
    }
    @GetMapping("/config")
    public Map<String,Object> config() {
        Map<String,Object> result = new LinkedHashMap<>();
        result.put("productName", productName);
        result.put("maxUploadBytes", limits.getMaxUploadBytes());
        result.put("maxDecompressedBytes", limits.getMaxDecompressedBytes());
        result.put("maxInputRecords", limits.getMaxInputRecords());
        result.put("maxSvLengthBp", limits.getMaxSvLengthBp());
        result.put("maxPageSize", limits.getMaxPageSize());
        result.put("retentionDays", limits.getRetentionDays());
        result.put("exportRetentionHours", limits.getExportRetentionHours());
        result.put("streamExportMaxRows", limits.getStreamExportMaxRows());
        result.put("streamExportMaxUncompressedBytes", limits.getStreamExportMaxUncompressedBytes());
        result.put("streamExportTimeoutSec", limits.getStreamExportTimeoutSec());
        return result;
    }
}
