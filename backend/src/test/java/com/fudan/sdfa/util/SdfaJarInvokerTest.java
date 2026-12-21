package com.fudan.sdfa.util;

import com.fudan.sdfa.service.AnnotationResourceService;
import com.fudan.sdfa.exception.SdfaException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.util.ReflectionTestUtils;
import java.nio.file.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class SdfaJarInvokerTest {
    @TempDir Path root;

    @Test void fourWorkersReachTheRealProcessCommand() throws Exception {
        var resources=mock(AnnotationResourceService.class);
        when(resources.catalogPath()).thenReturn(root.resolve("catalog.json"));
        when(resources.resourceRoot()).thenReturn(root);
        var service=new SdfaJarInvoker(resources);
        Path java=Files.writeString(root.resolve("java-fixture"),"#!/bin/sh\nprintf '%s\\n' \"$@\" > args.txt\nprintf done > result.txt\n");
        assertTrue(java.toFile().setExecutable(true));
        Path jar=Files.writeString(root.resolve("engine.jar"),"fixture");
        ReflectionTestUtils.setField(service,"javaCommand",java.toString());
        ReflectionTestUtils.setField(service,"jarPath",jar.toString());
        ReflectionTestUtils.setField(service,"mainClass","edu.sysu.pmglab.sdfa.command.SDFAProgram");
        ReflectionTestUtils.setField(service,"maxResourceThreads",4);
        ReflectionTestUtils.setField(service,"javaMaxHeap","20g");
        ReflectionTestUtils.setField(service,"timeoutSeconds",5L);
        for(int requested:List.of(1,2,4,99)){
            Path out=Files.createDirectory(root.resolve("out"+requested));
            String assembly=requested==1?"GRCh37":requested==2?"T2T-CHM13v2.0":"GRCh38";
            service.annotateEcc(root.resolve("input.vcf").toString(),out,new String[]{"gnomad_sv"},Map.of("threads",requested,"assembly",assembly));
            List<String> args=Files.readAllLines(out.resolve("args.txt"));
            assertEquals(assembly,args.get(args.indexOf("--assembly")+1));
            assertTrue(args.contains("-Xmx20g"),args.toString());
            assertTrue(args.contains("-XX:ActiveProcessorCount=4"),args.toString());
            assertEquals(String.valueOf(Math.min(4,requested)),args.get(args.indexOf("--threads")+1));
            assertEquals(1,args.stream().filter("--threads"::equals).count());
        }
        Path defaults=Files.createDirectory(root.resolve("defaults"));
        service.annotateEcc(root.resolve("input.vcf").toString(),defaults,new String[]{"gnomad_sv"},Map.of());
        List<String> defaultArgs=Files.readAllLines(defaults.resolve("args.txt"));
        assertEquals("4",defaultArgs.get(defaultArgs.indexOf("--threads")+1));
        Files.writeString(defaults.resolve("sdfa.log"),"previous-stage-output\n");
        service.annotateEcc(root.resolve("input.vcf").toString(),defaults,new String[]{"gnomad_sv"},Map.of());
        assertTrue(Files.readString(defaults.resolve("sdfa.log")).startsWith("previous-stage-output\n"));
        ReflectionTestUtils.setField(service,"maxResourceThreads",3);
        ReflectionTestUtils.setField(service,"javaMaxHeap","6g");
        ReflectionTestUtils.setField(service,"javaActiveProcessorCount",3);
        Path custom=Files.createDirectory(root.resolve("custom"));
        service.annotateEcc(root.resolve("input.vcf").toString(),custom,new String[]{"gnomad_sv"},Map.of());
        List<String> customArgs=Files.readAllLines(custom.resolve("args.txt"));
        assertTrue(customArgs.contains("-Xmx6g"));
        assertTrue(customArgs.contains("-XX:ActiveProcessorCount=3"));
        assertEquals("3",customArgs.get(customArgs.indexOf("--threads")+1));
        for(Object value:List.of(0,-1,1.5,"not-a-number"))
            assertThrows(IllegalArgumentException.class,()->service.annotateEcc(root.resolve("input.vcf").toString(),custom,
                    new String[]{"gnomad_sv"},Map.of("threads",value)));
    }

    @Test void runtimeLimitsRejectInvalidConfigurationBeforeTasks() {
        var service=new SdfaJarInvoker(mock(AnnotationResourceService.class));
        ReflectionTestUtils.setField(service,"timeoutSeconds",3600L);
        ReflectionTestUtils.invokeMethod(service,"validateRuntimeLimits");
        for(String heap:List.of("0g","-1g","20 g","20g -Xmx40g","")){
            ReflectionTestUtils.setField(service,"javaMaxHeap",heap);
            assertThrows(IllegalArgumentException.class,()->ReflectionTestUtils.invokeMethod(service,"validateRuntimeLimits"));
        }
        ReflectionTestUtils.setField(service,"javaMaxHeap","6g");
        for(int threads:List.of(0,-1,65)){
            ReflectionTestUtils.setField(service,"maxResourceThreads",threads);
            assertThrows(IllegalArgumentException.class,()->ReflectionTestUtils.invokeMethod(service,"validateRuntimeLimits"));
        }
        ReflectionTestUtils.setField(service,"maxResourceThreads",4);
        ReflectionTestUtils.setField(service,"javaActiveProcessorCount",0);
        assertThrows(IllegalArgumentException.class,()->ReflectionTestUtils.invokeMethod(service,"validateRuntimeLimits"));
    }

    @Test void timingReportCannotSatisfyAnnotationOutputCheck() throws Exception {
        var resources = mock(AnnotationResourceService.class);
        when(resources.catalogPath()).thenReturn(root.resolve("catalog.json"));
        when(resources.resourceRoot()).thenReturn(root);
        var service = new SdfaJarInvoker(resources);
        Path tool = Files.writeString(root.resolve("time-fixture"), """
                #!/bin/sh
                report=$4
                shift 5
                "$@"
                status=$?
                printf 'svlink_metrics 0.12 4321\\n' > "$report"
                exit "$status"
                """);
        assertTrue(tool.toFile().setExecutable(true));
        Path java = Files.writeString(root.resolve("java-fixture"), "#!/bin/sh\nexit 0\n");
        assertTrue(java.toFile().setExecutable(true));
        Path jar = Files.writeString(root.resolve("engine.jar"), "fixture");
        ReflectionTestUtils.setField(service, "benchmark", new ProcessBenchmark(tool.toString()));
        ReflectionTestUtils.setField(service, "javaCommand", java.toString());
        ReflectionTestUtils.setField(service, "jarPath", jar.toString());
        ReflectionTestUtils.setField(service, "mainClass", "edu.sysu.pmglab.sdfa.command.SDFAProgram");
        ReflectionTestUtils.setField(service, "timeoutSeconds", 5L);
        Path output = Files.createDirectory(root.resolve("output"));

        SdfaException failure = assertThrows(SdfaException.class, () ->
                service.annotateEcc(root.resolve("input.vcf").toString(), output, new String[]{"gnomad_sv"}, Map.of()));
        assertTrue(failure.getMessage().contains("did not generate a result file"));
        try (var files = Files.list(output)) {
            assertEquals(List.of("sdfa.log"), files.map(path -> path.getFileName().toString()).toList());
        }
    }
}
