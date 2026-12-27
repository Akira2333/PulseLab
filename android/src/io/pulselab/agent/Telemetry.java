package io.pulselab.agent;

/** Conversions shared with the JVM tests. Null means the gauge cannot support this field. */
final class Telemetry {
    static Double rate(long bytes, long previous, long intervalMs) {
        if (previous < 0 || bytes < previous || intervalMs <= 0) return null;
        return (bytes - previous) * 1000.0 / (1024.0 * intervalMs);
    }
    static Double milliamps(long microamps) {
        if (microamps < -50000000L || microamps > 50000000L) return null;
        return microamps / 1000.0;
    }
    static Double remaining(long microampHours) {
        if (microampHours <= 0 || microampHours > 50000000L) return null;
        return microampHours / 1000.0;
    }
    static Double full(long microampHours, Double remaining) {
        Double mah = remaining(microampHours);
        if (mah == null || mah < 100.0 || (remaining != null && remaining > mah * 1.05)) return null;
        return mah;
    }
    static Double current(Boolean plugged, Integer status, Double raw) {
        // BATTERY_STATUS_DISCHARGING = 3. Some vendors reverse the gauge polarity.
        if (Boolean.FALSE.equals(plugged) && Integer.valueOf(3).equals(status)
                && raw != null && raw >= 0.01 && raw <= 30000) return -raw;
        return raw;
    }
    static Double dischargeWatts(Boolean plugged, Double ma, Integer mv) {
        if (!Boolean.FALSE.equals(plugged) || ma == null || mv == null || mv < 2000 || mv > 10000
                || ma > -0.01 || ma < -30000) return null;
        return -ma * mv / 1000000.0;
    }
    static Double metric(String query, String key, double max) {
        if (query == null) return null;
        for (String param : query.split("&")) {
            if (!param.startsWith(key + "=")) continue;
            String raw = param.substring(key.length() + 1);
            if (!raw.matches("[0-9]{1,5}(\\.[0-9]{1,2})?")) return null;
            double value = Double.parseDouble(raw);
            return value <= max ? value : null;
        }
        return null;
    }
}
