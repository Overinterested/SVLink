package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.service.FileService;
import com.fudan.sdfa.service.ResultService;
import com.fudan.sdfa.service.TaskService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.*;

class ResultControllerTest {
    @TempDir Path task;
    @Test void nonexistentTasksCannotReadDetailHtmlOrAssets() throws Exception {
        ResultService results = mock(ResultService.class);
        TaskService tasks = mock(TaskService.class);
        when(tasks.getTaskById("missing")).thenReturn(Optional.empty());
        ResultController controller = new ResultController(results, tasks);
        assertEquals(404, controller.annotation("missing", "v", "gnomAD", "r").getStatusCode().value());
        assertEquals(404, controller.filteredInputRecords("missing", "length", 1, 25).getStatusCode().value());
        assertEquals(404, controller.html("missing").getStatusCode().value());
        assertEquals(404, controller.asset("missing", "/report.js").getStatusCode().value());
        verifyNoInteractions(results);
    }

    @Test void assetCatchAllAcceptsLeadingSlashAndRejectsEscapingPaths() throws Exception {
        FileService files = mock(FileService.class);
        when(files.getTaskOutputDirectory("task")).thenReturn(task);
        ObjectMapper mapper = new ObjectMapper();
        ResultService results = new ResultService(mapper, files, new com.fudan.sdfa.service.AnnotationResourceService(mapper), new com.fudan.sdfa.service.SqliteResultReader(mapper));
        TaskService tasks = mock(TaskService.class);
        when(tasks.getTaskById("task")).thenReturn(Optional.of(mock(Task.class)));
        ResultController controller = new ResultController(results, tasks);
        Path assets = Files.createDirectories(task.resolve("export/assets"));
        Files.writeString(assets.resolve("report.js"), "window.example=1;");
        Path outside = task.resolve("private.txt");
        Files.writeString(outside, "private");
        Files.createSymbolicLink(assets.resolve("linked.txt"), outside);
        assertEquals(200, controller.asset("task", "/report.js").getStatusCode().value());
        assertEquals(404, controller.asset("task", "/../../private.txt").getStatusCode().value());
        assertEquals(404, controller.asset("task", "/linked.txt").getStatusCode().value());
    }

    @Test void malformedFilterBoundsReturnBadRequest() throws Exception {
        ResultService results = mock(ResultService.class);
        TaskService tasks = mock(TaskService.class);
        when(tasks.getTaskById("task")).thenReturn(Optional.of(mock(Task.class)));
        ResultController controller = new ResultController(results, tasks);
        assertEquals(400, controller.variants("task", 1, 25, null, null, null, null, null, null, null, false, Double.NaN, null, false, null, null, null, null, null, null).getStatusCode().value());
        assertEquals(400, controller.variants("task", 1, 25, null, null, null, null, null, null, null, false, .5, .1, false, null, null, null, null, null, null).getStatusCode().value());
        assertEquals(400, controller.variants("task", 1, 25, null, null, 200L, 100L, null, null, null, false, null, null, false, null, null, null, null, null, null).getStatusCode().value());
        assertEquals(400, controller.filteredInputRecords("task", "unsupported", 1, 25).getStatusCode().value());
        assertEquals(400, controller.filteredInputRecords("task", "length", 0, 25).getStatusCode().value());
        verifyNoInteractions(results);
    }

    @Test void filteringEndpointFallsBackToAnnotationInputFiltering() throws Exception {
        FileService files = mock(FileService.class);
        when(files.getTaskOutputDirectory("task")).thenReturn(task);
        ObjectMapper mapper = new ObjectMapper();
        ResultService results = new ResultService(mapper, files, new com.fudan.sdfa.service.AnnotationResourceService(mapper), new com.fudan.sdfa.service.SqliteResultReader(mapper));
        TaskService tasks = mock(TaskService.class);
        when(tasks.getTaskById("task")).thenReturn(Optional.of(mock(Task.class)));
        Path data = Files.createDirectories(task.resolve("export/data"));
        Files.writeString(data.resolve("input-filtering.json"), "{\"annotatedRecords\":6}");

        var response = new ResultController(results, tasks).filtering("task");

        assertEquals(200, response.getStatusCode().value());
        assertEquals(6, response.getBody().path("annotatedRecords").asInt());
    }

    @Test void filteringEndpointFallsBackToTaskRootAnnotationInputFiltering() throws Exception {
        FileService files = mock(FileService.class);
        when(files.getTaskOutputDirectory("task")).thenReturn(task);
        ObjectMapper mapper = new ObjectMapper();
        ResultService results = new ResultService(mapper, files, new com.fudan.sdfa.service.AnnotationResourceService(mapper), new com.fudan.sdfa.service.SqliteResultReader(mapper));
        TaskService tasks = mock(TaskService.class);
        when(tasks.getTaskById("task")).thenReturn(Optional.of(mock(Task.class)));
        Files.writeString(task.resolve("input-filtering.json"), "{\"annotatedRecords\":7}");

        var response = new ResultController(results, tasks).filtering("task");

        assertEquals(200, response.getStatusCode().value());
        assertEquals(7, response.getBody().path("annotatedRecords").asInt());
    }
}
