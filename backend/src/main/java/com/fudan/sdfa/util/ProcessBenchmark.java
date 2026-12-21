package com.fudan.sdfa.util;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

@Component
public final class ProcessBenchmark {
    public static final ProcessBenchmark DISABLED = new ProcessBenchmark("");
    private static final Logger log = LoggerFactory.getLogger(ProcessBenchmark.class);
    private static final String FORMAT = "svlink_metrics %e %M";
    private static final Pattern MEASUREMENT = Pattern.compile("svlink_metrics (\\d+(?:[.,]\\d+)?) (\\d+)");
    private final String executable;

    public ProcessBenchmark(@Value("${svlink.benchmark.gnu-time-path:}") String executable) {
        this.executable = available(executable) ? executable : "";
    }

    public Running start(ProcessBuilder builder, String phase) throws IOException {
        if (executable.isBlank() || phase == null) return new Running(builder.start(), phase, null);
        List<String> command = List.copyOf(builder.command());
        Path report = null;
        try {
            report = Files.createTempFile("svlink-process-", ".time");
            builder.command(timedCommand(executable, report, command));
            return new Running(builder.start(), phase, report);
        } catch (IOException e) {
            deleteReport(report);
            log.warn("event=task_process_metrics_unavailable phase={} reason=wrapper_start_failed errorType={}",
                    phase, e.getClass().getSimpleName());
        } finally {
            builder.command(command);
        }
        return new Running(builder.start(), phase, null);
    }

    private static boolean available(String executable) {
        if (executable.isBlank()) return false;
        Path report = null;
        Process probe = null;
        try {
            Path path = Path.of(executable);
            if (!path.isAbsolute() || !Files.isRegularFile(path) || !Files.isExecutable(path))
                throw new IOException("Executable must be an absolute path to GNU time");
            report = Files.createTempFile("svlink-process-probe-", ".time");
            probe = startProbe(executable, report, "exit 37");
            if (!probe.waitFor(5, TimeUnit.SECONDS) || probe.exitValue() != 37 || measurement(report) == null)
                throw new IOException("GNU time probe did not preserve exit code and measurement");
            probe = startProbe(executable, report, "kill -TERM $$");
            if (!probe.waitFor(5, TimeUnit.SECONDS) || probe.exitValue() == 0)
                throw new IOException("GNU time probe masked a signal failure");
            log.info("event=task_process_metrics_configuration status=ENABLED");
            return true;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            log.warn("event=task_process_metrics_configuration status=DISABLED reason=probe_interrupted");
        } catch (IOException | IllegalArgumentException e) {
            log.warn("event=task_process_metrics_configuration status=DISABLED reason=gnu_time_probe_failed");
        } finally {
            terminate(probe);
            deleteReport(report);
        }
        return false;
    }

    private static List<String> timedCommand(String executable, Path report, List<String> command) {
        List<String> timed = new ArrayList<>(List.of(executable, "-f", FORMAT, "-o", report.toString(), "--"));
        timed.addAll(command);
        return timed;
    }

    private static Process startProbe(String executable, Path report, String script) throws IOException {
        return new ProcessBuilder(timedCommand(executable, report, List.of("/bin/sh", "-c", script)))
                .redirectOutput(ProcessBuilder.Redirect.DISCARD)
                .redirectError(ProcessBuilder.Redirect.DISCARD).start();
    }

    private static String[] measurement(Path report) throws IOException {
        for (String line : Files.readAllLines(report)) {
            var match = MEASUREMENT.matcher(line.strip());
            if (match.matches()) return new String[]{match.group(1).replace(',', '.'), match.group(2)};
        }
        return null;
    }

    private static void deleteReport(Path report) {
        if (report == null) return;
        try {
            Files.deleteIfExists(report);
        } catch (IOException e) {
            log.warn("event=task_process_metrics_cleanup_failed errorType={}", e.getClass().getSimpleName());
        }
    }

    private static void terminate(Process process) {
        if (process == null || !process.isAlive()) return;
        boolean interrupted = Thread.interrupted();
        try {
            List<ProcessHandle> children = process.descendants().toList();
            children.forEach(ProcessHandle::destroyForcibly);
            // Let GNU time reap the killed command before stopping the wrapper itself.
            if (children.isEmpty() || !process.waitFor(500, TimeUnit.MILLISECONDS))
                process.destroyForcibly();
            if (!process.waitFor(5, TimeUnit.SECONDS))
                log.warn("event=task_process_termination_incomplete pid={}", process.pid());
        } catch (InterruptedException e) {
            process.destroyForcibly();
            interrupted = true;
        } finally {
            if (interrupted) Thread.currentThread().interrupt();
        }
    }

    public static final class Running implements AutoCloseable {
        private final Process process;
        private final String phase;
        private Path report;
        private boolean finished;

        private Running(Process process, String phase, Path report) {
            this.process = process;
            this.phase = phase;
            this.report = report;
        }

        public Process process() { return process; }

        public void finished() {
            if (report == null || finished) return;
            finished = true;
            try {
                String[] values = measurement(report);
                if (values != null) {
                    log.info("event=task_process_metrics taskId={} phase={} exitCode={} wallSeconds={} peakRssKiB={}",
                            taskId(), phase, process.exitValue(), values[0], values[1]);
                    return;
                }
            } catch (IOException e) {
                log.warn("event=task_process_metrics_unavailable phase={} reason=report_read_failed errorType={}",
                        phase, e.getClass().getSimpleName());
                return;
            }
            log.warn("event=task_process_metrics_unavailable taskId={} phase={} reason=invalid_report", taskId(), phase);
        }

        private String taskId() {
            String value = MDC.get("taskId");
            return value == null || value.isBlank() ? "none" : value;
        }

        @Override public void close() {
            try {
                terminate(process);
            } finally {
                if (report != null && !finished)
                    log.warn("event=task_process_metrics_unavailable phase={} reason=command_not_completed", phase);
                deleteReport(report);
                report = null;
            }
        }
    }
}
