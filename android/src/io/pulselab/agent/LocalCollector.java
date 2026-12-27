package io.pulselab.agent;

import android.os.SystemClock;
import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/** Read-only app_process entry point. No TCP listener, shell interpreter, user-supplied
 * commands, settings changes or file writes. Only the authenticated app can poll it. */
public final class LocalCollector {
    private static final String DUMP = "/system/bin/dumpsys";
    private static final String KGSL = "/sys/class/kgsl/kgsl-3d0/";
    private final LocalSignals signals = new LocalSignals();
    private final LocalTwin twin = new LocalTwin();
    private final Set<String> excluded = new HashSet<>();
    private String app, layer;
    private long scanAt, lastPoll, deadline;
    private long memoryAt = -1, brightnessAt = -1;
    private Double memory, brightness;

    public static void main(String[] args) {
        if (args == null || args.length != 1 || !args[0].matches("[0-9]{4,5}")) return;
        int port = Integer.parseInt(args[0]);
        if (port < 1024 || port > 65535) return;
        final String token;
        try {
            token = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.US_ASCII)).readLine();
        } catch (IOException e) { return; }
        if (token == null || !token.matches("[0-9a-f]{64}")) return;
        InetSocketAddress endpoint = new InetSocketAddress("127.0.0.1",port);
        long reconnectUntil = SystemClock.elapsedRealtime() + 20000;
        while (SystemClock.elapsedRealtime() < reconnectUntil) {
            boolean served = false;
            try (Socket socket = new Socket()) {
                socket.connect(endpoint,1200);
                socket.setTcpNoDelay(true);
                socket.setSoTimeout(1800);
                if (!LocalAuth.client(socket,token)) return;
                socket.setSoTimeout(10000);
                InputStream input = new BufferedInputStream(socket.getInputStream(), 64);
                OutputStream output = socket.getOutputStream();
                LocalCollector sampler = new LocalCollector();
                for (;;) {
                    String cmd = command(input);
                    if (cmd == null) break;
                    if (cmd.equals("STOP")) return;
                    String result = "{}";
                    if (cmd.equals("IDLE")) {
                        sampler = new LocalCollector();
                    } else if (cmd.matches("POLL (500|1000|2000|5000)")) {
                        try { result = sampler.sample(Integer.parseInt(cmd.substring(5))); }
                        catch (RuntimeException unavailable) { sampler = new LocalCollector(); }
                    } else return;
                    output.write((result + "\n").getBytes(StandardCharsets.UTF_8));
                    served = true;
                }
            } catch (IOException | RuntimeException disconnected) {
                // Restart with empty counters, never carry app or frame history across a socket.
            }
            if (served) reconnectUntil = SystemClock.elapsedRealtime() + 20000;
            SystemClock.sleep(350);
        }
    }

    private static String command(InputStream in) throws IOException {
        StringBuilder line = new StringBuilder(12);
        while (line.length() < 24) {
            int c = in.read();
            if (c == -1) return null;
            if (c == '\n') return line.toString();
            if (c == '\r') return in.read() == '\n' ? line.toString() : "";
            if (c < 32 || c > 126) return "";
            line.append((char)c);
        }
        return "";
    }

    private static String first(String path) {
        try (BufferedReader lines = new BufferedReader(new InputStreamReader(
                new FileInputStream(path), StandardCharsets.US_ASCII), 512)) {
            return lines.readLine();
        } catch (IOException | SecurityException denied) { return null; }
    }

    /** Drain stdout while waiting, also when dumpsys exceeds pipe capacity. Do not retain
     * window detail beyond the two focus markers. A truncated or failed dump is missing. */
    private static final class Drain extends Thread {
        private final InputStream source;
        private final int filter;
        volatile String result;
        Drain(InputStream source, int filter) {
            super("PulseDump");
            this.source = source;
            this.filter = filter;
            setDaemon(true);
        }
        @Override public void run() {
            StringBuilder kept = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(source, StandardCharsets.UTF_8))) {
                int left = filter == ALL ? 524288 : 4194304;
                String line;
                while ((line = reader.readLine()) != null) {
                    left -= line.length() + 1;
                    if (left < 0 || line.contains("DUMP TIMEOUT")) return;
                    if (filter == ALL || (filter == FOCUS && (line.contains("mCurrentFocus=") || line.contains("mFocusedApp=")))
                            || (filter == DISPLAY && line.contains("mScreenBrightness="))
                            || (filter == MEMORY && (line.contains("MEMINFO in pid") || line.contains("TOTAL"))))
                        kept.append(line).append('\n');
                }
                result = kept.toString();
            } catch (IOException ignored) { }
        }
    }

    private static final int ALL = 0, FOCUS = 1, MEMORY = 2, DISPLAY = 3;

    private String dump(ProcessBuilder request, int filter) {
        long until = Math.min(deadline, SystemClock.elapsedRealtime() + (filter == MEMORY || filter == DISPLAY ? 240 : 650));
        if (until - SystemClock.elapsedRealtime() < 20) return "";
        Process child = null;
        try {
            child = request.redirectErrorStream(true).start();
            child.getOutputStream().close();
            Drain drain = new Drain(child.getInputStream(), filter);
            drain.start();
            if (!child.waitFor(Math.max(1, until - SystemClock.elapsedRealtime()), TimeUnit.MILLISECONDS)
                    || child.exitValue() != 0) return "";
            drain.join(Math.max(1, until - SystemClock.elapsedRealtime()));
            String value = drain.result;
            return value == null ? "" : value;
        } catch (IOException | RuntimeException unavailable) {
            return "";
        } catch (InterruptedException stop) {
            Thread.currentThread().interrupt();
            return "";
        } finally {
            if (child != null && child.isAlive()) child.destroyForcibly();
        }
    }

    private String component;
    private String frameState = "idle";
    private long retryCompactAt;

    private String focus() {
        // "displays" carries the focus markers on AOSP and avoids the much larger
        // per-window dump. An explicit null still means the foreground is unknown.
        long now = SystemClock.elapsedRealtime();
        if (now >= retryCompactAt) {
            String compact = dump(new ProcessBuilder(DUMP, "-t", "1", "window", "displays"), FOCUS);
            if (!compact.isEmpty()) return LocalSignals.component(compact);
            retryCompactAt = now + 30000;
        }
        return LocalSignals.component(dump(new ProcessBuilder(DUMP, "-t", "1", "window"), FOCUS));
    }

    private void changeApp(String current) {
        component = current;
        app = LocalSignals.owner(current);
        layer = null;
        excluded.clear();
        signals.resetFrames();
        twin.reset();
        signals.resetApp();
        memory = null;
        memoryAt = -1;
        scanAt = 0;
    }

    private void frames(long start) {
        frameState = app == null ? "focus" : "no_layer";
        if (app == null) return;
        String names = null;
        if (layer == null || start >= scanAt) {
            names = dump(new ProcessBuilder(DUMP, "-t", "1", "SurfaceFlinger", "--list"), ALL);
            String found = LocalSignals.layer(names, app, excluded, component);
            if (names.isEmpty()) frameState = "list_unavailable";
            if (found == null && !excluded.isEmpty()) {
                excluded.clear();
                found = LocalSignals.layer(names, app, excluded, component);
            }
            // Do not oscillate merely because the compositor reordered two equal layers.
            if (found != null && !found.equals(layer) && found.equals(LocalSignals.sibling(names, layer)))
                found = layer;
            if (found == null || !found.equals(layer)) signals.resetFrames();
            layer = found;
            scanAt = start + 3000;
        }
        for (int attempt = 0; layer != null && attempt < 2; attempt++) {
            // Exactly one argument from --list, never interpolated into a shell command.
            String latency = dump(new ProcessBuilder(DUMP, "-t", "1", "SurfaceFlinger", "--latency", layer), ALL);
            if (signals.present(latency)) {
                frameState = signals.fps == null ? "baseline" : "ready";
                if (names != null) twin.scan(names, layer);
                String other = twin.request(signals, start);
                if (other != null && SystemClock.elapsedRealtime() - start < 300) {
                    String alternative = dump(new ProcessBuilder(DUMP, "-t", "1", "SurfaceFlinger", "--latency", other), ALL);
                    if (twin.accept(signals, alternative, start)) {
                        excluded.add(layer);
                        excluded.remove(other);
                        layer = other;
                        scanAt = start + 3000;
                    }
                }
                return;
            }
            twin.reset();
            // A new VRI or SurfaceView may be listed before its first actual presentation.
            // A transient absence must not blacklist that layer for the rest of the activity.
            frameState = latency.isEmpty() ? "latency_unavailable" : "no_present";
            String rejected = layer;
            layer = null;
            if (excluded.size() > 20) excluded.clear();
            // A non-presenting container can have the same activity name as its VRI.
            // Use the already enumerated list to try a second candidate in this poll.
            if (attempt == 0 && names != null && !latency.isEmpty() && SystemClock.elapsedRealtime() - start < 600)
                layer = LocalSignals.alternative(names, app, excluded, component, rejected);
        }
    }

    private static void number(JSONObject out, String key, Double value, double max) {
        if (value != null && value >= 0 && value <= max) {
            try { out.put(key, Math.round(value * 1000.0) / 1000.0); }
            catch (org.json.JSONException ignored) { }
        }
    }

    private void optionalApp(JSONObject out) {
        if (app == null) return;
        String pid = dump(new ProcessBuilder("/system/bin/pidof", app), ALL).trim();
        String path = pid.matches("[1-9][0-9]{0,8}") ? "/proc/" + pid + "/stat" : null;
        long[] task = path == null ? null : LocalSignals.task(pid, first(path));
        boolean same = signals.matches(task);
        if (!same) {
            memoryAt = -1;
            memory = null;
        }
        Double appCpu = signals.appCpu(task, first("/proc/stat"));
        if (task == null) return;
        long now = SystemClock.elapsedRealtime();
        if (memoryAt < 0 || now - memoryAt >= 5000) {
            memoryAt = now;
            String data = dump(new ProcessBuilder(DUMP, "-t", "1", "meminfo", "--local", "-s", pid), MEMORY);
            if (!signals.matches(LocalSignals.task(pid, first(path)))) {
                signals.resetApp();
                memory = null;
                return;
            }
            memory = LocalSignals.pss(data, pid, app);
        }
        number(out, "appcpu", appCpu, 100);
    }

    private static void cached(JSONObject out, String key, Double value, long stamp, double max) {
        long age = SystemClock.elapsedRealtime() - stamp;
        if (value != null && stamp >= 0 && age >= 0 && age < 6000) {
            number(out, key, value, max);
            number(out, key + "_age_ms", (double)age, 6000);
        }
    }

    private void optional(JSONObject out, long start, int interval) {
        // Ancillary probes cannot delay or discard the primary SF and system samples.
        deadline = Math.min(deadline, start + Math.min(800, Math.max(350, interval * 2 / 3)));
        if (deadline - SystemClock.elapsedRealtime() < 35) {
            signals.resetApp();
            memory = null;
            return;
        }
        optionalApp(out);
        long now = SystemClock.elapsedRealtime();
        if ((brightnessAt < 0 || now - brightnessAt >= 3000) && deadline - now > 45) {
            brightnessAt = now;
            brightness = LocalSignals.brightness(dump(new ProcessBuilder(DUMP, "-t", "1", "display"), DISPLAY));
        }
        cached(out, "pss", memory, memoryAt, 99999);
        cached(out, "brightness", brightness, brightnessAt, 100);
    }

    private String sample(int interval) {
        long start = SystemClock.elapsedRealtime();
        deadline = start + 1700;
        if (lastPoll != 0 && start - lastPoll > Math.max(3000, interval * 3)) {
            changeApp(null);
            signals.resetSystem();
        }
        lastPoll = start;
        JSONObject out = new JSONObject();
        number(out, "cpu", signals.cpu(first("/proc/stat")), 100);
        String percent = first(KGSL + "gpu_busy_percentage");
        Double gpu = LocalSignals.percent(percent);
        long gpuAt = start;
        if (gpu == null) {
            gpu = signals.busy(first(KGSL + "gpubusy"), start);
            gpuAt = signals.gpuAt();
        }

        String current = focus();
        if (current == null || !current.equals(component)) changeApp(current);
        frames(start);
        if (app != null && SystemClock.elapsedRealtime() - start > 250) {
            String after = focus();
            if (!component.equals(after)) { changeApp(after); frameState = "switch"; }
        }
        try {
            if (app != null) out.put("package", app);
            out.put("layer_ok", layer != null && signals.haveBaseline());
            out.put("sf_state", frameState);
        } catch (org.json.JSONException ignored) { }
        number(out, "fps", signals.fps, 999);
        number(out, "ft", signals.ft, 9999);
        number(out, "low", signals.low, 999);
        try { optional(out, start, interval); }
        catch (RuntimeException unavailable) { signals.resetApp(); memory = null; }
        long gpuAge = SystemClock.elapsedRealtime() - gpuAt;
        if (gpu != null && gpuAt >= 0 && gpuAge >= 0 && gpuAge < 2000) {
            number(out, "gpu", gpu, 100);
            number(out, "gpu_age_ms", (double)gpuAge, 2000);
            try { out.put("gpu_cached", gpuAt < start); }
            catch (org.json.JSONException ignored) { }
        }
        return out.toString();
    }
}
