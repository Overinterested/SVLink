package com.fudan.sdfa.util;

import java.util.Map;
import org.slf4j.MDC;

/** Restore the caller's context, including on pooled threads and failed operations. */
public final class LogContext implements AutoCloseable {
    private final Map<String,String> previous = MDC.getCopyOfContextMap();
    private LogContext() { }
    public static LogContext task(String taskId) {
        LogContext scope = new LogContext();
        MDC.put("taskId", taskId);
        return scope;
    }
    public static LogContext restore(Map<String,String> values) {
        LogContext scope = new LogContext();
        MDC.clear();
        if (values != null) MDC.setContextMap(values);
        return scope;
    }
    public static long elapsedMs(long started) {
        return java.util.concurrent.TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
    }
    @Override public void close() {
        MDC.clear();
        if (previous != null) MDC.setContextMap(previous);
    }
}
