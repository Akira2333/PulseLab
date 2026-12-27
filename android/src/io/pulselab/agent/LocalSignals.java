package io.pulselab.agent;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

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
