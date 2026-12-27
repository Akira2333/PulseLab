package io.pulselab.agent;

import java.util.Iterator;
import org.json.JSONObject;

/** Independent immutable packets. A frame, its timing and its low percentile
 *  must describe the same packet and presentation layer. */
final class LiveReadings {
    private static final String[] KEYS = {"fps", "cpu", "ft", "low", "gpu", "appcpu", "pss", "brightness"};
    private static final int[] LIMITS = {999, 100, 9999, 999, 100, 100, 99999, 100};
    private static final long MAX_AGE = 7000;
    private static final long GPU_LIMIT = 2000;
    private final Double[] values = new Double[KEYS.length];
    private final long[] cacheMs = new long[KEYS.length];
    private final long received;
    private final Wire source;
    private final String app;
    private final boolean layer;
    private final boolean usable;
    private String frameState = "";
    private final boolean gpuCached;

    private static String packageName(String input) {
        return input != null && input.matches("[a-zA-Z0-9_.]{1,255}") ? input : "";
    }

    LiveReadings(Wire source, String query, long at) {
        this.source = source;
        gpuCached = false;
        boolean valid = false;
        for (int i = 0; i < KEYS.length; i++) {
            values[i] = Telemetry.metric(query, KEYS[i], LIMITS[i]);
            valid |= values[i] != null;
        }
        String pkg = "";
        for (String param : query.split("&"))
            if (param.startsWith("pkg=")) pkg = packageName(param.substring(4));
        app = pkg;
        layer = values[0] != null;
        usable = valid;
        received = valid ? at : -1;
    }

    LiveReadings(JSONObject packet, long at) {
        source = null;
        // The packet age includes time spent in other probes. Only a previous
        // poll's reused GPU value should display the approximation marker.
        gpuCached = Boolean.TRUE.equals(packet.opt("gpu_cached"));
        app = packageName(packet.optString("package", ""));
        layer = Boolean.TRUE.equals(packet.opt("layer_ok"));
        String stage = packet.optString("sf_state","");
        if (stage.matches("[a-z_]{1,32}")) frameState = stage;
        boolean valid = false;
        for (int i = 0; i < KEYS.length; i++) {
            if (!layer && (i == 0 || i == 2 || i == 3)) continue;
            Object raw = packet.opt(KEYS[i]);
            if (!(raw instanceof Number)) continue;
            String timeKey = i == 4 ? "gpu_age_ms" : i == 6 ? "pss_age_ms" : i == 7 ? "brightness_age_ms" : null;
            if (timeKey != null && packet.has(timeKey)) {
                long cache = packet.optLong(timeKey, -1);
                if (cache < 0 || cache >= MAX_AGE || (i == 4 && cache > GPU_LIMIT)) continue;
                cacheMs[i] = cache;
            }
            double v = ((Number)raw).doubleValue();
            if (Double.isFinite(v) && v >= 0 && v <= LIMITS[i]) {
                values[i] = v;
                valid = true;
            }
        }
        received = at;
        usable = valid;
    }

    private static long age(LiveReadings packet, long now) {
        return packet == null || packet.received < 0 ? -1 : Math.max(0, now - packet.received);
    }

    boolean usable() { return usable; }
    boolean localFrame() { return source == null && layer && values[0] != null; }

    private Double value(int i, long now) {
        long totalAge = age(this, now) + cacheMs[i];
        if (i == 4 && source == null && totalAge > GPU_LIMIT) return null;
        return totalAge < MAX_AGE ? values[i] : null;
    }

    static JSONObject snapshot(JSONObject local, LiveReadings remote, Wire active,
                               LiveReadings device, long now) {
        JSONObject out = new JSONObject();
        Iterator<String> names = local.keys();
        while (names.hasNext()) {
            String key = names.next();
            if (key.equals("basic_cpu_pct") || key.equals("basic_gpu_pct")
                    || key.equals("cpu") || key.equals("gpu")) continue;
            Sensors.put(out, key, local.opt(key));
        }
        if (active == null || remote == null || remote.source != active) remote = null;
        long computerAge = age(remote, now), phoneAge = age(device, now);
        if (computerAge < 0 || computerAge >= MAX_AGE) remote = null;
        if (phoneAge < 0 || phoneAge >= MAX_AGE) device = null;
        boolean known = device != null && remote != null && !device.app.isEmpty() && !remote.app.isEmpty();
        boolean same = known && device.app.equals(remote.app);
        // If the foreground has changed, never attribute the old game's FPS to the next app.
        boolean changed = known && !same;
        LiveReadings primary;
        if (changed) primary = computerAge < phoneAge ? remote : device;
        else if (device != null && device.layer && device.values[0] != null) primary = device;
        else if (remote != null && remote.layer) primary = remote;
        else if (device != null && device.usable) primary = device;
        else primary = remote;
        String selected = primary == null ? "none" : primary == device ? "local" : "desktop";
        StringBuilder supplemental = new StringBuilder();
        boolean hasData = false, fromPrimary = false;
        for (int i = 0; i < KEYS.length; i++) {
            LiveReadings provider = primary;
            Double value = primary == null ? null : primary.value(i, now);
            // Only whole-device values can be borrowed across apps. Application
            // CPU/PSS may be borrowed if both packets name the same package.
            if (value == null && (i == 1 || i == 4 || i == 7 || (same && (i == 5 || i == 6)))) {
                LiveReadings fallback = primary == remote ? device : remote;
                if (fallback != null && fallback.value(i, now) != null) {
                    value = fallback.value(i, now);
                    provider = fallback;
                    if (supplemental.length() > 0) supplemental.append(',');
                    supplemental.append(KEYS[i]);
                    if (primary == null) selected = fallback == remote ? "desktop" : "local";
                }
            }
            if (value != null) {
                hasData = true;
                fromPrimary |= provider == primary;
                if ((i == 4 || i == 6 || i == 7) && provider == device)
                    Sensors.put(out, KEYS[i] + "_age_ms", phoneAge + provider.cacheMs[i]);
                if (i == 4 && provider == device)
                    Sensors.put(out, "gpu_cached", provider.gpuCached);
            }
            Sensors.put(out, KEYS[i], value);
        }
        if (!hasData) selected = "none";
        else if (!fromPrimary) {
            selected = primary == device ? "desktop" : "local";
            supplemental.setLength(0);
        }
        // Ordinary readouts never fill a gap in a partial desktop or activated
        // packet. A hand-off may race one last ordinary one-second snapshot.
        long stamp = local.optLong("elapsed_ms", -1);
        if ("none".equals(selected) && active == null && device == null && remote == null
                && stamp >= 0 && now >= stamp && now - stamp < 2500) {
            for (String key : new String[]{"cpu", "gpu"}) {
                String field = "basic_" + key + "_pct";
                Object v = local.opt(field);
                if (!(v instanceof Number)) continue;
                double percent = ((Number)v).doubleValue();
                if (!Double.isFinite(percent) || percent < 0 || percent > 100) continue;
                Sensors.put(out, field, percent);
                Sensors.put(out, key, percent);
            }
        }
        Sensors.put(out, "local_age_ms", phoneAge);
        Sensors.put(out, "desktop_age_ms", computerAge);
        Sensors.put(out, "preview_age_ms", "local".equals(selected) ? phoneAge :
                "desktop".equals(selected) ? computerAge : Math.max(computerAge, phoneAge));
        Sensors.put(out, "preview_source", selected);
        Sensors.put(out, "preview_extra", supplemental.toString());
        Sensors.put(out, "local_package", device == null ? "" : device.app);
        Sensors.put(out, "preview_package", !fromPrimary || primary == null ? "" : primary.app);
        Sensors.put(out, "layer_ok", device != null && device.layer);
        Sensors.put(out, "sf_state", device == null ? "" : device.frameState);
        return out;
    }
}
