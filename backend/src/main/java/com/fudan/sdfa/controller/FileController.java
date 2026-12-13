package com.fudan.sdfa.controller;

import com.fudan.sdfa.entity.FileEntity;
import com.fudan.sdfa.service.FileService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/files")
@Tag(name = "Files", description = "Private task file upload")
public class FileController {

    private static final Logger log = LoggerFactory.getLogger(FileController.class);
    private final FileService fileService;

    public FileController(FileService fileService) {
        this.fileService = fileService;
    }

    @PostMapping("/upload")
    @Operation(summary = "Upload input file", description = "Upload site-only VCF or BED input")
    public ResponseEntity<Map<String, Object>> uploadFile(@RequestParam("file") MultipartFile file) {
        try {
            FileEntity saved = fileService.uploadFile(file);
            return ResponseEntity.status(HttpStatus.CREATED)
                    .body(Map.of(
                            "fileId", saved.getId(),
                            "fileName", saved.getFileName(),
                            "fileSize", saved.getFileSize(),
                            "recordCount", saved.getRecordCount(),
                            "accessToken", saved.getIssuedAccessToken(),
                            "message", "File uploaded successfully"
                    ));
        } catch (Exception e) {
            if (e instanceof IllegalArgumentException)
                log.warn("event=upload_rejected errorType={}", e.getClass().getSimpleName());
            else log.error("event=upload_failed", e);
            return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                    .body(Map.of("message", e instanceof IllegalArgumentException?e.getMessage():"File upload failed; verify the file format and compression"));
        }
    }
}
