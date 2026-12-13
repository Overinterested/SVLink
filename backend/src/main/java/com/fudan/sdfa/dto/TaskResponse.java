package com.fudan.sdfa.dto;

import java.time.LocalDateTime;

public class TaskResponse {
    private String taskId;
    private String status;
    private String taskType;
    private Integer progressPercent;
    private String message;
    private String errorMessage;
    private String warningMessage;
    private LocalDateTime createdAt;
    private LocalDateTime completedAt;
    private String resultUrl;
    private LocalDateTime expiresAt;
    private LocalDateTime keptUntil;
    private Long storageBytes;

    public TaskResponse() {}

    public TaskResponse(String taskId, String status, String taskType, Integer progressPercent, String message) {
        this.taskId = taskId;
        this.status = status;
        this.taskType = taskType;
        this.progressPercent = progressPercent;
        this.message = message;
    }

    public String getTaskId() { return taskId; }
    public void setTaskId(String taskId) { this.taskId = taskId; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public String getTaskType() { return taskType; }
    public void setTaskType(String taskType) { this.taskType = taskType; }
    public Integer getProgressPercent() { return progressPercent; }
    public void setProgressPercent(Integer progressPercent) { this.progressPercent = progressPercent; }
    public String getMessage() { return message; }
    public void setMessage(String message) { this.message = message; }
    public String getErrorMessage() { return errorMessage; }
    public void setErrorMessage(String errorMessage) { this.errorMessage = errorMessage; }
    public String getWarningMessage() { return warningMessage; }
    public void setWarningMessage(String value) { warningMessage = value; }
    public LocalDateTime getCreatedAt() { return createdAt; }
    public void setCreatedAt(LocalDateTime createdAt) { this.createdAt = createdAt; }
    public LocalDateTime getCompletedAt() { return completedAt; }
    public void setCompletedAt(LocalDateTime completedAt) { this.completedAt = completedAt; }
    public String getResultUrl() { return resultUrl; }
    public void setResultUrl(String resultUrl) { this.resultUrl = resultUrl; }
    public LocalDateTime getExpiresAt() { return expiresAt; }
    public void setExpiresAt(LocalDateTime value) { expiresAt = value; }
    public LocalDateTime getKeptUntil() { return keptUntil; }
    public void setKeptUntil(LocalDateTime value) { keptUntil = value; }
    public Long getStorageBytes() { return storageBytes; }
    public void setStorageBytes(Long value) { storageBytes = value; }
}
