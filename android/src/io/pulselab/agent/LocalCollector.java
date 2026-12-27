package io.pulselab.agent;

import java.net.Socket;
import java.net.InetSocketAddress;
import android.os.SystemClock;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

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

/** Platform-independent parsers and rolling counters, package-local for offline tests. */
final class LocalSignals {
    private static final Pattern PACKAGE = Pattern.compile("\\s([A-Za-z][A-Za-z0-9_]*(?:\\.[A-Za-z][A-Za-z0-9_]*)*)/([A-Za-z0-9_.$]+)");
    private static final Pattern WRAPPED = Pattern.compile("RequestedLayerState\\{(.+?#\\d+)(?:\\s+[^}]*)?\\}");
    private static final Pattern IGNORE = Pattern.compile("ActivityRecord|InputSink|Splash Screen|Snapshot|Background for|Dim Layer|Container|Starting Window", Pattern.CASE_INSENSITIVE);
    private static final Pattern INVALID_NAME = Pattern.compile("[\\p{Cntrl};&|\u0060<>]");
    private static final Pattern PERCENT = Pattern.compile("\\s*(\\d{1,3}(?:\\.\\d{1,4})?)\\s*%?\\s*");
    private static final Pattern BRIGHTNESS = Pattern.compile("(?m)^\\s*mScreenBrightness=(\\d{1,3}(?:\\.\\d+)?)\\s*$");
    private static final Pattern TOTAL = Pattern.compile("(?m)^\\s*TOTAL(?:\\s+PSS:)?\\s+(\\d{1,10})\\b");
    private static final Pattern MEM_HEADER = Pattern.compile("MEMINFO in pid\\s+(\\d+)\\s+\\[([^\\]]+)\\]");
    private long total = -1, idle;
    private long[] process;
    private long systemAtProcess;
    private final ArrayDeque<long[]> gpu = new ArrayDeque<>();
    private long previous;
    private boolean stationary;
    private final ArrayDeque<Double> recent = new ArrayDeque<>();
    Double fps, ft, low;

    static String focus(String text) {
        return owner(component(text));
    }

    static String owner(String component) {
        return component == null ? null : component.substring(0, component.indexOf('/'));
    }

    static String component(String text) {
        for (String key : new String[]{"mCurrentFocus=", "mFocusedApp="}) {
            for (String line : text.split("\n")) {
                int at = line.indexOf(key);
                if (at < 0) continue;
                Matcher matcher = PACKAGE.matcher(line.substring(at + key.length()));
                if (!matcher.find() || matcher.group(1).length() > 255 || matcher.group(2).length() > 512) return null;
                return matcher.group(1) + "/" + matcher.group(2);
            }
        }
        return null;
    }

    static String layer(String text, String pkg, Set<String> excluded) {
        return layer(text, pkg, excluded, null);
    }

    static String alternative(String names, String pkg, Set<String> excluded, String component, String rejected) {
        Set<String> missed = new HashSet<>(excluded);
        missed.add(rejected);
        String next = layer(names, pkg, missed, component);
        // A hidden window from a different Activity cannot replace a starting VRI.
        if (rejected.startsWith("VRI-") && (next == null || !next.startsWith("VRI-")
                || !next.equals(sibling(names, rejected)))) return null;
        return next;
    }

    private static String cleanLayer(String line) {
        String name = line.trim();
        if (name.isEmpty() || name.length() > 2048) return null;
        Matcher wrapper = WRAPPED.matcher(name);
        if (wrapper.matches()) name = wrapper.group(1);
        else if (name.startsWith("RequestedLayerState{")) return null;
        if (name.length() > 512 || name.startsWith("-") || INVALID_NAME.matcher(name).find()) return null;
        return name;
    }

    // Never promote a UI animation just because the game's SurfaceView is stationary.
    // Two candidates must be identical except for the compositor's numeric layer ID.
    static String sibling(String text, String layer) {
        if (layer == null || (!layer.contains("SurfaceView") && !layer.startsWith("VRI-"))) return null;
        int suffix = layer.lastIndexOf('#');
        if (suffix <= 0 || !layer.substring(suffix + 1).matches("[0-9]+")) return null;
        String prefix = layer.substring(0, suffix + 1), other = null;
        boolean active = false;
        for (String line : text.split("\n")) {
            String name = cleanLayer(line);
            if (layer.equals(name)) active = true;
            else if (name != null && name.startsWith(prefix) && name.substring(prefix.length()).matches("[0-9]+")) {
                if (other != null && !other.equals(name)) return null;
                other = name;
            }
        }
        return active ? other : null;
    }

    static String layer(String text, String pkg, Set<String> excluded, String component) {
        if (pkg == null || pkg.isEmpty()) return null;
        Pattern owner = Pattern.compile("(?<![\\w.])" + Pattern.quote(pkg) + "(?![\\w.])");
        Pattern active = null;
        if (component != null && component.startsWith(pkg + "/")) {
            String name = component.substring(pkg.length() + 1);
            String full = name.startsWith(".") ? pkg + name : name;
            String shortName = full.startsWith(pkg + ".") ? full.substring(pkg.length()) : full;
            active = Pattern.compile(Pattern.quote(pkg + "/") + "(?:" + Pattern.quote(full)
                    + "|" + Pattern.quote(shortName) + ")(?![\\w.$])");
        }
        int best = -1;
        String chosen = null;
        for (String line : text.split("\n")) {
            String name = cleanLayer(line);
            if (name == null || excluded.contains(name)
                    || !owner.matcher(name).find() || IGNORE.matcher(name).find()) continue;
            int score = (name.contains("SurfaceView") ? 4 : 0) + (name.contains("BLAST") ? 2 : 0)
                    + (name.startsWith("VRI-") ? 3 : 0) + (name.contains("/") ? 1 : 0);
            if (active != null && active.matcher(name).find()) score += 8;
            if (score >= best) { best = score; chosen = name; }
        }
        return chosen;
    }

    void resetSystem() { total = -1; gpu.clear(); }

    void resetApp() { process = null; }

    static long[] task(String pid, String line) {
        if (line == null || !line.startsWith(pid + " (")) return null;
        int close = line.lastIndexOf(") ");
        if (close < 0) return null;
        String[] f = line.substring(close + 2).trim().split("\\s+");
        if (f.length < 20) return null;
        try {
            // comm can contain both spaces and ')'. Fields 14/15 are process ticks,
            // field 22 is starttime, which distinguishes reuse of the same PID.
            long user = Long.parseLong(f[11]), kernel = Long.parseLong(f[12]), birth = Long.parseLong(f[19]);
            if (user < 0 || kernel < 0 || birth < 0 || user > Long.MAX_VALUE - kernel) return null;
            return new long[]{Long.parseLong(pid), birth, user + kernel};
        } catch (NumberFormatException invalid) { return null; }
    }

    boolean matches(long[] next) {
        return process != null && next != null && next[0] == process[0] && next[1] == process[1];
    }

    Double appCpu(long[] next, String cpuLine) {
        long[] counts = counters(cpuLine);
        if (next == null) { resetApp(); return null; }
        if (counts == null) {
            // A denied aggregate CPU counter must not invalidate independently verified PSS.
            process = next;
            systemAtProcess = -1;
            return null;
        }
        boolean same = matches(next) && systemAtProcess >= 0;
        long dt = counts[0] - systemAtProcess, run = same ? next[2] - process[2] : -1;
        process = next;
        systemAtProcess = counts[0];
        if (!same || dt <= 0 || run < 0 || run > dt) return null;
        return 100.0 * run / dt;
    }

    static Double brightness(String text) {
        Matcher m = BRIGHTNESS.matcher(text);
        if (!m.find()) return null;
        double value = Double.parseDouble(m.group(1));
        return value <= 1 ? value * 100 : null;
    }

    static Double pss(String text, String pid, String pkg) {
        Matcher header = MEM_HEADER.matcher(text);
        if (header.find() && (!pid.equals(header.group(1)) || !pkg.equals(header.group(2)))) return null;
        Matcher total = TOTAL.matcher(text);
        if (!total.find()) return null;
        double value = Double.parseDouble(total.group(1)) / 1024;
        return value > 0 && value <= 99999 ? value : null;
    }

    Double cpu(String line) {
        long old = total, oldIdle = idle;
        total = -1;
        long[] counts = counters(line);
        if (counts == null) return null;
        total = counts[0];
        idle = counts[1];
        long dt = total - old, rest = idle - oldIdle;
        if (old < 0 || dt <= 0 || rest < 0 || rest > dt) return null;
        return 100.0 * (dt - rest) / dt;
    }

    private static long[] counters(String line) {
        if (line == null) return null;
        String[] fields = line.trim().split("\\s+");
        if (fields.length < 5 || !fields[0].equals("cpu")) return null;
        long sum = 0, free = 0;
        try {
            for (int i = 1; i < fields.length && i <= 8; ++i) {
                long value = Long.parseLong(fields[i]);
                if (value < 0 || value > Long.MAX_VALUE - sum) return null;
                sum += value;
                if (i == 4 || i == 5) free += value;
            }
        } catch (NumberFormatException invalid) { return null; }
        return new long[]{sum, free};
    }

    static Double percent(String line) {
        if (line == null) return null;
        Matcher m = PERCENT.matcher(line);
        if (!m.matches()) return null;
        double value = Double.parseDouble(m.group(1));
        return value <= 100 ? value : null;
    }

    Double busy(String line, long now) {
        while (!gpu.isEmpty() && (now - gpu.peekFirst()[0] >= 2000 || gpu.size() >= 8)) gpu.removeFirst();
        if (line == null) return null;
        String[] parts = line.trim().split("\\s+");
        if (parts.length != 2) return null;
        try {
            long active = Long.parseLong(parts[0]), elapsed = Long.parseLong(parts[1]);
            if (elapsed < 0 || active < 0 || active > elapsed) return null;
            // A 0/0 sample has no new measurement interval. Retain only unexpired
            // positive-duration intervals, and keep the original receive timestamp.
            if (elapsed > 0) gpu.addLast(new long[]{now, active, elapsed});
        } catch (NumberFormatException invalid) { return null; }
        if (gpu.isEmpty()) return null;
        double used = 0, duration = 0;
        for (long[] sample : gpu) { used += sample[1]; duration += sample[2]; }
        return 100 * used / duration;
    }

    long gpuAt() { return gpu.isEmpty() ? -1 : gpu.peekLast()[0]; }

    void resetFrames() {
        previous = 0;
        stationary = false;
        recent.clear();
        fps = ft = low = null;
    }

    boolean haveBaseline() { return previous != 0; }

    void adoptFrames(LocalSignals verified) {
        previous = verified.previous;
        stationary = verified.stationary;
        fps = verified.fps;
        ft = verified.ft;
        low = verified.low;
        recent.clear();
        recent.addAll(verified.recent);
    }

    boolean present(String text) {
        fps = ft = low = null;
        String[] lines = text.trim().split("\n");
        if (lines.length < 2 || !lines[0].trim().matches("[0-9]+")) {
            resetFrames();
            return false;
        }
        long old = previous, newest = 0;
        boolean overlap = false;
        ArrayList<Long> fresh = new ArrayList<>();
        for (int i = 1; i < lines.length; ++i) {
            String[] fields = lines[i].trim().split("\\s+");
            if (fields.length != 3) continue;
            long stamp;
            try { stamp = Long.parseLong(fields[1]); }
            catch (NumberFormatException invalid) { continue; }
            if (stamp <= 0 || stamp == Long.MAX_VALUE) continue;
            if (stamp == old) overlap = true;
            if (stamp > old) fresh.add(stamp);
            newest = Math.max(newest, stamp);
        }
        if (newest == 0) { resetFrames(); return false; }
        previous = newest;
        if (old == 0 || newest < old) {
            stationary = false;
            recent.clear();
            return true;
        }
        if (fresh.isEmpty()) {
            fps = 0.0;
            stationary = true;
            recent.clear();
            return true;
        }
        // Do not count the already reported static period again in the first moving sample.
        if (stationary) overlap = false;
        stationary = false;
        // When the ring wrapped, only actual intervals inside the visible ring are known.
        if (!overlap) recent.clear();
        Collections.sort(fresh);
        long before = overlap ? old : fresh.get(0);
        double sum = 0;
        int count = 0;
        for (long stamp : fresh) {
            if (stamp <= before) continue;
            double ms = (stamp - before) / 1e6;
            before = stamp;
            if (ms < 1 || ms > 9999) {
                recent.clear();
                sum = 0;
                count = 0;
                continue;
            }
            sum += ms;
            count++;
            recent.addLast(ms);
            if (recent.size() > 300) recent.removeFirst();
        }
        if (count == 0) return true;
        ft = sum / count;
        fps = 1000.0 / ft;
        if (recent.size() >= 100) {
            ArrayList<Double> sorted = new ArrayList<>(recent);
            Collections.sort(sorted, Collections.reverseOrder());
            int tail = (sorted.size() + 99) / 100;
            double slow = 0;
            for (int i = 0; i < tail; i++) slow += sorted.get(i);
            low = 1000.0 * tail / slow;
        }
        return true;
    }
}

/** Optional same-name layer check. No extra dumps for a single layer or moving content.
 * A stale alternative cannot replace an actual zero reading based on one old buffer. */
final class LocalTwin {
    private final LocalSignals observation = new LocalSignals();
    private String selected, other;
    private int zeros;
    private long retry;

    void reset() {
        selected = other = null;
        zeros = 0;
        retry = 0;
        observation.resetFrames();
    }

    void scan(String text, String current) {
        String next = LocalSignals.sibling(text, current);
        if (next == null || !next.equals(other) || !current.equals(selected)) reset();
        selected = current;
        other = next;
    }

    String request(LocalSignals primary, long now) {
        if (other == null) return null;
        if (primary.fps == null || primary.fps != 0.0) {
            zeros = 0;
            retry = 0;
            observation.resetFrames();
            return null;
        }
        if (zeros < 2) zeros++;
        return zeros == 2 && now >= retry ? other : null;
    }

    boolean accept(LocalSignals primary, String snapshot, long now) {
        if (other == null || zeros < 2 || now < retry || primary.fps == null || primary.fps != 0.0) return false;
        boolean hadEarlier = observation.haveBaseline();
        boolean valid = observation.present(snapshot);
        if (valid && !hadEarlier) return false;
        if (valid && observation.fps != null && observation.fps > 0 && observation.fps <= 999) {
            primary.adoptFrames(observation);
            reset();
            return true;
        }
        observation.resetFrames();
        retry = now + 8000;
        return false;
    }
}
