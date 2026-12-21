package com.fudan.sdfa.service;

import org.springframework.stereotype.Service;
import java.util.concurrent.Semaphore;
import java.util.concurrent.atomic.AtomicBoolean;
import com.fudan.sdfa.config.SvlinkLimitsProperties;

/** One heavy disk operation across annotation, statistics and export. */
@Service
public class HeavyIoBudget {
    private final Semaphore slots;
    private final java.util.LinkedHashSet<String> waiting = new java.util.LinkedHashSet<>();
    @org.springframework.beans.factory.annotation.Autowired
    public HeavyIoBudget(SvlinkLimitsProperties limits) { slots = new Semaphore(Math.max(1, limits.getHeavyIoConcurrency()), true); }
    public HeavyIoBudget() { slots = new Semaphore(1, true); }
    public Lease tryAcquire() { return tryAcquire("default"); }
    /** Polling clients retain FIFO interest without occupying a worker while waiting. */
    public synchronized Lease tryAcquire(String owner) {
        waiting.add(owner);
        if(!waiting.iterator().next().equals(owner)||!slots.tryAcquire())return null;
        waiting.remove(owner);return new Lease();
    }
    public synchronized void withdraw(String owner) { waiting.remove(owner); }
    public final class Lease implements AutoCloseable {
        private final AtomicBoolean closed = new AtomicBoolean();
        @Override public void close() { if (closed.compareAndSet(false, true)) slots.release(); }
    }
}
