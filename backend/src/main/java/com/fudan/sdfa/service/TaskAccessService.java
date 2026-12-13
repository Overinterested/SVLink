package com.fudan.sdfa.service;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

@Service
public class TaskAccessService {
    private final TaskRepository repository;
    private final Map<String, Integer> leases = new HashMap<>();
    public TaskAccessService(TaskRepository repository) { this.repository = repository; }

    public static String token() {
        byte[] bytes = new byte[32]; new SecureRandom().nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }
    public static String digest(String token) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8))); }
        catch (java.security.NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }
    public static boolean matches(String stored, String token) {
        return stored != null && token != null && MessageDigest.isEqual(stored.getBytes(StandardCharsets.US_ASCII), digest(token).getBytes(StandardCharsets.US_ASCII));
    }
    public Task findTask(String id) {
        return repository.findById(id).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND,"Task not found"));
    }
    public void requireFinished(String id) {
        Task task=repository.findById(id).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND,"Task not found"));
        if(task.getStatus()!=Task.TaskStatus.COMPLETED && task.getStatus()!=Task.TaskStatus.COMPLETED_WITH_ERRORS)
            throw new ResponseStatusException(HttpStatus.CONFLICT,"Task must complete before creating an export");
    }

    public synchronized Lease lease(String id) {
        leases.merge(id,1,Integer::sum); return new Lease(id);
    }
    public synchronized boolean isLeased(String id) { return leases.getOrDefault(id,0)>0; }
    public final class Lease implements AutoCloseable {
        private final String id; private final AtomicBoolean closed = new AtomicBoolean();
        private Lease(String id) { this.id=id; }
        public void close() {
            if (!closed.compareAndSet(false,true)) return;
            synchronized (TaskAccessService.this) { leases.computeIfPresent(id,(key,count)->count<=1?null:count-1); }
        }
    }
}
