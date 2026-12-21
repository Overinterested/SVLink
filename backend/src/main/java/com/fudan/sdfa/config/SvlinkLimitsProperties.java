package com.fudan.sdfa.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

/** Runtime limits for SVLink. Override with an external svlink-server.yml and restart. */
@ConfigurationProperties(prefix = "svlink.limits")
public class SvlinkLimitsProperties {
    private long maxUploadBytes = 500_000_000L;
    private long maxDecompressedBytes = 2_147_483_648L;
    private long maxInputRecords = 50_000L;
    private long maxSvLengthBp = 1_000_000L;
    private int maxPageSize = 100;
    private int maxQueuedTasks = 100;
    private int maxActiveJobs = 1;
    private int maxParallelSlots = 4;
    private int maxConcurrentResultReads = 8;
    private int maxReferenceDetailReads = 8;
    private int heavyIoConcurrency = 1;
    private int downloadConcurrency = 8;
    private int streamExportConcurrency = 2;
    private long streamExportMaxRows = 1_000_000L;
    private long streamExportMaxUncompressedBytes = 2_147_483_648L;
    private long streamExportTimeoutSec = 900L;
    private String javaMaxHeap = "20g";
    private int javaActiveProcessorCount = 4;
    private long taskTimeoutSec = 3_600L;
    private long taskDiskQuotaBytes = 21_474_836_480L;
    private int retentionDays = 15;
    private int maxKeepDays = 15;
    private int exportRetentionHours = 2;
    private double diskHighWatermark = 0.80;
    private double diskCriticalWatermark = 0.90;
    private int sqliteQueryTimeoutSec = 15;
    private int sqliteCacheKib = 4096;
    private int maxResourceThreads = 4;
    private long resultReadWaitMs = 100L;
    private long queuePollIntervalMs = 2000L;
    private long cleanupIntervalMs = 3_600_000L;
    public static final int MAX_REFERENCE_OBJECT_BYTES = 256 * 1024 * 1024;
    private long maxRecordObjectBytes = MAX_REFERENCE_OBJECT_BYTES;
    private int maxResultJsonStringChars = 96_000_000;

    public long getMaxUploadBytes() { return maxUploadBytes; }
    public void setMaxUploadBytes(long v) { maxUploadBytes = v; }
    public long getMaxDecompressedBytes() { return maxDecompressedBytes; }
    public void setMaxDecompressedBytes(long v) { maxDecompressedBytes = v; }
    public long getMaxInputRecords() { return maxInputRecords; }
    public void setMaxInputRecords(long v) { maxInputRecords = v; }
    public long getMaxSvLengthBp() { return maxSvLengthBp; }
    public void setMaxSvLengthBp(long v) { maxSvLengthBp = v; }
    public int getMaxPageSize() { return maxPageSize; }
    public void setMaxPageSize(int v) { maxPageSize = v; }
    public int getMaxQueuedTasks() { return maxQueuedTasks; }
    public void setMaxQueuedTasks(int v) { maxQueuedTasks = v; }
    public int getMaxActiveJobs() { return maxActiveJobs; }
    public void setMaxActiveJobs(int v) { maxActiveJobs = v; }
    public int getMaxParallelSlots() { return maxParallelSlots; }
    public void setMaxParallelSlots(int v) { maxParallelSlots = v; }
    public int getMaxConcurrentResultReads() { return maxConcurrentResultReads; }
    public void setMaxConcurrentResultReads(int v) { maxConcurrentResultReads = v; }
    public int getMaxReferenceDetailReads() { return maxReferenceDetailReads; }
    public void setMaxReferenceDetailReads(int v) { maxReferenceDetailReads = v; }
    public int getHeavyIoConcurrency() { return heavyIoConcurrency; }
    public void setHeavyIoConcurrency(int v) { heavyIoConcurrency = v; }
    public int getDownloadConcurrency() { return downloadConcurrency; }
    public void setDownloadConcurrency(int v) { downloadConcurrency = v; }
    public int getStreamExportConcurrency() { return streamExportConcurrency; }
    public void setStreamExportConcurrency(int v) { streamExportConcurrency = v; }
    public long getStreamExportMaxRows() { return streamExportMaxRows; }
    public void setStreamExportMaxRows(long v) { streamExportMaxRows = v; }
    public long getStreamExportMaxUncompressedBytes() { return streamExportMaxUncompressedBytes; }
    public void setStreamExportMaxUncompressedBytes(long v) { streamExportMaxUncompressedBytes = v; }
    public long getStreamExportTimeoutSec() { return streamExportTimeoutSec; }
    public void setStreamExportTimeoutSec(long v) { streamExportTimeoutSec = v; }
    public String getJavaMaxHeap() { return javaMaxHeap; }
    public void setJavaMaxHeap(String v) { javaMaxHeap = v; }
    public int getJavaActiveProcessorCount() { return javaActiveProcessorCount; }
    public void setJavaActiveProcessorCount(int v) { javaActiveProcessorCount = v; }
    public long getTaskTimeoutSec() { return taskTimeoutSec; }
    public void setTaskTimeoutSec(long v) { taskTimeoutSec = v; }
    public long getTaskDiskQuotaBytes() { return taskDiskQuotaBytes; }
    public void setTaskDiskQuotaBytes(long v) { taskDiskQuotaBytes = v; }
    public int getRetentionDays() { return retentionDays; }
    public void setRetentionDays(int v) { retentionDays = v; }
    public int getMaxKeepDays() { return maxKeepDays; }
    public void setMaxKeepDays(int v) { maxKeepDays = v; }
    public int getExportRetentionHours() { return exportRetentionHours; }
    public void setExportRetentionHours(int v) { exportRetentionHours = v; }
    public double getDiskHighWatermark() { return diskHighWatermark; }
    public void setDiskHighWatermark(double v) { diskHighWatermark = v; }
    public double getDiskCriticalWatermark() { return diskCriticalWatermark; }
    public void setDiskCriticalWatermark(double v) { diskCriticalWatermark = v; }
    public int getSqliteQueryTimeoutSec() { return sqliteQueryTimeoutSec; }
    public void setSqliteQueryTimeoutSec(int v) { sqliteQueryTimeoutSec = v; }
    public int getSqliteCacheKib() { return sqliteCacheKib; }
    public void setSqliteCacheKib(int v) { sqliteCacheKib = v; }
    public int getMaxResourceThreads() { return maxResourceThreads; }
    public void setMaxResourceThreads(int v) { maxResourceThreads = v; }
    public long getResultReadWaitMs() { return resultReadWaitMs; }
    public void setResultReadWaitMs(long v) { resultReadWaitMs = v; }
    public long getQueuePollIntervalMs() { return queuePollIntervalMs; }
    public void setQueuePollIntervalMs(long v) { queuePollIntervalMs = v; }
    public long getCleanupIntervalMs() { return cleanupIntervalMs; }
    public void setCleanupIntervalMs(long v) { cleanupIntervalMs = v; }
    public long getMaxRecordObjectBytes() { return maxRecordObjectBytes; }
    public void setMaxRecordObjectBytes(long v) { maxRecordObjectBytes = v; }
    public int getMaxResultJsonStringChars() { return maxResultJsonStringChars; }
    public void setMaxResultJsonStringChars(int v) { maxResultJsonStringChars = v; }
}
