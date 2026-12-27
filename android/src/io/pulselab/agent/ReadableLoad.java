package io.pulselab.agent;

import java.io.BufferedReader;
import java.io.FileReader;
import java.io.IOException;

/** Optional unprivileged whole-device load. Read only the aggregate CPU line
 *  and the driver's percentage. Never consume KGSL's reset-on-read counters. */
final class ReadableLoad {
    private static final long BACKOFF_MS = 60_000;
    private static final String CPU = "/proc/stat";
    private static final String GPU = "/sys/class/kgsl/kgsl-3d0/gpu_busy_percentage";
    interface Reader { String first(String path) throws IOException; }
    private final Reader reader;
    private final LocalSignals signals = new LocalSignals();
    private long cpuRetry, gpuRetry, lastCpu = -1;
    private Double cpu, gpu;

    ReadableLoad() {
        this(path -> {
            try (BufferedReader in = new BufferedReader(new FileReader(path), 512)) {
                return in.readLine();
            }
        });
    }

    ReadableLoad(Reader reader) { this.reader = reader; }

    private String read(String path) {
        try { return reader.first(path); }
        catch (IOException | SecurityException inaccessible) { return null; }
    }

    void sample(long now, boolean basicAllowed) {
        cpu = gpu = null;
        if (!basicAllowed) {
            signals.resetSystem();
            lastCpu = -1;
            return;
        }
        if (now >= cpuRetry) {
            if (lastCpu >= 0 && (now <= lastCpu || now - lastCpu > 3500)) {
                signals.resetSystem();
                lastCpu = -1;
            }
            if (lastCpu < 0 || now - lastCpu >= 300) {
                String line = read(CPU);
                // LocalSignals uses the first eight ticks, with idle + iowait
                // counted as idle. The first sample just establishes the baseline.
                cpu = signals.cpu(line);
                lastCpu = now;
                if (line == null || line.trim().isEmpty()) cpuRetry = now + BACKOFF_MS;
            }
        }
        if (now >= gpuRetry) {
            gpu = LocalSignals.percent(read(GPU));
            if (gpu == null) gpuRetry = now + BACKOFF_MS;
        }
    }

    Double cpu() { return cpu; }
    Double gpu() { return gpu; }
}
