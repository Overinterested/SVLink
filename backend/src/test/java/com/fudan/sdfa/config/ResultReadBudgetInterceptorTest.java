package com.fudan.sdfa.config;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import static org.junit.jupiter.api.Assertions.*;

class ResultReadBudgetInterceptorTest {
    MockHttpServletRequest request(String path) {return new MockHttpServletRequest("GET",path);}

    @Test void summaryFallbackUsesTheResultReadBudget() throws Exception {
        var gate=new ResultReadBudgetInterceptor(1,0);
        var summary=request("/api/v1/tasks/task/summary");
        assertTrue(gate.preHandle(summary,new MockHttpServletResponse(),new Object()));
        var busy=new MockHttpServletResponse();
        assertFalse(gate.preHandle(request("/api/v1/tasks/task/variants"),busy,new Object()));
        assertEquals(429,busy.getStatus());
        gate.afterCompletion(summary,new MockHttpServletResponse(),new Object(),null);
        assertTrue(gate.preHandle(request("/api/v1/tasks/task/summary"),new MockHttpServletResponse(),new Object()));
    }

    @Test void overloadedReadsAreBoundedAndCompletionReleasesExactlyOnce() throws Exception {
        var gate=new ResultReadBudgetInterceptor(1,0);
        var one=request("/api/v1/tasks/task/variants/by-key/v1/genome-locus");
        assertTrue(gate.preHandle(one,new MockHttpServletResponse(),new Object()));
        var busy=new MockHttpServletResponse();
        assertFalse(gate.preHandle(request("/api/v1/tasks/task/exports/fields"),busy,new Object()));
        assertEquals(429,busy.getStatus());assertEquals("1",busy.getHeader("Retry-After"));
        gate.afterCompletion(one,new MockHttpServletResponse(),new Object(),null);
        gate.afterCompletion(one,new MockHttpServletResponse(),new Object(),null);
        var two=request("/api/v1/tasks/task/variants");
        assertTrue(gate.preHandle(two,new MockHttpServletResponse(),new Object()));
        assertFalse(gate.preHandle(request("/api/v1/tasks/task/variants"),new MockHttpServletResponse(),new Object()));
        gate.afterCompletion(two,new MockHttpServletResponse(),new Object(),null);
    }

    @Test void histogramDataAndExportValidationShareReadSlotsButDownloadsRemainSeparate() throws Exception {
        var gate=new ResultReadBudgetInterceptor(1,0);
        var data=request("/api/v1/tasks/task/exports/export/data");assertTrue(gate.preHandle(data,new MockHttpServletResponse(),new Object()));
        var post=new MockHttpServletRequest("POST","/api/v1/tasks/task/exports");assertFalse(gate.preHandle(post,new MockHttpServletResponse(),new Object()));
        assertTrue(gate.preHandle(request("/api/v1/tasks/task/exports/export/download"),new MockHttpServletResponse(),new Object()));
        gate.afterCompletion(data,new MockHttpServletResponse(),new Object(),null);assertTrue(gate.preHandle(post,new MockHttpServletResponse(),new Object()));
    }

    @Test void statusPollingAndStaticAssetsDoNotConsumeDatabaseReadSlots() throws Exception {
        var gate=new ResultReadBudgetInterceptor(1,0);
        assertTrue(gate.preHandle(request("/api/v1/tasks/task"),new MockHttpServletResponse(),new Object()));
        assertTrue(gate.preHandle(request("/api/v1/tasks/task/export/assets/report.js"),new MockHttpServletResponse(),new Object()));
        var variants=request("/api/v1/tasks/task/variants");
        assertTrue(gate.preHandle(variants,new MockHttpServletResponse(),new Object()));
        gate.afterCompletion(variants,new MockHttpServletResponse(),new Object(),null);
        var stream=request("/api/v1/tasks/task/exports/stream");
        assertTrue(gate.preHandle(stream,new MockHttpServletResponse(),new Object()));
        gate.afterCompletion(stream,new MockHttpServletResponse(),new Object(),null);
    }
}
