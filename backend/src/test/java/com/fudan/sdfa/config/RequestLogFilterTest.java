package com.fudan.sdfa.config;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import jakarta.servlet.AsyncEvent;
import java.io.IOException;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.mock.web.*;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.servlet.HandlerMapping;
import static org.junit.jupiter.api.Assertions.*;

class RequestLogFilterTest {
    @Test void submissionAndStatsRoutesAreNotMistakenForTaskIds() throws Exception {
        var filter=new RequestLogFilter();
        for(String route:new String[]{"annotate","standardize","merge","gwas","stats"}){
            filter.doFilter(new MockHttpServletRequest("POST","/svlink/api/v1/tasks/"+route),
                    new MockHttpServletResponse(),(req,res)->assertNull(MDC.get("taskId")));
            assertNull(MDC.get("taskId"));
        }
    }
    @Test void unhandledExceptionIsNotReportedAsSuccessful200() throws Exception {
        var filter=new RequestLogFilter();
        Logger logger=(Logger)LoggerFactory.getLogger(RequestLogFilter.class);
        var capture=new ListAppender<ILoggingEvent>();capture.start();logger.addAppender(capture);
        try{
            var request=new MockHttpServletRequest("GET","/api/v1/system/config");
            var response=new MockHttpServletResponse();
            assertThrows(jakarta.servlet.ServletException.class,()->filter.doFilter(request,response,(req,res)->{throw new jakarta.servlet.ServletException("private");}));
            assertEquals(1,capture.list.size());String message=capture.list.get(0).getFormattedMessage();
            assertTrue(message.contains("status=500"));assertTrue(message.contains("responseStatus=200"));
            assertTrue(message.contains("outcome=FAILED"));assertFalse(message.contains("private"));
        }finally{logger.detachAppender(capture);}
    }
    @Test void requestHasServerGeneratedIdAndNoSensitiveFieldsOrMdcLeak() throws Exception {
        var filter = new RequestLogFilter();
        ReflectionTestUtils.setField(filter, "successfulRequests", true);
        Logger logger = (Logger) LoggerFactory.getLogger(RequestLogFilter.class);
        var capture = new ListAppender<ILoggingEvent>() {
            @Override protected void append(ILoggingEvent e) { e.prepareForDeferredProcessing(); super.append(e); }
        };
        capture.start(); logger.addAppender(capture);
        MDC.put("caller", "preserved");
        try {
            var request = new MockHttpServletRequest("GET", "/svlink/api/v1/tasks/task-123/variants");
            request.setQueryString("query=private-gene&token=private-token");
            request.addHeader("Authorization", "private-authorization");
            request.addHeader("X-Request-ID", "malicious-id");
            request.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/api/v1/tasks/{taskId}/variants");
            var response = new MockHttpServletResponse();
            filter.doFilter(request, response, (req, res) -> {
                assertEquals("task-123", MDC.get("taskId"));
                assertEquals(response.getHeader("X-Request-ID"), MDC.get("requestId"));
            });
            assertDoesNotThrow(() -> java.util.UUID.fromString(response.getHeader("X-Request-ID")));
            assertEquals(1, capture.list.size());
            var entry = capture.list.get(0);
            assertTrue(entry.getFormattedMessage().contains("status=200"));
            assertFalse(entry.getFormattedMessage().contains("private"));
            assertFalse(entry.getFormattedMessage().contains("task-123"));
            assertEquals("task-123", entry.getMDCPropertyMap().get("taskId"));
            assertNull(MDC.get("requestId")); assertEquals("preserved", MDC.get("caller"));
        } finally { MDC.clear(); logger.detachAppender(capture); }
    }
    @Test void asyncCompletionIsLoggedOnceAndIncludesStreamFailure() throws Exception {
        var filter = new RequestLogFilter();
        Logger logger = (Logger) LoggerFactory.getLogger(RequestLogFilter.class);
        var capture = new ListAppender<ILoggingEvent>(); capture.start(); logger.addAppender(capture);
        try {
            var request = new MockHttpServletRequest("POST", "/api/v1/tasks/task-1/exports/stream");
            request.setAsyncSupported(true);
            request.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/api/v1/tasks/{taskId}/exports/stream");
            var response = new MockHttpServletResponse();
            filter.doFilter(request, response, (req, res) -> req.startAsync());
            assertTrue(capture.list.isEmpty()); assertNull(MDC.get("requestId"));
            var async = (MockAsyncContext) request.getAsyncContext();
            for (var listener : async.getListeners()) {
                listener.onError(new AsyncEvent(async, new IOException("private-output-content")));
                listener.onComplete(new AsyncEvent(async)); listener.onComplete(new AsyncEvent(async));
            }
            assertEquals(1, capture.list.size());
            assertTrue(capture.list.get(0).getFormattedMessage().contains("errorType=IOException"));
            assertFalse(capture.list.get(0).getFormattedMessage().contains("private"));
        } finally { logger.detachAppender(capture); }
    }
}
