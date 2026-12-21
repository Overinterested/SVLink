package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.SdfaWebApplication;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.Map;

/** Isolated real HTTP benchmark server over an existing immutable task result. */
public final class ResultHttpBenchmarkServer {
    public static void main(String[] args) throws Exception {
        if(args.length<2||args.length>3)throw new IllegalArgumentException("Usage: ResultHttpBenchmarkServer ANNOTATION_DIRECTORY NEW_BENCHMARK_DIRECTORY");
        Path source=Path.of(args[0]).toRealPath(),output=Path.of(args[1]).toAbsolutePath();
        if(!Files.isRegularFile(source.resolve("results.sqlite")))throw new IllegalArgumentException("Complete task SQLite is required");
        if(Files.exists(output))throw new IllegalArgumentException("Use a new isolated benchmark directory");
        Files.createDirectories(output.resolve("results"));
        var context=(ServletWebServerApplicationContext)SpringApplication.run(SdfaWebApplication.class,
            "--server.address=127.0.0.1","--server.port=0",
            "--spring.datasource.url=jdbc:h2:mem:svlink-http-benchmark;DB_CLOSE_DELAY=-1",
            "--spring.jpa.hibernate.ddl-auto=create-drop","--logging.file.name="+output.resolve("server.log"),
            "--sdfa.result-dir="+output.resolve("results"),"--sdfa.upload-dir="+output.resolve("uploads"),
            "--sdfa.queue-poll-interval-ms=3600000","--sdfa.cleanup-interval-ms=3600000");
        if(args.length==3)context.getBean(LocalResourceRepository.class).configure(Path.of(args[2]),java.util.List.of());
        var repository=context.getBean(TaskRepository.class);
        Task task=Task.builder().taskType(Task.TaskType.ANNOTATE).status(Task.TaskStatus.COMPLETED)
            .createdAt(LocalDateTime.now()).completedAt(LocalDateTime.now()).expiresAt(LocalDateTime.now().plusDays(1)).build();
        String token="";task=repository.saveAndFlush(task);
        Files.createSymbolicLink(output.resolve("results").resolve(task.getId()),source);
        Map<String,Object> info=Map.of("baseUrl","http://127.0.0.1:"+context.getWebServer().getPort()+"/svlink/api/v1/tasks/"+task.getId(),
            "taskId",task.getId(),"token",token,"processId",ProcessHandle.current().pid(),"source",source.toString(),"javaMaxHeapBytes",Runtime.getRuntime().maxMemory(),
            "scope","real Spring HTTP read routes; isolated H2 task identity; existing read-only SQLite; no annotation execution");
        new ObjectMapper().writerWithDefaultPrettyPrinter().writeValue(output.resolve("benchmark-server.json").toFile(),info);
        System.out.println("[BENCHMARK_HTTP_READY] "+output.resolve("benchmark-server.json"));
    }
}
