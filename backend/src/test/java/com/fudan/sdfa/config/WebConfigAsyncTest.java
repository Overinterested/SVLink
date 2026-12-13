package com.fudan.sdfa.config;

import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.servlet.config.annotation.AsyncSupportConfigurer;
import static org.junit.jupiter.api.Assertions.assertEquals;

class WebConfigAsyncTest {
    @Test void asyncResponseAllowsTheConfiguredStreamDeadlineAndCleanup() {
        WebConfig config = new WebConfig(null, null);
        ReflectionTestUtils.setField(config, "streamExportTimeoutSeconds", 60L);
        AsyncSupportConfigurer async = new AsyncSupportConfigurer();
        config.configureAsyncSupport(async);
        assertEquals(70_000L, ReflectionTestUtils.getField(async, "timeout"));
    }
}
