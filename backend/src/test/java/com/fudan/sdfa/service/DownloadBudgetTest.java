package com.fudan.sdfa.service;

import jakarta.servlet.*;
import jakarta.servlet.http.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.*;
import java.io.*;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class DownloadBudgetTest {
    @TempDir Path root;
    @Test void rangeDownloadsReleaseCapacityAndRejectUnsatisfiableRanges() throws Exception {
        Path file=root.resolve("variants.tsv.gz");Files.writeString(file,"0123456789");
        DownloadBudget budget=new DownloadBudget();
        try {
            for(int i=0;i<10;i++){
                var request=mock(HttpServletRequest.class);var response=mock(HttpServletResponse.class);var async=mock(AsyncContext.class);
                when(request.getHeader("Range")).thenReturn("bytes=2-4");when(request.startAsync()).thenReturn(async);
                var bytes=new ByteArrayOutputStream();var completed=new java.util.concurrent.CountDownLatch(1);doAnswer(call->{completed.countDown();return null;}).when(async).complete();
                ServletOutputStream stream=new ServletOutputStream(){public boolean isReady(){return true;}public void setWriteListener(WriteListener value){throw new AssertionError("Use the standard blocking servlet stream");}public void write(int b){bytes.write(b);}};
                when(response.getOutputStream()).thenReturn(stream);budget.send(file,request,response);assertTrue(completed.await(3,java.util.concurrent.TimeUnit.SECONDS));
                assertEquals("234",bytes.toString());verify(response).setStatus(206);verify(response).setHeader("Content-Range","bytes 2-4/10");verify(async,atLeastOnce()).complete();
            }
            var request=mock(HttpServletRequest.class);var response=mock(HttpServletResponse.class);when(request.getHeader("Range")).thenReturn("bytes=100-200");
            assertThrows(org.springframework.web.server.ResponseStatusException.class,()->budget.send(file,request,response));verify(response).setHeader("Content-Range","bytes */10");
        } finally {budget.stop();}
    }
    @Test void saturatedWriterPoolReturnsRetryableResponseWithoutArtifactHeaders() throws Exception {
        Path file=Files.writeString(root.resolve("rejected.gz"),"artifact");var budget=new DownloadBudget();
        var writers=(java.util.concurrent.ThreadPoolExecutor)org.springframework.test.util.ReflectionTestUtils.getField(budget,"writers");writers.shutdown();
        var request=mock(HttpServletRequest.class);var async=mock(AsyncContext.class);when(request.startAsync()).thenReturn(async);
        var response=new org.springframework.mock.web.MockHttpServletResponse();var releases=new java.util.concurrent.atomic.AtomicInteger();
        response.setHeader("X-Request-ID","server-generated");response.setHeader("Access-Control-Allow-Origin","https://example.org");
        try {
            assertDoesNotThrow(()->budget.send(file,request,response,releases::incrementAndGet));
            assertEquals(429,response.getStatus());assertEquals("2",response.getHeader("Retry-After"));
            assertNull(response.getHeader("Content-Length"));assertNull(response.getHeader("Content-Disposition"));
            assertEquals("server-generated",response.getHeader("X-Request-ID"));assertEquals("https://example.org",response.getHeader("Access-Control-Allow-Origin"));
            assertEquals(1,releases.get());verify(async,times(1)).complete();
            var slots=(java.util.concurrent.Semaphore)org.springframework.test.util.ReflectionTestUtils.getField(budget,"slots");assertEquals(8,slots.availablePermits());
        }finally{budget.stop();}
    }

    @Test void actualTomcatLargeDownloadAndRangePreserveEveryByte() throws Exception {
        byte[] source=new byte[2*1024*1024+117];new java.util.Random(554).nextBytes(source);Path file=Files.write(root.resolve("tomcat.gz"),source);
        var tomcat=new org.apache.catalina.startup.Tomcat();tomcat.setBaseDir(Files.createDirectory(root.resolve("tomcat")).toString());tomcat.setPort(0);tomcat.getConnector();
        var context=tomcat.addContext("",root.toString());var budget=new DownloadBudget();
        var servlet=new HttpServlet(){protected void doGet(HttpServletRequest request,HttpServletResponse response) throws IOException{budget.send(file,request,response);}};
        var wrapper=org.apache.catalina.startup.Tomcat.addServlet(context,"download",servlet);wrapper.setAsyncSupported(true);context.addServletMappingDecoded("/download","download");
        try{
            tomcat.start();var uri=java.net.URI.create("http://127.0.0.1:"+tomcat.getConnector().getLocalPort()+"/download");
            var client=java.net.http.HttpClient.newHttpClient();var body=client.send(java.net.http.HttpRequest.newBuilder(uri).timeout(java.time.Duration.ofSeconds(10)).build(),java.net.http.HttpResponse.BodyHandlers.ofByteArray());assertEquals(200,body.statusCode());assertArrayEquals(source,body.body());
            var ranged=client.send(java.net.http.HttpRequest.newBuilder(uri).header("Range","bytes=524288-1600000").timeout(java.time.Duration.ofSeconds(10)).build(),java.net.http.HttpResponse.BodyHandlers.ofByteArray());assertEquals(206,ranged.statusCode());assertArrayEquals(java.util.Arrays.copyOfRange(source,524288,1600001),ranged.body());
        }finally{budget.stop();tomcat.stop();tomcat.destroy();}
    }

    @Test void eightStalledClientsBoundCapacityAndDisconnectRestoresIt() throws Exception {
        Path file=root.resolve("file");Files.writeString(file,"data");DownloadBudget budget=new DownloadBudget();var listeners=new java.util.ArrayList<AsyncListener>();var blocked=new java.util.concurrent.CountDownLatch(8);var hold=new java.util.concurrent.CountDownLatch(1);var released=new java.util.concurrent.atomic.AtomicInteger();
        try {
            for(int i=0;i<8;i++){
                var request=mock(HttpServletRequest.class);var response=mock(HttpServletResponse.class);var async=mock(AsyncContext.class);when(request.startAsync()).thenReturn(async);
                var output=mock(ServletOutputStream.class);doAnswer(call->{listeners.add(call.getArgument(0));return null;}).when(async).addListener(any());
                doAnswer(call->{blocked.countDown();try{hold.await();}catch(InterruptedException e){throw new IOException("Interrupted");}return null;}).when(output).write(any(byte[].class),anyInt(),anyInt());when(response.getOutputStream()).thenReturn(output);budget.send(file,request,response,released::incrementAndGet);
            }
            assertTrue(blocked.await(3,java.util.concurrent.TimeUnit.SECONDS));assertEquals(0,released.get(),"Task lease must outlive controller return");
            assertThrows(org.springframework.web.server.ResponseStatusException.class,()->budget.send(file,mock(HttpServletRequest.class),mock(HttpServletResponse.class)));
            // Advance the stalled writer's progress clock instead of sleeping 30 seconds.
            org.springframework.test.util.ReflectionTestUtils.setField(listeners.get(0),"progress",System.nanoTime()-java.util.concurrent.TimeUnit.SECONDS.toNanos(31));
            org.springframework.test.util.ReflectionTestUtils.invokeMethod(listeners.get(0),"tick");
            listeners.get(0).onError(null);
            var slots=(java.util.concurrent.Semaphore)org.springframework.test.util.ReflectionTestUtils.getField(budget,"slots");assertEquals(1,slots.availablePermits());assertEquals(1,released.get(),"Timeout releases task lease once");
        }finally{hold.countDown();for(var listener:listeners)listener.onError(null);budget.stop();}
    }
}
