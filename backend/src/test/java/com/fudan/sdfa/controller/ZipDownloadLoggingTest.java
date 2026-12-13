package com.fudan.sdfa.controller;

import com.fudan.sdfa.service.*;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import java.nio.file.*;
import java.io.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.slf4j.*;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ZipDownloadLoggingTest {
    @TempDir Path directory;
    @Test void successAndBrokenClientHaveCorrelationAndReleaseLease() throws Exception {
        Files.writeString(directory.resolve("index.html"),"<html>report</html>");
        var access=new TaskAccessService(mock(com.fudan.sdfa.repository.TaskRepository.class));
        var controller=new TaskController(mock(TaskService.class),mock(FileService.class),access,mock(TaskStorageService.class),mock(AnnotationResourceService.class));
        var logger=(Logger)LoggerFactory.getLogger(TaskController.class);
        var capture=new ListAppender<ILoggingEvent>(){
            @Override protected void append(ILoggingEvent event){event.prepareForDeferredProcessing();super.append(event);}
        };capture.start();logger.addAppender(capture);
        MDC.put("requestId","request-zip");
        try{
            StreamingResponseBody body=ReflectionTestUtils.invokeMethod(controller,"zipDirectory","task-zip",directory,true);
            MDC.clear();
            body.writeTo(new ByteArrayOutputStream());assertFalse(access.isLeased("task-zip"));
            assertThrows(IOException.class,()->body.writeTo(new OutputStream(){@Override public void write(int value)throws IOException{throw new IOException("client disconnected");}}));
            assertFalse(access.isLeased("task-zip"));assertNull(MDC.get("requestId"));
            assertEquals(2,capture.list.size());
            assertTrue(capture.list.get(0).getFormattedMessage().contains("outcome=COMPLETED"));
            assertTrue(capture.list.get(1).getFormattedMessage().contains("outcome=FAILED"));
            for(var event:capture.list){assertEquals("task-zip",event.getMDCPropertyMap().get("taskId"));assertEquals("request-zip",event.getMDCPropertyMap().get("requestId"));}
        }finally{MDC.clear();logger.detachAppender(capture);}
    }
}
