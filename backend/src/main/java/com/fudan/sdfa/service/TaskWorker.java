package com.fudan.sdfa.service;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import java.time.LocalDateTime;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import java.util.List;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicInteger;
import com.fudan.sdfa.config.SvlinkLimitsProperties;

@Component
public class TaskWorker {
    private static final org.slf4j.Logger log = org.slf4j.LoggerFactory.getLogger(TaskWorker.class);
    private String blockedReason = "";
    private long lastBlockedLog;

    private final HeavyIoBudget heavyIo;
    private final TaskService tasks;
    private final TaskRepository repository;
    private final TaskStorageService storage;
    private final Executor executor;
    private final ObjectMapper mapper;
    private final AtomicInteger activeSlots=new AtomicInteger();
    private volatile boolean ready;
    private final AtomicInteger activeJobs = new AtomicInteger();
    private final java.util.Set<String> dispatched = java.util.concurrent.ConcurrentHashMap.newKeySet();
    private final SvlinkLimitsProperties limits;
    private int maxActiveJobs;
    private int maxParallelSlots;
    @org.springframework.beans.factory.annotation.Autowired
    public TaskWorker(TaskService tasks,TaskRepository repository,TaskStorageService storage,@Qualifier("taskExecutor") Executor executor,ObjectMapper mapper,SvlinkLimitsProperties limits,HeavyIoBudget heavyIo){this.tasks=tasks;this.repository=repository;this.storage=storage;this.executor=executor;this.mapper=mapper;this.limits=limits;this.maxActiveJobs=limits.getMaxActiveJobs();this.maxParallelSlots=limits.getMaxParallelSlots();this.heavyIo=heavyIo;}
    public TaskWorker(TaskService tasks,TaskRepository repository,TaskStorageService storage,Executor executor,ObjectMapper mapper) { this(tasks,repository,storage,executor,mapper,new SvlinkLimitsProperties(),new HeavyIoBudget()); }
    @jakarta.annotation.PostConstruct
    public void validateLimits() {
        if(maxParallelSlots < 2 || maxActiveJobs < 1)
            throw new IllegalArgumentException("max-parallel-slots must be >=2 for weight-two jobs; max-active-jobs must be >=1");
    }
    @EventListener(ApplicationReadyEvent.class)
    public void recover() {
        for(Task task:repository.findByStatus(Task.TaskStatus.RUNNING)) {
            task.setStatus(Task.TaskStatus.FAILED);task.setErrorMessage("Server restarted while the task was running; submit a new task");task.setCompletedAt(LocalDateTime.now());
            try{storage.completed(task);}catch(java.io.IOException error){log.warn("event=task_recovery_storage_failed taskId={}", task.getId(), error);}repository.save(task);
            log.warn("event=task_recovered_after_restart taskId={} status=FAILED", task.getId());
        }
        ready=true;
    }
    @Scheduled(fixedDelayString="${sdfa.queue-poll-interval-ms:2000}")
    public synchronized void poll() {
        if(!ready)return;
        try{if(!storage.mayStart()){blocked("disk_high_watermark",null);return;}}
        catch(java.io.IOException e){blocked("storage_check_failed",e);return;}
        List<Task> queued=repository.findTop10ByStatusOrderByCreatedAtAsc(Task.TaskStatus.QUEUED);
        if(queued.isEmpty()){heavyIo.withdraw("annotation");resumed();}
        for(Task task:queued) {
            if (activeJobs.get() >= Math.max(1,maxActiveJobs)) { blocked("active_job_limit",null); break; }
            if (dispatched.contains(task.getId())) continue;
            int weight=weight(task);
            if(activeSlots.get()+weight>Math.max(1,maxParallelSlots)){blocked("parallel_slot_limit",null);continue;}
            if (!dispatched.add(task.getId())) continue;
            HeavyIoBudget.Lease heavyLease=heavyIo.tryAcquire("annotation");
            if(heavyLease==null){dispatched.remove(task.getId());blocked("heavy_io_limit",null);return;}
            resumed();
            activeJobs.incrementAndGet();
            activeSlots.addAndGet(weight);
            log.info("event=task_dispatched taskId={} weight={} activeJobs={} activeSlots={}", task.getId(), weight, activeJobs.get(), activeSlots.get());
            try{executor.execute(()->{try(heavyLease){tasks.executeTask(task.getId());}finally{activeSlots.addAndGet(-weight);activeJobs.decrementAndGet();dispatched.remove(task.getId());}});}
            catch(RuntimeException e){heavyLease.close();activeSlots.addAndGet(-weight);activeJobs.decrementAndGet();dispatched.remove(task.getId());log.warn("event=task_dispatch_failed taskId={}",task.getId(),e);return;}
        }
    }

    private void resumed() {
        if(!blockedReason.isEmpty()){log.info("event=queue_resumed previousReason={}",blockedReason);blockedReason="";}
    }

    private void blocked(String reason, Exception error) {
        long now=System.nanoTime();
        if(!reason.equals(blockedReason) || now-lastBlockedLog>=java.util.concurrent.TimeUnit.MINUTES.toNanos(5)) {
            if(error==null)log.warn("event=queue_blocked reason={} activeJobs={} maxActiveJobs={} activeSlots={} maxParallelSlots={} errorType=none",reason,activeJobs.get(),maxActiveJobs,activeSlots.get(),maxParallelSlots);
            else log.warn("event=queue_blocked reason={} errorType={}",reason,error.getClass().getSimpleName(),error);
            lastBlockedLog=now;
        }
        blockedReason=reason;
    }

    private int weight(Task task) {
        try {
            Map<?,?> parameters=mapper.readValue(task.getParameters()==null?"{}":task.getParameters(),Map.class);
            Object value=parameters.get("queue_weight");
            if(value instanceof Number) return Math.max(1,Math.min(2,((Number)value).intValue()));
        } catch(Exception ignored) { }
        return 2;
    }
}
