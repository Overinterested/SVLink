package com.fudan.sdfa.entity;

import jakarta.persistence.*;
import lombok.*;
import java.io.Serializable;
import java.time.LocalDateTime;

@Entity
@Table(name = "tasks")
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class Task implements Serializable {

    private static final long serialVersionUID = 1L;

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @Enumerated(EnumType.STRING)
    @Column(name = "task_type", nullable = false)
    private TaskType taskType;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private TaskStatus status;

    @Column(name = "input_files", columnDefinition = "TEXT")
    private String inputFiles;

    @Column(name = "parameters", columnDefinition = "TEXT")
    private String parameters;

    @Column(name = "result_file_path")
    private String resultFilePath;

    @Column(name = "progress_percent")
    private Integer progressPercent;

    @Column(name = "error_message", columnDefinition = "TEXT")
    private String errorMessage;

    @Column(name = "warning_message", columnDefinition = "TEXT")
    private String warningMessage;

    @Column(name = "created_at", nullable = false)
    private LocalDateTime createdAt;

    @Column(name = "started_at")
    private LocalDateTime startedAt;

    @Column(name = "completed_at")
    private LocalDateTime completedAt;

    @Column(name = "updated_at")
    private LocalDateTime updatedAt;

    @Column(name = "result_file_name")
    private String resultFileName;

    @com.fasterxml.jackson.annotation.JsonIgnore
    private String accessTokenHash;

    private LocalDateTime expiresAt;
    private LocalDateTime keptUntil;
    private Long storageBytes;

    public enum TaskType {
        STANDARDIZE, MERGE, ANNOTATE, GWAS
    }

    public enum TaskStatus {
        QUEUED, RUNNING, COMPLETED, COMPLETED_WITH_ERRORS, FAILED, STORAGE_QUOTA_EXCEEDED, EXPIRED
    }
}
