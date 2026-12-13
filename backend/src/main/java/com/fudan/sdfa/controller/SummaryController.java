package com.fudan.sdfa.controller;

import com.fudan.sdfa.dto.SvSummaryResponse;
import com.fudan.sdfa.result.SummaryEccReader;
import com.fudan.sdfa.service.FileService;
import com.fudan.sdfa.service.TaskService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.nio.file.Path;

@RestController
@RequestMapping("/api/v1/tasks")
@Tag(name = "SV Summary", description = "ECC-backed structural variant summary")
public class SummaryController {

    private final TaskService taskService;
    private final FileService fileService;
    private final SummaryEccReader summaryEccReader;

    public SummaryController(TaskService taskService, FileService fileService,
                             SummaryEccReader summaryEccReader) {
        this.taskService = taskService;
        this.fileService = fileService;
        this.summaryEccReader = summaryEccReader;
    }

    @GetMapping("/{taskId}/summary")
    @Operation(summary = "Read task SV summary")
    public ResponseEntity<SvSummaryResponse> summary(@PathVariable String taskId) throws Exception {
        if (taskService.getTaskById(taskId).isEmpty()) return ResponseEntity.notFound().build();
        return ResponseEntity.ok(summaryEccReader.readTask(fileService.getTaskOutputDirectory(taskId)));
    }
}
