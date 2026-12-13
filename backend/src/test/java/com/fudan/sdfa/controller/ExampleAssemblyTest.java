package com.fudan.sdfa.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.service.*;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class ExampleAssemblyTest {
    @Test void grch38ExampleNeverSelectsResourcesFromOtherAssemblies() throws Exception {
        var tasks=mock(TaskService.class);var files=mock(FileService.class);var resources=mock(AnnotationResourceService.class);
        when(files.prepareExampleFile()).thenReturn("example.vcf");
        var catalog=new ObjectMapper().createArrayNode();
        catalog.addObject().put("id","gene37").put("assembly","GRCh37").put("available",true);
        catalog.addObject().put("id","gene38").put("assembly","GRCh38").put("available",true);
        catalog.addObject().put("id","missing38").put("assembly","GRCh38").put("available",false);
        when(resources.catalog()).thenReturn(catalog);
        when(tasks.createTask(eq(Task.TaskType.ANNOTATE),eq(List.of("example.vcf")),any())).thenAnswer(call->{
            Map<String,Object> parameters=call.getArgument(2);
            assertEquals("GRCh38",parameters.get("assembly"));assertEquals(List.of("gene38"),parameters.get("annotation_resources"));
            return Task.builder().id("example").taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.QUEUED).build();
        });
        var controller=new TaskController(tasks,files,mock(TaskAccessService.class),mock(TaskStorageService.class),resources);
        assertEquals(201,controller.submitExample("annotate").getStatusCode().value());
        catalog.remove(1);
        assertThrows(IllegalArgumentException.class,()->controller.submitExample("annotate"));
        verify(tasks,times(1)).createTask(any(),any(),any());
    }
}
