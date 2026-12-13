package com.fudan.sdfa.config;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.concurrent.TimeUnit;
import java.util.zip.GZIPInputStream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.WebApplicationType;
import org.springframework.context.annotation.Configuration;
import static org.junit.jupiter.api.Assertions.*;

class LoggingRotationTest {
    @TempDir Path directory;

    @Test void applicationYamlRotatesCompressesAndRemovesOldHistory() throws Exception {
        Path logFile=directory.resolve("service.log");
        Path old=directory.resolve("service.log."+LocalDate.now().minusDays(10)+".0.gz");
        Files.writeString(old,"expired archive");
        byte[] fixture=new byte[700000];new java.util.Random(42).nextBytes(fixture);
        for(int i=0;i<2;i++)try(var gzip=new java.util.zip.GZIPOutputStream(Files.newOutputStream(
                directory.resolve("service.log."+LocalDate.now().minusDays(1)+"."+i+".gz")))){
            gzip.write(fixture);
        }
        var process=new ProcessBuilder(Path.of(System.getProperty("java.home"),"bin","java").toString(),
                "-cp",System.getProperty("surefire.test.class.path",System.getProperty("java.class.path")),
                Probe.class.getName(),logFile.toString())
                .redirectErrorStream(true).redirectOutput(directory.resolve("probe.log").toFile()).start();
        try {
            assertTrue(process.waitFor(30,TimeUnit.SECONDS),"logging probe timed out");
            assertEquals(0,process.exitValue(),Files.readString(directory.resolve("probe.log")));
            assertFalse(Files.exists(old),"startup history cleanup did not remove stale archive");
            assertTrue(Files.size(logFile)>0);
            try(var paths=Files.list(directory)){
                var archives=paths.filter(p->p.getFileName().toString().endsWith(".gz")).toList();
                long bytes=0;boolean probeFound=false;
                for(Path archive:archives){
                    bytes+=Files.size(archive);
                    try(var gzip=new GZIPInputStream(Files.newInputStream(archive))){
                        probeFound|=new String(gzip.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8).contains("event=rotation_probe");
                    }
                }
                assertTrue(probeFound,"no compressed probe archive produced");
                assertTrue(bytes<=1024*1024,"archive cap cleanup did not run");
            }
        } finally { if(process.isAlive())process.destroyForcibly(); }
    }

    @Configuration(proxyBeanMethods=false)
    public static class Probe {
        public static void main(String[] args) throws Exception {
            var application=new SpringApplication(Probe.class);
            application.setWebApplicationType(WebApplicationType.NONE);
            try(var context=application.run("--spring.config.location=file:src/main/resources/application.yml",
                    "--logging.file.name="+args[0],"--logging.logback.rollingpolicy.max-file-size=2KB",
                    "--logging.logback.rollingpolicy.max-history=2",
                    "--logging.logback.rollingpolicy.total-size-cap=1MB")){
                var logger=org.slf4j.LoggerFactory.getLogger("com.fudan.sdfa.rotation");
                for(int i=0;i<200;i++)logger.info("event=rotation_probe sequence={} padding={}",i,"a".repeat(128));
                // Logback 1.4 checks file size at ten-second intervals.
                Thread.sleep(10500);
                logger.info("event=rotation_probe completed=true");
                Thread.sleep(1000);
            }
        }
    }
}
