package com.fudan.sdfa.util;

import com.fudan.sdfa.exception.SdfaException;
import com.fudan.sdfa.service.AnnotationResourceService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

@Component
public class SdfaJarInvoker {

    private static final Logger log = LoggerFactory.getLogger(SdfaJarInvoker.class);
    private final AnnotationResourceService annotationResources;
    @Autowired private ProcessBenchmark benchmark = ProcessBenchmark.DISABLED;
    @Value("${sdfa.local-repository:}") private String localRepository;
    @Value("${sdfa.local-cli:../tools/local/svlink_local/cli.py}") private String localCli;
    @Value("${sdfa.report-python:python3}") private String localPython;

    public SdfaJarInvoker(AnnotationResourceService annotationResources) {
        this.annotationResources = annotationResources;
    }

    @Value("${sdfa.jar-path:}")
    private String jarPath;

    @Value("${sdfa.annotate-ecc-jar-path:}")
    private String annotateEccJarPath;

    @Value("${sdfa.annotation-config:}")
    private String annotationConfig;

    @Value("${sdfa.annotation-resource-root:}")
    private String annotationResourceRoot;

    @Value("${sdfa.java-command:java}")
    private String javaCommand;

    @Value("${sdfa.main-class:edu.sysu.pmglab.sdfa.command.SDFAProgram}")
    private String mainClass;

    @Value("${sdfa.task-timeout-sec:3600}")
    private long timeoutSeconds;
    @Value("${sdfa.java-max-heap:20g}") private String javaMaxHeap="20g";
    @Value("${sdfa.max-resource-threads:4}") private int maxResourceThreads=4;
    @Value("${sdfa.java-active-processor-count:4}") private int javaActiveProcessorCount=4;

    @jakarta.annotation.PostConstruct
    public void validateRuntimeLimits() {
        if(javaMaxHeap==null||!javaMaxHeap.matches("[1-9][0-9]*[kKmMgG]"))
            throw new IllegalArgumentException("svlink.limits.java-max-heap must be a positive JVM heap size, for example 20g");
        if(maxResourceThreads<1||maxResourceThreads>64||javaActiveProcessorCount<1||javaActiveProcessorCount>64)
            throw new IllegalArgumentException("Resource threads and Java active processor count must be in [1,64]");
    }

    private int resourceThreads(Object value) {
        if(value==null)return maxResourceThreads;
        int requested;
        try {
            if(value instanceof Number number){
                requested=number.intValue();
                if(number.doubleValue()!=requested)throw new IllegalArgumentException("Resource threads must be an integer");
            }else requested=Integer.parseInt(String.valueOf(value));
        }catch(NumberFormatException error){throw new IllegalArgumentException("Resource threads must be an integer",error);}
        if(requested<1)throw new IllegalArgumentException("Resource threads must be positive");
        return Math.min(maxResourceThreads,requested);
    }

    public boolean convertToSDF(String inputFile, String outputFile, Map<String, Object> params) {
        Path outputDirectory = outputDirectory(outputFile);
        List<String> command = baseCommand("vcf2sdf");
        command.add("-i");
        command.add(inputFile);
        command.add("-o");
        command.add(Paths.get(outputFile).toAbsolutePath().normalize().toString());
        command.add("--no-header");
        appendParameters(command, params, "calling_parser", "no_info", "no_gt_metrics");
        run(command, outputDirectory);
        return true;
    }

    public boolean mergeSDF(String[] inputFiles, String outputFile, Map<String, Object> params) {
        if (inputFiles == null || inputFiles.length == 0) {
            throw new SdfaException("A merge task requires at least one input file");
        }
        Path outputDirectory = outputDirectory(outputFile);
        Path inputDirectory = outputDirectory.resolve("inputs");
        try {
            Files.createDirectories(inputDirectory);
            for (int i = 0; i < inputFiles.length; i++) {
                Path source = Paths.get(inputFiles[i]).toAbsolutePath().normalize();
                if (!Files.isRegularFile(source)) {
                    throw new SdfaException("Input file does not exist: " + source.getFileName());
                }
                String name = source.getFileName().toString();
                Path target = inputDirectory.resolve(i + "_" + name);
                Files.createSymbolicLink(target, source);
            }
        } catch (IOException e) {
                    throw new SdfaException("Unable to prepare merge input files", e);
        }
        List<String> command = baseCommand("merge");
        command.add("-dir");
        command.add(inputDirectory.toString());
        command.add("-o");
        command.add(outputDirectory.toString());
        appendParameters(command, params, "threads", "vcf");
        run(command, outputDirectory);
        return true;
    }

    public boolean annotate(String inputFile, String outputFile, String[] annotationResources) {
        Path outputDirectory = outputDirectory(outputFile);
        Path selectedConfig = resolveAnnotationConfig(annotationResources, outputDirectory);
        Path stagedInput = outputDirectory.resolve("input");
        try {
            Files.createDirectories(stagedInput);
            Path source = Paths.get(inputFile).toAbsolutePath().normalize();
            if (!Files.isRegularFile(source)) throw new SdfaException("Annotation input file does not exist");
            Files.createSymbolicLink(stagedInput.resolve(source.getFileName()), source);
        } catch (IOException e) {
            throw new SdfaException("Unable to prepare annotation input file", e);
        }
        List<String> command = baseCommand("annotate");
        command.add("--config");
        command.add(selectedConfig.toString());
        command.add("-dir");
        command.add(stagedInput.toString());
        command.add("-o");
        command.add(outputDirectory.toString());
        run(command, outputDirectory, "annotation_legacy");
        return true;
    }

    public void annotateEcc(String inputFile, Path outputDirectory, String[] resources,
                            Map<String, Object> parameters) {
        if (resources == null || resources.length == 0)
            throw new SdfaException("Select at least one annotation resource");
        if(localRepository!=null&&!localRepository.isBlank()) {
            // Local package queries are executed by LocalAnnotationService in the task worker.
            throw new SdfaException("Local repository annotation must use the Java local engine");
        }
        List<String> command = baseCommand("annotate-ecc");
        command.addAll(List.of("--input", Paths.get(inputFile).toAbsolutePath().normalize().toString(),
                "--output", outputDirectory.toAbsolutePath().normalize().toString(),
                "--catalog", annotationResources.catalogPath().toString(),
                "--resource-root", annotationResources.resourceRoot().toString(),
                "--resources", String.join(",", resources), "--assembly",
                String.valueOf(parameters.getOrDefault("assembly", "GRCh38"))));
        Object filters = parameters.get("known_sv_filters");
        Map<?, ?> settings = filters instanceof Map<?, ?> ? (Map<?, ?>) filters : parameters;
        for (String key : List.of("min_overlap_bp", "min_input_fraction", "min_reference_fraction", "min_reciprocal_overlap")) {
            Object value = settings.get(key);
            if (value != null) command.addAll(List.of("--" + key.replace('_', '-'), String.valueOf(value)));
        }
        for(String key:List.of("gene_upstream_bp","gene_downstream_bp")){
            Object value=parameters.get(key);
            if(value!=null)command.addAll(List.of("--"+key.replace('_','-'),value instanceof Number number?Long.toString(number.longValue()):String.valueOf(value)));
        }
        if (Boolean.TRUE.equals(settings.get("require_type_match"))) command.add("--require-type-match");
        command.addAll(List.of("--threads",String.valueOf(resourceThreads(parameters.get("threads")))));
        run(command, outputDirectory, "annotation_ecc");
    }

    private Path resolveAnnotationConfig(String[] requestedResources, Path outputDirectory) {
        boolean hasSelection = requestedResources != null && requestedResources.length > 0;
        if (!hasSelection) {
            if (annotationConfig == null || annotationConfig.isBlank()) {
                throw new SdfaException("No annotation resources selected and sdfa.annotation-config is empty");
            }
            Path configured = Paths.get(annotationConfig).toAbsolutePath().normalize();
            if (!Files.isRegularFile(configured)) throw new SdfaException("Annotation config does not exist: " + configured);
            return configured;
        }
        Path eccRoot;
        try {
            eccRoot = annotationResources.resourceRoot();
        } catch (RuntimeException e) {
            throw new SdfaException("sdfa.annotation-resource-root is not configured", e);
        }
        Map<String, String> paths = new java.util.LinkedHashMap<>();
        try {
            for (var entry : annotationResources.catalog()) {
                if (entry.path("available").asBoolean(false)) {
                    paths.put(entry.path("id").asText(), entry.path("path").asText());
                }
            }
        } catch (IOException e) {
            throw new SdfaException("Unable to read annotation resource catalogue", e);
        }
        StringBuilder config = new StringBuilder();
        int count = 0;
        for (String resource : requestedResources) {
            String relative = paths.get(resource);
            if (relative == null) throw new SdfaException("Unknown or unavailable annotation resource: " + resource);
            Path file = eccRoot.resolve(relative).normalize();
            if (!file.startsWith(eccRoot) || !Files.isRegularFile(file)) {
                throw new SdfaException("Selected annotation ECC does not exist: " + file);
            }
            config.append("[[annotation]]\nfile=").append(file).append("\ntype=interval\n\n");
            count++;
        }
        if (count == 0) throw new SdfaException("No valid annotation resources selected");
        Path generated = outputDirectory.resolve("annotation.selected.config");
        try { Files.writeString(generated, config.toString(), java.nio.charset.StandardCharsets.UTF_8); }
        catch (IOException e) { throw new SdfaException("Unable to write selected annotation config", e); }
        return generated;
    }

    public String getJarLibPath() {
        return jarPath;
    }

    private List<String> baseCommand(String operation) {
        String configuredJar = "annotate-ecc".equals(operation) && annotateEccJarPath != null && !annotateEccJarPath.isBlank()
                ? annotateEccJarPath : jarPath;
        if (configuredJar == null || configuredJar.isBlank()) {
            throw new SdfaException("SDFA jar is not configured (sdfa.jar-path)");
        }
        Path jar = Paths.get(configuredJar).toAbsolutePath().normalize();
        if (!Files.isRegularFile(jar)) {
            throw new SdfaException("SDFA jar does not exist: " + jar);
        }
        List<String> command = new ArrayList<>(5);
        command.add(javaCommand);
        command.add("-Xmx"+javaMaxHeap);
        command.add("-XX:ActiveProcessorCount="+javaActiveProcessorCount);
        command.add("-cp");
        command.add(jar.toString() + java.io.File.pathSeparator + jar.getParent().resolve("*").toString());
        command.add(mainClass);
        command.add(operation);
        return command;
    }

    private Path outputDirectory(String outputPath) {
        Path path = Paths.get(outputPath).toAbsolutePath().normalize();
        Path directory = path.getParent();
        if (directory == null) {
            throw new SdfaException("Invalid result output path");
        }
        try {
            Files.createDirectories(directory);
        } catch (IOException e) {
            throw new SdfaException("Unable to create task result directory", e);
        }
        return directory;
    }

    private void appendParameters(List<String> command, Map<String, Object> params, String... supported) {
        if (params == null) return;
        for (Map.Entry<String, Object> entry : params.entrySet()) {
            String key = entry.getKey();
            Object value = entry.getValue();
            if (key == null || value == null || !isSupported(key, supported)) continue;
            String option = "--" + key.replace('_', '-');
            command.add(option);
            if (value instanceof Boolean) {
                if (!((Boolean) value)) command.remove(command.size() - 1);
            } else {
                if(key.equals("threads")) {
                    command.add(String.valueOf(resourceThreads(value)));
                }else command.add(String.valueOf(value));
            }
        }
    }

    private boolean isSupported(String key, String[] supported) {
        for (int i = 0; i < supported.length; i++) {
            if (supported[i].equals(key)) return true;
        }
        return false;
    }

    private void run(List<String> command, Path workingDirectory) {
        run(command, workingDirectory, null);
    }

    private void run(List<String> command, Path workingDirectory, String phase) {
        Process process = null;
        long started = System.nanoTime();
        String outcome = "FAILED";
        ProcessBuilder builder = new ProcessBuilder(command);
        builder.directory(workingDirectory.toFile());
        builder.redirectErrorStream(true);
        builder.redirectOutput(ProcessBuilder.Redirect.appendTo(workingDirectory.resolve("sdfa.log").toFile()));
        try (var running = benchmark.start(builder, phase)) {
            process = running.process();
            log.info("event=annotation_process_started pid={} logFile={}", process.pid(), workingDirectory.resolve("sdfa.log"));
            if (!process.waitFor(timeoutSeconds, TimeUnit.SECONDS)) {
                outcome = "TIMEOUT";
                throw new SdfaException("SDFA task exceeded the timeout (" + timeoutSeconds + " seconds)");
            }
            running.finished();
            int exitCode = process.exitValue();
            if (exitCode != 0) {
                throw new SdfaException("SDFA execution failed (exit code " + exitCode + "); see sdfa.log in the task result directory");
            }
            if (!hasOutputFiles(workingDirectory)) {
                throw new SdfaException("SDFA did not generate a result file; see sdfa.log in the task result directory");
            }
            outcome = "SUCCEEDED";
        } catch (InterruptedException e) {
            outcome = "INTERRUPTED";
            Thread.currentThread().interrupt();
            throw new SdfaException("SDFA task was interrupted", e);
        } catch (IOException e) {
            throw new SdfaException("Unable to start the SDFA process", e);
        } finally {
            log.info("event=annotation_process_finished outcome={} pid={} exitCode={} elapsedMs={} logFile={}",
                    outcome, process == null ? -1 : process.pid(), process == null || process.isAlive() ? "unknown" : process.exitValue(),
                    LogContext.elapsedMs(started), workingDirectory.resolve("sdfa.log"));
        }
    }

    private boolean hasOutputFiles(Path directory) throws IOException {
        try (java.nio.file.DirectoryStream<Path> children = Files.newDirectoryStream(directory)) {
            for (Path child : children) {
                String name = child.getFileName().toString();
                if (Files.isRegularFile(child) && !"sdfa.log".equals(name) && !"summary.ecc".equals(name)) return true;
                if (Files.isDirectory(child) && !"input".equals(name) && !"inputs".equals(name)
                        && hasOutputFiles(child)) return true;
            }
        }
        return false;
    }
}
