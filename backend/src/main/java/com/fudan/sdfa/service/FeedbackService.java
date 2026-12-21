package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.config.FeedbackProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.*;
import java.nio.file.attribute.PosixFilePermissions;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayDeque;
import java.util.Set;
import java.util.UUID;

@Service
public class FeedbackService {
    private static final Logger log = LoggerFactory.getLogger(FeedbackService.class);
    private static final Set<String> TYPES = Set.of("problem", "annotation", "suggestion", "other");
    private final FeedbackProperties settings;
    private final ObjectMapper mapper;
    private final ArrayDeque<Instant> submissions = new ArrayDeque<>();

    public record Submission(String submissionKey, String type, String subject, String message,
                             String replyEmail, String taskId, String assembly, String resource,
                             String recordId) {}
    public record Receipt(String id, String submittedAt) {}
    public record StoredFeedback(Receipt receipt, Submission submission) {}

    public FeedbackService(FeedbackProperties settings, ObjectMapper mapper) {
        this.settings = settings;
        this.mapper = mapper;
    }

    public synchronized Receipt submit(Submission input) {
        if (!settings.isEnabled()) throw rejected(HttpStatus.SERVICE_UNAVAILABLE, "Feedback submission is disabled in this deployment. Please use email.");
        if (settings.getRetentionDays() < 1 || settings.getMaxStoredSubmissions() < 1 || settings.getMaxSubmissionsPerHour() < 1)
            throw rejected(HttpStatus.SERVICE_UNAVAILABLE, "Feedback configuration requires administrator attention. Please use email.");
        Submission value = validate(input);
        Path directory = Path.of(settings.getDirectory()).toAbsolutePath().normalize();
        Path destination = directory.resolve(value.submissionKey() + ".json");
        Path temporary = null;
        try {
            privateDirectory(directory);
            // The client reuses its key on retry so a lost response cannot create a second submission.
            if (Files.exists(destination)) {
                StoredFeedback existing = mapper.readValue(destination.toFile(), StoredFeedback.class);
                if (!existing.submission().equals(value)) throw rejected(HttpStatus.CONFLICT, "This submission key was already used. Start a new message.");
                return existing.receipt();
            }
            Instant now = Instant.now();
            while (!submissions.isEmpty() && !submissions.peekFirst().isAfter(now.minus(1, ChronoUnit.HOURS))) submissions.removeFirst();
            if (submissions.size() >= settings.getMaxSubmissionsPerHour())
                throw rejected(HttpStatus.TOO_MANY_REQUESTS, "Feedback submission is busy. Please retry later or use email.");
            cleanup();
            try (var paths = Files.list(directory)) {
                if (paths.filter(p -> p.getFileName().toString().endsWith(".json")).limit(settings.getMaxStoredSubmissions()).count() >= settings.getMaxStoredSubmissions())
                    throw rejected(HttpStatus.SERVICE_UNAVAILABLE, "Feedback storage is full. Please use email.");
            }
            Receipt receipt = new Receipt("SVLink-" + UUID.randomUUID(), now.toString());
            temporary = privateTemporary(directory);
            byte[] bytes = mapper.writeValueAsBytes(new StoredFeedback(receipt, value));
            try (FileChannel channel = FileChannel.open(temporary, StandardOpenOption.WRITE)) {
                ByteBuffer buffer = ByteBuffer.wrap(bytes);
                while (buffer.hasRemaining()) channel.write(buffer);
                channel.force(true);
            }
            try { Files.move(temporary, destination, StandardCopyOption.ATOMIC_MOVE); }
            catch (AtomicMoveNotSupportedException e) { Files.move(temporary, destination); }
            submissions.addLast(now);
            log.info("event=feedback_saved feedbackId={} type={}", receipt.id(), value.type());
            return receipt;
        } catch (IOException e) {
            log.error("event=feedback_storage_failed errorType={}", e.getClass().getSimpleName());
            throw rejected(HttpStatus.SERVICE_UNAVAILABLE, "Feedback could not be saved. Your message is still in this form; retry or use email.");
        } finally {
            if (temporary != null) try { Files.deleteIfExists(temporary); } catch (IOException ignored) { /* Retried by cleanup. */ }
        }
    }

    @Scheduled(fixedDelayString = "${svlink.feedback.cleanup-interval-ms:3600000}")
    public synchronized void cleanup() throws IOException {
        if (!settings.isEnabled() || settings.getRetentionDays() < 1) return;
        Path directory = Path.of(settings.getDirectory()).toAbsolutePath().normalize();
        if (!Files.isDirectory(directory)) return;
        Instant cutoff = Instant.now().minus(settings.getRetentionDays(), ChronoUnit.DAYS);
        Instant temporaryCutoff = Instant.now().minus(1, ChronoUnit.DAYS);
        int removed = 0;
        try (var paths = Files.list(directory)) {
            for (Path file : paths.toList()) {
                String name = file.getFileName().toString();
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) continue;
                boolean expired = name.endsWith(".json") && Files.getLastModifiedTime(file).toInstant().isBefore(cutoff);
                boolean staleTemporary = name.startsWith(".feedback-") && name.endsWith(".tmp") && Files.getLastModifiedTime(file).toInstant().isBefore(temporaryCutoff);
                if (expired || staleTemporary) { Files.delete(file); removed++; }
            }
        }
        if (removed > 0) log.info("event=feedback_cleanup removed={}", removed);
    }

    private static Submission validate(Submission value) {
        if (value == null) throw rejected(HttpStatus.BAD_REQUEST, "Feedback is required.");
        String key = text(value.submissionKey(), "Submission key", 36, true);
        try { if (!UUID.fromString(key).toString().equals(key)) throw new IllegalArgumentException(); }
        catch (IllegalArgumentException e) { throw rejected(HttpStatus.BAD_REQUEST, "A valid submission key is required."); }
        String type = text(value.type(), "Feedback type", 20, true);
        if (!TYPES.contains(type)) throw rejected(HttpStatus.BAD_REQUEST, "Choose a feedback type.");
        String email = text(value.replyEmail(), "Reply email", 254, false);
        if (!email.isEmpty() && !email.matches("[^\\s@]+@[^\\s@]+\\.[^\\s@]+")) throw rejected(HttpStatus.BAD_REQUEST, "Enter a valid reply email or leave it empty.");
        return new Submission(key, type, text(value.subject(), "Subject", 120, true),
                text(value.message(), "Message", 4000, true), email,
                text(value.taskId(), "Task ID", 64, false), text(value.assembly(), "Input assembly", 64, false),
                text(value.resource(), "Annotation resource", 120, false), text(value.recordId(), "Reference record ID", 200, false));
    }

    private static String text(String raw, String name, int maximum, boolean required) {
        String value = raw == null ? "" : raw.trim();
        if (value.length() > maximum || required && value.isEmpty() || value.indexOf('\0') >= 0)
            throw rejected(HttpStatus.BAD_REQUEST, name + " must contain " + (required ? "1" : "0") + " to " + maximum + " characters.");
        return value;
    }

    private static void privateDirectory(Path directory) throws IOException {
        try { Files.createDirectories(directory, PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rwx------"))); }
        catch (UnsupportedOperationException e) { Files.createDirectories(directory); }
    }

    private static Path privateTemporary(Path directory) throws IOException {
        try { return Files.createTempFile(directory, ".feedback-", ".tmp", PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------"))); }
        catch (UnsupportedOperationException e) { return Files.createTempFile(directory, ".feedback-", ".tmp"); }
    }

    private static ResponseStatusException rejected(HttpStatus status, String message) {
        return new ResponseStatusException(status, message);
    }
}
