package com.fudan.sdfa.controller;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.config.FeedbackProperties;
import com.fudan.sdfa.service.FeedbackService;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/contact")
public class FeedbackController {
    private final FeedbackProperties settings;
    private final FeedbackService feedback;
    private final ObjectMapper mapper;

    public FeedbackController(FeedbackProperties settings, FeedbackService feedback, ObjectMapper mapper) {
        this.settings = settings;
        this.feedback = feedback;
        this.mapper = mapper;
    }

    @GetMapping("/config")
    public ResponseEntity<Map<String, Object>> config() {
        return ResponseEntity.ok().cacheControl(org.springframework.http.CacheControl.noStore())
                .body(Map.of("enabled", settings.isEnabled(), "retentionDays", settings.getRetentionDays(),
                "maxSubjectLength", 120, "maxMessageLength", 4000));
    }

    @PostMapping(value = "/feedback", consumes = "application/json")
    public ResponseEntity<FeedbackService.Receipt> submit(HttpServletRequest request) throws IOException {
        byte[] body = request.getInputStream().readNBytes(32769);
        if (body.length > 32768) throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "Feedback must be smaller than 32 KiB.");
        try {
            var submission = mapper.readValue(body, FeedbackService.Submission.class);
            return ResponseEntity.status(HttpStatus.CREATED).cacheControl(org.springframework.http.CacheControl.noStore()).body(feedback.submit(submission));
        } catch (JsonProcessingException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid feedback format.");
        }
    }

    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<Map<String, String>> rejected(ResponseStatusException error) {
        var response = ResponseEntity.status(error.getStatusCode()).cacheControl(org.springframework.http.CacheControl.noStore());
        if (error.getStatusCode().value() == 429) response.header("Retry-After", "3600");
        return response.body(Map.of("message", error.getReason() == null ? "Feedback request failed." : error.getReason()));
    }
}
