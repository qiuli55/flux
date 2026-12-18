package top.qiuli55.flux.mobile;

import java.io.File;
import java.nio.file.Files;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.Test;
import static org.junit.Assert.*;

public class LocalCrashTest {
    @Test public void resumeCrash() throws Exception {
        File dir = Files.createTempDirectory("flux-test").toFile();
        File report = new File(dir, "crash");
        AtomicInteger calls = new AtomicInteger();
        Throwable failure = new IllegalStateException("PRIVATE_MESSAGE");
        failure.setStackTrace(new StackTraceElement[]{
            new StackTraceElement("top.qiuli55.flux.mobile.MainActivity", "onResume", "/PRIVATE_PATH", 42),
            new StackTraceElement("PRIVATE_CLASS", "PRIVATE_METHOD", null, 1)
        });
        Thread.UncaughtExceptionHandler system = (thread, error) -> {
            assertSame(failure, error);
            calls.incrementAndGet();
        };
        LocalCrash recorder = new LocalCrash(report, system, 1047, 34);
        recorder.phase = LocalCrash.Phase.RESUMING;
        recorder.uncaughtException(Thread.currentThread(), failure);
        String body = new String(Files.readAllBytes(report.toPath()), "UTF-8");
        assertTrue(body.contains("RESUMING"));
        assertTrue(body.contains("MainActivity.onResume:42"));
        assertFalse(body.contains("PRIVATE"));
        new LocalCrash(new File(report, "invalid"), system, 1047, 34)
            .uncaughtException(Thread.currentThread(), failure);
        assertEquals(2, calls.get());
        Files.delete(report.toPath());
        Files.delete(dir.toPath());
    }
}
