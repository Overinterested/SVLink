package com.fudan.sdfa.util;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.slf4j.LoggerFactory;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;

class ProcessBenchmarkTest {
    @TempDir Path root;

    private ProcessBenchmark benchmark() throws Exception {
        Path executable = Files.writeString(root.resolve("GNU time fixture"), """
                #!/bin/sh
                [ "$1" = -f ] && [ "$3" = -o ] && [ "$5" = -- ] || exit 91
                report=$4
                shift 5
                "$@"
                status=$?
                if [ "$1" != /usr/bin/true ] && [ "$1" != /bin/sh ]; then
                    printf '%s\n' "$report" > report-path
                fi
                if [ "$BENCHMARK_FIXTURE_EMPTY" != 1 ]; then
                    if [ "$status" -ne 0 ]; then
                        printf 'Command exited with non-zero status %s\n' "$status" > "$report"
                    fi
                    printf 'svlink_metrics 0.12 4321\n' >> "$report"
                fi
                exit "$status"
                """);
        assertTrue(executable.toFile().setExecutable(true));
        return new ProcessBenchmark(executable.toString());
    }

    @Test void capturesMeasurementsWithDistinctReportsAndPreservesExitAndArguments() throws Exception {
        ProcessBenchmark benchmark = benchmark();
        Path command = Files.writeString(root.resolve("command fixture"), """
                #!/bin/sh
                printf '%s\n' "$1" "$TEST_ENV" > observed
                exit "$2"
                """);
        assertTrue(command.toFile().setExecutable(true));
        Path one = Files.createDirectory(root.resolve("one"));
        Path two = Files.createDirectory(root.resolve("two"));
        String literal = "with spaces; \"quoted\"";
        ProcessBuilder first = new ProcessBuilder(command.toString(), literal, "0")
                .directory(one.toFile());
        first.environment().put("TEST_ENV", "preserved");
        ProcessBuilder second = new ProcessBuilder(command.toString(), "second", "37").directory(two.toFile());

        Logger logger = (Logger) LoggerFactory.getLogger(ProcessBenchmark.class);
        ListAppender<ILoggingEvent> logs = new ListAppender<>();
        logs.start();
        logger.addAppender(logs);
        try (var a = benchmark.start(first, "annotation_ecc");
             var b = benchmark.start(second, "report_build")) {
            assertTrue(a.process().waitFor(5, TimeUnit.SECONDS));
            assertTrue(b.process().waitFor(5, TimeUnit.SECONDS));
            assertEquals(0, a.process().exitValue());
            assertEquals(37, b.process().exitValue());
            a.finished();
            b.finished();
        } finally {
            logger.detachAppender(logs);
        }
        assertEquals(List.of(literal, "preserved"), Files.readAllLines(one.resolve("observed")));
        Path reportOne = Path.of(Files.readString(one.resolve("report-path")).strip());
        Path reportTwo = Path.of(Files.readString(two.resolve("report-path")).strip());
        assertNotEquals(reportOne, reportTwo);
        assertFalse(Files.exists(reportOne));
        assertFalse(Files.exists(reportTwo));
        assertEquals(2, logs.list.size());
        assertTrue(logs.list.get(0).getFormattedMessage().contains("phase=annotation_ecc exitCode=0 wallSeconds=0.12 peakRssKiB=4321"));
        assertTrue(logs.list.get(1).getFormattedMessage().contains("phase=report_build exitCode=37 wallSeconds=0.12 peakRssKiB=4321"));
    }

    @Test void missingReportAndInvalidToolNeverInventAnRssValue() throws Exception {
        ProcessBenchmark benchmark = benchmark();
        ProcessBuilder command = new ProcessBuilder("/usr/bin/true");
        command.environment().put("BENCHMARK_FIXTURE_EMPTY", "1");
        Logger logger = (Logger) LoggerFactory.getLogger(ProcessBenchmark.class);
        ListAppender<ILoggingEvent> logs = new ListAppender<>();
        logs.start();
        logger.addAppender(logs);
        try (var timed = benchmark.start(command, "annotation_ecc")) {
            assertTrue(timed.process().waitFor(5, TimeUnit.SECONDS));
            timed.finished();
            assertEquals(0, timed.process().exitValue());
        } finally {
            logger.detachAppender(logs);
        }
        assertEquals(1, logs.list.size());
        assertTrue(logs.list.get(0).getFormattedMessage().contains("reason=invalid_report"));
        assertFalse(logs.list.get(0).getFormattedMessage().contains("peakRssKiB="));

        ProcessBuilder original = new ProcessBuilder("/usr/bin/true");
        try (var untimed = new ProcessBenchmark(root.resolve("missing").toString()).start(original, "annotation_ecc")) {
            assertTrue(untimed.process().waitFor(5, TimeUnit.SECONDS));
            assertEquals(0, untimed.process().exitValue());
            assertEquals(List.of("/usr/bin/true"), original.command());
        }
    }

    @Test void earlyCloseTerminatesTimedCommandAndKeepsInterruptStatus() throws Exception {
        Path child = root.resolve("child");
        try (var running = benchmark().start(new ProcessBuilder("/bin/sh", "-c",
                "printf '%s\\n' \"$$\" > \"$1\"; exec sleep 300", "sh", child.toString()), "annotation_ecc")) {
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            while ((!Files.isRegularFile(child) || Files.size(child) == 0) && System.nanoTime() < until)
                Thread.sleep(10);
            ProcessHandle timedCommand = ProcessHandle.of(Long.parseLong(Files.readString(child).strip())).orElseThrow();
            try {
                Thread.currentThread().interrupt();
                running.close();
                assertTrue(Thread.currentThread().isInterrupted());
            } finally {
                Thread.interrupted();
            }
            assertFalse(timedCommand.isAlive());
            assertFalse(running.process().isAlive());
        }
    }
}
