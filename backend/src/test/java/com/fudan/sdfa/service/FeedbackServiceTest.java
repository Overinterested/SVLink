package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.config.FeedbackProperties;
import com.fudan.sdfa.controller.FeedbackController;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.server.ResponseStatusException;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class FeedbackServiceTest {
    @TempDir Path directory;
    FeedbackProperties settings;
    FeedbackService service;
    ObjectMapper mapper = new ObjectMapper();
    MockMvc web;

    @BeforeEach void prepare() {
        settings = new FeedbackProperties();
        settings.setDirectory(directory.toString());
        settings.setEnabled(true);
        service = new FeedbackService(settings, mapper);
        web = MockMvcBuilders.standaloneSetup(new FeedbackController(settings, service, mapper)).build();
    }

    FeedbackService.Submission message(String key) {
        return new FeedbackService.Submission(key, "annotation", "Missing record", "Expected this record to match.",
                "test@example.org", "", "GRCh37", "gnomAD", "reference-1");
    }

    @Test void savesPrivateStructuredMessageAndSurvivesServiceRestart() throws Exception {
        var value = message(UUID.randomUUID().toString());
        var receipt = service.submit(value);
        var saved = mapper.readValue(directory.resolve(value.submissionKey() + ".json").toFile(), FeedbackService.StoredFeedback.class);
        assertEquals(value, saved.submission());
        assertEquals(receipt, new FeedbackService(settings, mapper).submit(value));
        assertEquals(1, Files.list(directory).count());
        if (directory.getFileSystem().supportedFileAttributeViews().contains("posix"))
            assertEquals("rw-------", java.nio.file.attribute.PosixFilePermissions.toString(Files.getPosixFilePermissions(directory.resolve(value.submissionKey() + ".json"))));
    }

    @Test void disabledSubmissionDoesNotCreateStorage() {
        settings.setEnabled(false);
        settings.setDirectory(directory.resolve("absent").toString());
        assertEquals(503, assertThrows(ResponseStatusException.class, () -> service.submit(message(UUID.randomUUID().toString()))).getStatusCode().value());
        assertFalse(Files.exists(directory.resolve("absent")));
    }

    @Test void rejectsInvalidEmailUnknownTypeOversizeAndTraversal() {
        var value = message(UUID.randomUUID().toString());
        for (var invalid : new FeedbackService.Submission[]{
                new FeedbackService.Submission("../outside", value.type(), value.subject(), value.message(), "", "", "", "", ""),
                new FeedbackService.Submission(value.submissionKey(), "unknown", value.subject(), value.message(), "", "", "", "", ""),
                new FeedbackService.Submission(value.submissionKey(), value.type(), " ", value.message(), "", "", "", "", ""),
                new FeedbackService.Submission(value.submissionKey(), value.type(), value.subject(), "x".repeat(4001), "", "", "", "", ""),
                new FeedbackService.Submission(value.submissionKey(), value.type(), value.subject(), value.message(), "bad-address", "", "", "", "")})
            assertEquals(400, assertThrows(ResponseStatusException.class, () -> service.submit(invalid)).getStatusCode().value());
    }

    @Test void rateLimitStillAllowsIdempotentRetry() {
        settings.setMaxSubmissionsPerHour(1);
        var value = message(UUID.randomUUID().toString());
        var receipt = service.submit(value);
        assertEquals(receipt, service.submit(value));
        assertEquals(429, assertThrows(ResponseStatusException.class, () -> service.submit(message(UUID.randomUUID().toString()))).getStatusCode().value());
    }

    @Test void capacityIsBoundedAndExpiredMessagesAreRemoved() throws Exception {
        settings.setMaxStoredSubmissions(1);
        var value = message(UUID.randomUUID().toString());
        service.submit(value);
        assertEquals(503, assertThrows(ResponseStatusException.class, () -> service.submit(message(UUID.randomUUID().toString()))).getStatusCode().value());
        Files.setLastModifiedTime(directory.resolve(value.submissionKey() + ".json"), FileTime.from(Instant.now().minus(91, ChronoUnit.DAYS)));
        service.cleanup();
        assertEquals(0, Files.list(directory).count());
        assertNotNull(service.submit(message(UUID.randomUUID().toString())));
    }

    @Test void storageFailureIsHonestAndDoesNotLeakPaths() throws Exception {
        Path file = directory.resolve("not-a-directory");
        Files.writeString(file, "occupied");
        settings.setDirectory(file.toString());
        var error = assertThrows(ResponseStatusException.class, () -> service.submit(message(UUID.randomUUID().toString())));
        assertEquals(503, error.getStatusCode().value());
        assertFalse(error.getReason().contains(directory.toString()));
    }

    @Test void changedPayloadCannotReuseAKey() {
        var original = message(UUID.randomUUID().toString());
        service.submit(original);
        var changed = new FeedbackService.Submission(original.submissionKey(), original.type(), "Another subject", original.message(), "", "", "", "", "");
        assertEquals(409, assertThrows(ResponseStatusException.class, () -> service.submit(changed)).getStatusCode().value());
    }

    @Test void httpContractIncludesConfigReceiptAndBoundedBody() throws Exception {
        web.perform(get("/api/v1/contact/config")).andExpect(status().isOk()).andExpect(jsonPath("$.enabled").value(true));
        web.perform(post("/api/v1/contact/feedback").contentType("application/json").content(mapper.writeValueAsBytes(message(UUID.randomUUID().toString()))))
                .andExpect(status().isCreated()).andExpect(jsonPath("$.id").exists()).andExpect(header().string("Cache-Control", "no-store"));
        web.perform(post("/api/v1/contact/feedback").contentType("application/json").content("x".repeat(32769))).andExpect(status().isPayloadTooLarge());
        web.perform(post("/api/v1/contact/feedback").contentType("application/json").content("{broken")).andExpect(status().isBadRequest());
        settings.setMaxSubmissionsPerHour(1);
        web.perform(post("/api/v1/contact/feedback").contentType("application/json").content(mapper.writeValueAsBytes(message(UUID.randomUUID().toString()))))
                .andExpect(status().isTooManyRequests()).andExpect(header().string("Retry-After", "3600"));
    }
}
