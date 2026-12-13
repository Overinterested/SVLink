package com.fudan.sdfa.controller;

import com.fudan.sdfa.config.TaskAccessInterceptor;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import com.fudan.sdfa.service.FileService;
import com.fudan.sdfa.service.TaskAccessService;
import com.fudan.sdfa.service.TaskExportService;
import com.fudan.sdfa.service.TaskStreamExportService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.task.AsyncTaskExecutor;
import org.springframework.core.task.TaskRejectedException;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerAdapter;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;

class StreamExportDispatchTest {
    @TempDir Path directory;

    @Test void rejectedMvcDispatchReturnsStreamPermitAndTaskLease() throws Exception {
        String taskId = java.util.UUID.randomUUID().toString();
        var repository = mock(TaskRepository.class);
        when(repository.findById(taskId)).thenReturn(Optional.of(
                Task.builder().id(taskId).status(Task.TaskStatus.COMPLETED).build()));
        var access = new TaskAccessService(repository);
        var files = mock(FileService.class);
        when(files.getTaskOutputDirectory(taskId)).thenReturn(directory);
        Files.createFile(directory.resolve("results.sqlite"));
        var streams = mock(TaskStreamExportService.class);
        when(streams.tryAcquire()).thenReturn(true);
        var controller = new ExportController(mock(TaskExportService.class));
        ReflectionTestUtils.setField(controller, "access", access);
        ReflectionTestUtils.setField(controller, "files", files);
        ReflectionTestUtils.setField(controller, "streamExports", streams);

        var mvc = MockMvcBuilders.standaloneSetup(controller).addInterceptors(new TaskAccessInterceptor(access)).build();
        var rejectingExecutor = mock(AsyncTaskExecutor.class);
        when(rejectingExecutor.submit(any(Runnable.class))).thenThrow(new TaskRejectedException("Executor stopped"));
        mvc.getDispatcherServlet().getWebApplicationContext().getBean(RequestMappingHandlerAdapter.class)
                .setTaskExecutor(rejectingExecutor);

        var response = mvc.perform(post("/api/v1/tasks/" + taskId + "/exports/stream")
                .contentType("application/json").content("{}")).andReturn();
        verify(rejectingExecutor).submit(any(Runnable.class));
        response.getRequest().getAsyncContext().complete();

        verify(streams).release();
        assertFalse(access.isLeased(taskId));
    }
}
