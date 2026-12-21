package com.fudan.sdfa.exception;

import com.fudan.sdfa.config.SvlinkLimitsProperties;
import com.fudan.sdfa.dto.TaskResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class GlobalExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);
    private final SvlinkLimitsProperties limits;

    public GlobalExceptionHandler(SvlinkLimitsProperties limits) {
        this.limits = limits;
    }

    @ExceptionHandler(org.springframework.web.multipart.MaxUploadSizeExceededException.class)
    public ResponseEntity<TaskResponse> handleUploadSize(org.springframework.web.multipart.MaxUploadSizeExceededException e) {
        log.warn("event=operation_rejected status=413 errorType=MaxUploadSizeExceededException");
        return ResponseEntity.status(HttpStatus.PAYLOAD_TOO_LARGE)
                .body(new TaskResponse(null, "FAILED", null, 0, String.format(java.util.Locale.US,
                        "This upload exceeds the configured request limit of %,d bytes.", limits.getMaxUploadBytes())));
    }

    @ExceptionHandler(org.springframework.web.server.ResponseStatusException.class)
    public ResponseEntity<TaskResponse> handleStatus(org.springframework.web.server.ResponseStatusException e) {
        log.warn("event=operation_rejected status={} errorType={}",e.getStatusCode().value(),e.getClass().getSimpleName());
        return ResponseEntity.status(e.getStatusCode()).body(new TaskResponse(null,"FAILED",null,0,e.getReason()));
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<TaskResponse> handleValidation(IllegalArgumentException e) {
        log.warn("event=operation_rejected status=400 errorType=IllegalArgumentException");
        return ResponseEntity.badRequest().body(new TaskResponse(null,"FAILED",null,0,e.getMessage()));
    }

    @ExceptionHandler(java.io.IOException.class)
    public ResponseEntity<TaskResponse> handleResultIo(java.io.IOException e) {
        if(e.getCause() instanceof java.sql.SQLException sql && sql.getErrorCode()==9){
            log.warn("event=result_query_timeout status=503 errorType=SQLException sqlErrorCode=9");
            return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE).header("Retry-After","1")
                    .body(new TaskResponse(null,"BUSY",null,0,"Result query exceeded the time budget; narrow the filters and retry"));
        }
        log.error("Unable to read result: {}",e.getMessage(),e);
        return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                .body(new TaskResponse(null,"FAILED",null,0,"Unable to read task result"));
    }

    @ExceptionHandler(SdfaException.class)
    public ResponseEntity<TaskResponse> handleSdfaException(SdfaException e) {
        log.warn("event=operation_rejected errorType={}", e.getClass().getSimpleName(), e);
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(new TaskResponse(null, "FAILED", null, 0, e.getMessage()));
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<TaskResponse> handleGeneralException(Exception e) {
        log.error("Unexpected error: {}", e.getMessage(), e);
        return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                .body(new TaskResponse(null, "FAILED", null, 0, "Internal server error"));
    }
}
