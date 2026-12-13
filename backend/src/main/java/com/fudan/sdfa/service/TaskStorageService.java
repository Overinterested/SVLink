package com.fudan.sdfa.service;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.LinkOption;
import java.time.LocalDateTime;
import java.util.Comparator;
import java.util.Map;

@Service
public class TaskStorageService {
    private static final org.slf4j.Logger log = org.slf4j.LoggerFactory.getLogger(TaskStorageService.class);
    private final TaskRepository repository;
    private final FileService files;
    private final TaskAccessService access;
    @Value("${sdfa.local-repository:}") private String localRepository;
    @Value("${sdfa.retention-days:15}") private int retentionDays=15;
    @Value("${sdfa.max-keep-days:15}") private int maxKeepDays=15;
    @Value("${sdfa.task-disk-quota-bytes:21474836480}") private long quotaBytes=21474836480L;
    @Value("${sdfa.disk-high-watermark:0.8}") private double highWatermark=.8;
    @Value("${sdfa.disk-critical-watermark:0.9}") private double criticalWatermark=.9;
    public TaskStorageService(TaskRepository repository,FileService files,TaskAccessService access){this.repository=repository;this.files=files;this.access=access;}

    public long bytes(Path directory) throws IOException {
        if(!Files.isDirectory(directory,LinkOption.NOFOLLOW_LINKS))return 0;
        try(var paths=Files.walk(directory)) {
            long total=0;
            for(Path path:(Iterable<Path>)paths::iterator) if(Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS)) total=Math.addExact(total,Files.size(path));
            return total;
        }
    }
    public void checkpoint(String id) throws IOException {
        Path directory=files.generateTaskOutputDirectory(id);
        long size=Math.addExact(bytes(directory),files.taskUploadBytes(id));
        if(size>quotaBytes)throw new StorageQuotaException();
        var disk=Files.getFileStore(directory);
        double used=1-(double)disk.getUsableSpace()/disk.getTotalSpace();
        if(used>=criticalWatermark)throw new IOException("Server disk is at the critical watermark; task stopped");
        repository.findById(id).ifPresent(task->{task.setStorageBytes(size);repository.save(task);});
    }
    static final class StorageQuotaException extends IOException {
        StorageQuotaException() { super("Task storage quota exceeded"); }
    }
    public boolean mayStart() throws IOException {
        Path root=files.resultRoot();Files.createDirectories(root);
        var disk=Files.getFileStore(root);
        return 1-(double)disk.getUsableSpace()/disk.getTotalSpace()<highWatermark;
    }
    public void completed(Task task) throws IOException {
        task.setExpiresAt(task.getCompletedAt().plusDays(Math.max(1,retentionDays)));
        task.setStorageBytes(Math.addExact(bytes(files.getTaskOutputDirectory(task.getId())),files.taskUploadBytes(task.getId())));
    }
    public Task keep(String id,int days) {
        if(days<1 || days>Math.min(30,maxKeepDays))throw new IllegalArgumentException("Keep duration must be between 1 and "+Math.min(30,maxKeepDays)+" days");
        synchronized(access) {
            Task task=repository.findById(id).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND,"Task not found"));
            if(!terminal(task))throw new ResponseStatusException(HttpStatus.CONFLICT,"Only completed or failed tasks can be kept");
            LocalDateTime until=LocalDateTime.now().plusDays(days);
            task.setKeptUntil(until);task.setExpiresAt(until);return repository.save(task);
        }
    }
    public Map<String,Object> stats(String id) throws IOException {
        return Map.of("storageBytes",Math.addExact(bytes(files.getTaskOutputDirectory(id)),files.taskUploadBytes(id)),"quotaBytes",quotaBytes,"retentionDays",retentionDays,"maxKeepDays",Math.min(30,maxKeepDays));
    }
    public void delete(String id) throws IOException {
        synchronized(access) {
            Task task=repository.findById(id).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND,"Task not found"));
            if(task.getStatus()==Task.TaskStatus.RUNNING || access.isLeased(id))throw new ResponseStatusException(HttpStatus.CONFLICT,"Task is active or has an active download");
            expire(task);
        }
    }
    private boolean terminal(Task task){return task.getStatus()==Task.TaskStatus.COMPLETED || task.getStatus()==Task.TaskStatus.COMPLETED_WITH_ERRORS || task.getStatus()==Task.TaskStatus.FAILED || task.getStatus()==Task.TaskStatus.STORAGE_QUOTA_EXCEEDED;}
    private void expire(Task task) throws IOException {
        Path directory=files.getTaskOutputDirectory(task.getId());
        if(Files.exists(directory,LinkOption.NOFOLLOW_LINKS)) {
            if(Files.isSymbolicLink(directory))Files.delete(directory);
            else try(var paths=Files.walk(directory)){for(Path path:(Iterable<Path>)paths.sorted(Comparator.reverseOrder())::iterator)Files.deleteIfExists(path);}
        }
        files.removeTaskUploads(task.getId());
        if(localRepository!=null&&!localRepository.isBlank())
            try(var connection=java.sql.DriverManager.getConnection("jdbc:sqlite:"+Path.of(localRepository).resolve("registry.sqlite"));var query=connection.prepareStatement("DELETE FROM pins WHERE owner=?")){query.setString(1,task.getId());query.executeUpdate();}catch(java.sql.SQLException e){throw new IOException("Unable to release task resource pin",e);}
        task.setStatus(Task.TaskStatus.EXPIRED);task.setStorageBytes(0L);task.setResultFilePath(null);repository.save(task);
        log.info("event=task_expired taskId={} resultsAndUploadsRemoved=true",task.getId());
    }
    @Scheduled(fixedDelayString="${sdfa.cleanup-interval-ms:3600000}")
    public void cleanup() {
        long started=System.nanoTime();int expired=0,errors=0;
        for(Task.TaskStatus status:java.util.List.of(Task.TaskStatus.COMPLETED,Task.TaskStatus.COMPLETED_WITH_ERRORS,Task.TaskStatus.FAILED,Task.TaskStatus.STORAGE_QUOTA_EXCEEDED)) {
            for(Task candidate:repository.findByStatus(status)) synchronized(access) {
                Task task=repository.findById(candidate.getId()).orElse(null);
                if(task==null || !terminal(task))continue;
                LocalDateTime expiry=task.getExpiresAt()!=null?task.getExpiresAt():(task.getCompletedAt()==null?task.getCreatedAt():task.getCompletedAt()).plusDays(Math.max(1,retentionDays));
                if(expiry.isAfter(LocalDateTime.now()) || access.isLeased(task.getId()))continue;
                try{expire(task);expired++;}catch(IOException e){errors++;log.warn("event=task_expiry_failed taskId={}",task.getId(),e);}
            }
        }
        synchronized(access) {
            // Keep orphan selection and removal atomic with queue admission's upload assignment.
            try{files.removeOrphanUploads(LocalDateTime.now().minusDays(Math.max(1,retentionDays)));}catch(IOException e){errors++;log.warn("event=orphan_upload_cleanup_failed",e);}
        }
        log.info("event=task_cleanup_completed expiredTasks={} errors={} elapsedMs={}",expired,errors,com.fudan.sdfa.util.LogContext.elapsedMs(started));
    }
}
