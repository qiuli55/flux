package top.qiuli55.flux.mobile;

import java.io.File;
import java.io.FileOutputStream;
import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.concurrent.atomic.AtomicBoolean;

/** Last local crash only. Never serialize messages, file names, thread names or intents. */
final class LocalCrash implements Thread.UncaughtExceptionHandler {
    enum Phase { STARTING, CREATING, RESTORING, RESUMING, ACTIVE, PAUSED, BACKGROUND }
    volatile Phase phase = Phase.STARTING;
    private final File report;
    private final Thread.UncaughtExceptionHandler system;
    private final int version, sdk;
    private final AtomicBoolean writing = new AtomicBoolean();

    LocalCrash(File report, Thread.UncaughtExceptionHandler system, int version, int sdk) {
        this.report = report;
        this.system = system;
        this.version = version;
        this.sdk = sdk;
    }

    @Override public void uncaughtException(Thread thread, Throwable error) {
        try {
            if (writing.compareAndSet(false, true)) {
                try {
                    save(error);
                } finally {
                    writing.set(false);
                }
            }
        } catch (Throwable ignored) {
            // A full disk or exhausted heap must not replace the original failure.
        } finally {
            system.uncaughtException(thread, error);
        }
    }

    private void save(Throwable error) throws Exception {
        File temp = new File(report.getParentFile(), report.getName() + ".tmp");
        try (PrintWriter out = new PrintWriter(new FileOutputStream(temp))) {
            out.println("timeMs=" + System.currentTimeMillis() + " version=" + version
                + " sdk=" + sdk + " phase=" + phase);
            for (int depth = 0; error != null && depth < 3; depth++, error = error.getCause()) {
                String type = error.getClass().getName();
                out.println(type.startsWith("java.lang.") ? type : "Other");
                int remaining = 16;
                for (StackTraceElement frame : error.getStackTrace()) {
                    String owner = frame.getClassName();
                    String method = frame.getMethodName();
                    if (!(owner.startsWith("top.qiuli55.flux.mobile.") ||
                          owner.startsWith("androidx.") || owner.startsWith("android."))) continue;
                    if (owner.length() > 180 || method.length() > 100 ||
                        !owner.matches("[A-Za-z0-9_.$]+") || !method.matches("[A-Za-z0-9_$<>-]+")) continue;
                    out.println(owner + "." + method + ":" + frame.getLineNumber());
                    if (--remaining == 0) break;
                }
            }
            if (out.checkError()) return;
        }
        Files.move(temp.toPath(), report.toPath(), StandardCopyOption.ATOMIC_MOVE,
                   StandardCopyOption.REPLACE_EXISTING);
    }
}
