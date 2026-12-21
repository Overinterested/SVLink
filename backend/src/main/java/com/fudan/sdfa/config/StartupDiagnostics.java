package com.fudan.sdfa.config;

import java.nio.file.Files;
import java.nio.file.Path;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

@Component
public class StartupDiagnostics {
    private static final Logger log = LoggerFactory.getLogger(StartupDiagnostics.class);
    private final Environment environment;
    private final SvlinkLimitsProperties limits;
    public StartupDiagnostics(Environment environment, SvlinkLimitsProperties limits) {
        this.environment = environment; this.limits = limits;
    }
    @EventListener(ApplicationReadyEvent.class)
    public void ready() {
        log.info("event=server_ready pid={} javaVersion={} webHeapMaxBytes={} processors={} profiles={} activeJobs={} queuedTasks={} resourceThreads={} annotationJavaHeap={} resultReads={} streamExports={} retentionDays={} exportRetentionHours={}",
                ProcessHandle.current().pid(), System.getProperty("java.version"), Runtime.getRuntime().maxMemory(),
                Runtime.getRuntime().availableProcessors(), String.join(",", environment.getActiveProfiles()),
                limits.getMaxActiveJobs(), limits.getMaxQueuedTasks(), limits.getMaxResourceThreads(), limits.getJavaMaxHeap(),
                limits.getMaxConcurrentResultReads(), limits.getStreamExportConcurrency(), limits.getRetentionDays(), limits.getExportRetentionHours());
        log.info("event=reference_result_json_configuration maxStringChars={} maxObjectBytes={}",
                limits.getMaxResultJsonStringChars(), limits.getMaxRecordObjectBytes());
        // Explicit allowlist: never dump the Environment, database URLs, credentials or tokens.
        for (String key : new String[]{"sdfa.upload-dir", "sdfa.result-dir", "sdfa.annotation-resource-root", "sdfa.annotation-catalog", "svlink.gene-locus-root", "sdfa.dbnsfp-context-ecc", "sdfa.dbnsfp-context-ecc-grch37", "sdfa.dbnsfp-runtime", "logging.file.name"}) {
            String value = environment.getProperty(key, "");
            log.info("event=storage_configuration property={} path={}", key, value.replaceAll("[\\r\\n\\t]", "_"));
        }
        try {
            Path results = Path.of(environment.getProperty("sdfa.result-dir", "./data/results")).toAbsolutePath();
            while (results != null && !Files.exists(results)) results = results.getParent();
            if (results != null) {
                var disk = Files.getFileStore(results);
                log.info("event=storage_capacity usableBytes={} totalBytes={}", disk.getUsableSpace(), disk.getTotalSpace());
            }
        } catch (java.io.IOException error) { log.warn("event=storage_capacity_failed errorType={}", error.getClass().getSimpleName(), error); }
    }
}
