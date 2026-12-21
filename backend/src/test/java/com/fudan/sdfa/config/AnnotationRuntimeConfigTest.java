package com.fudan.sdfa.config;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.env.SystemEnvironmentPropertySource;
import java.nio.file.*;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;

class AnnotationRuntimeConfigTest {
    @TempDir Path root;
    @Test void serverProfilePreservesTheSingleConfigurationSource() {
        for(boolean override:new boolean[]{false,true}){
            var runner=new ApplicationContextRunner().withInitializer(new ConfigDataApplicationContextInitializer())
                    .withPropertyValues("spring.profiles.active=server");
            if(override)runner=runner.withPropertyValues("svlink.limits.max-resource-threads=2","svlink.limits.java-max-heap=6g","svlink.limits.java-active-processor-count=3");
            final boolean custom=override;
            runner.run(context->{
                assertNull(context.getStartupFailure());
                var env=context.getEnvironment();
                assertEquals(custom?"2":"4",env.getProperty("sdfa.max-resource-threads"));
                assertEquals(custom?"6g":"20g",env.getProperty("sdfa.java-max-heap"));
                assertEquals(custom?"3":"4",env.getProperty("sdfa.java-active-processor-count"));
            });
        }
    }

    @Test void externalYamlOverridesWorkerHeapAndProcessorDefaults() throws Exception {
        Path config=Files.writeString(root.resolve("svlink-server.yml"),"svlink:\n  limits:\n    max-resource-threads: 2\n    java-max-heap: 6g\n    java-active-processor-count: 3\n");
        new ApplicationContextRunner().withInitializer(new ConfigDataApplicationContextInitializer())
                .withPropertyValues("spring.profiles.active=server","spring.config.additional-location="+config.toUri())
                .run(context->{
                    assertNull(context.getStartupFailure());var env=context.getEnvironment();
                    assertEquals("2",env.getProperty("sdfa.max-resource-threads"));
                    assertEquals("6g",env.getProperty("sdfa.java-max-heap"));
                    assertEquals("3",env.getProperty("sdfa.java-active-processor-count"));
                });
    }

    @Test void svlinkEnvironmentVariablesReachTheServerProfile() {
        new ApplicationContextRunner().withInitializer(context->context.getEnvironment().getPropertySources().addFirst(
                new SystemEnvironmentPropertySource("runtime-test-env",Map.of("SVLINK_MAX_RESOURCE_THREADS","3","SVLINK_JAVA_MAX_HEAP","7g","SVLINK_JAVA_ACTIVE_PROCESSOR_COUNT","5"))))
                .withInitializer(new ConfigDataApplicationContextInitializer()).withPropertyValues("spring.profiles.active=server")
                .run(context->{
                    assertNull(context.getStartupFailure());var env=context.getEnvironment();
                    assertEquals("3",env.getProperty("sdfa.max-resource-threads"));assertEquals("7g",env.getProperty("sdfa.java-max-heap"));
                    assertEquals("5",env.getProperty("sdfa.java-active-processor-count"));
                });
    }

    @Test void serverProfileUsesLocalLimitsForUploadsQueuesStorageAndExports() throws Exception {
        Map<String,String> values=Map.ofEntries(
                Map.entry("max-active-jobs","2"),Map.entry("max-parallel-slots","3"),
                Map.entry("max-input-records","111"),Map.entry("max-page-size","25"),
                Map.entry("max-concurrent-result-reads","3"),Map.entry("result-read-wait-ms","300"),
                Map.entry("sqlite-query-timeout-sec","9"),Map.entry("sqlite-cache-kib","2048"),
                Map.entry("retention-days","2"),Map.entry("max-keep-days","4"),
                Map.entry("task-disk-quota-bytes","1000000"),
                Map.entry("disk-high-watermark","0.95"),Map.entry("disk-critical-watermark","0.98"),
                Map.entry("stream-export-concurrency","1"),Map.entry("stream-export-max-rows","123"),
                Map.entry("stream-export-max-uncompressed-bytes","123456"),Map.entry("stream-export-timeout-sec","60"));
        StringBuilder yaml=new StringBuilder("svlink:\n  limits:\n    max-upload-bytes: 1234567\n");
        values.forEach((key,value)->yaml.append("    ").append(key).append(": ").append(value).append('\n'));
        Path config=Files.writeString(root.resolve("local-limits.yml"),yaml);
        new ApplicationContextRunner().withInitializer(new ConfigDataApplicationContextInitializer())
                .withPropertyValues("spring.profiles.active=server","spring.config.additional-location="+config.toUri())
                .run(context->{
                    assertNull(context.getStartupFailure());var env=context.getEnvironment();
                    values.forEach((key,value)->assertEquals(value,env.getProperty("sdfa."+key),key));
                    assertEquals("1234567B",env.getProperty("spring.servlet.multipart.max-file-size"));
                    assertEquals("1234567B",env.getProperty("spring.servlet.multipart.max-request-size"));
                    var bound=org.springframework.boot.context.properties.bind.Binder.get(env)
                            .bind("svlink.limits",SvlinkLimitsProperties.class).get();
                    assertEquals(0.98,bound.getDiskCriticalWatermark());
                    assertEquals(0.95,bound.getDiskHighWatermark());
                });
    }
}
