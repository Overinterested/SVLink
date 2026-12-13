package com.fudan.sdfa.util;

import java.util.Map;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.Test;
import org.slf4j.MDC;
import static org.junit.jupiter.api.Assertions.*;

class LogContextTest {
    @Test void failedNestedScopesRestoreContextsOnReusedWorker() throws Exception {
        var executor = Executors.newSingleThreadExecutor();
        try {
            executor.submit(() -> {
                MDC.put("worker", "previous");
                assertThrows(IllegalStateException.class, () -> {
                    try (var outer = LogContext.restore(Map.of("requestId", "request-1"))) {
                        try (var inner = LogContext.task("task-1")) {
                            assertEquals("request-1", MDC.get("requestId"));
                            assertEquals("task-1", MDC.get("taskId"));
                        }
                        assertNull(MDC.get("taskId"));
                        throw new IllegalStateException("expected");
                    }
                });
            }).get();
            executor.submit(() -> {
                assertEquals("previous", MDC.get("worker"));
                assertNull(MDC.get("requestId"));
                assertNull(MDC.get("taskId"));
                MDC.clear();
            }).get();
        } finally { executor.shutdownNow(); }
    }
}
