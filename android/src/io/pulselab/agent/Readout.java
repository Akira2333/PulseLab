package io.pulselab.agent;

import android.content.SharedPreferences;
import java.util.Locale;
import org.json.JSONObject;

final class Readout {
    static final String PREFS = "display";
    static final String PREVIEW_MS = "preview_ms";
    static final int[] INTERVALS = {500, 1000, 2000, 5000};

    static int interval(SharedPreferences prefs) {
        int stored = prefs.getInt(PREVIEW_MS, 1000);
        for (int option : INTERVALS) if (option == stored) return stored;
        return 1000;
    }
    static final Readout FPS = new Readout("fps", "呈现帧率", "FPS", 1, true);
    static final Readout[] ALL = {
        FPS,
        new Readout("cpu", "整机 CPU", "%", 1, true),
        new Readout("gpu", "GPU 占用", "%", 1, true),
        new Readout("refresh_hz", "屏幕刷新率", "Hz", 1, true),
        new Readout("ft", "帧时间", "ms", 1, false),
        new Readout("low", "1% Low", "FPS", 1, false),
        new Readout("appcpu", "应用 CPU", "%", 1, false),
        new Readout("pss", "应用内存", "MiB", 0, false),
        new Readout("brightness", "亮度比例", "%", 1, false),
        new Readout("power_w", "放电功率", "W", 2, true),
        new Readout("battery_c", "电池温度", "°C", 1, true),
        new Readout("battery_pct", "剩余电量", "%", 0, false),
        new Readout("current_ma", "电池电流", "mA", 0, false),
        new Readout("voltage_mv", "电池电压", "mV", 0, false),
        new Readout("charge_mah", "剩余容量", "mAh", 0, false),
        new Readout("capacity_mah", "满充容量", "mAh", 0, false),
        new Readout("available_mb", "可用内存", "MiB", 0, false),
        new Readout("thermal_status", "热状态等级", "", 0, false),
        new Readout("rx_kbs", "全机下载", "KiB/s", 1, false),
        new Readout("tx_kbs", "全机上传", "KiB/s", 1, false),
        new Readout("light_lux", "环境光", "lx", 0, false),
        new Readout("accel_ms2", "合加速度", "m/s²", 2, false),
        new Readout("gyro_rads", "角速度", "rad/s", 2, false),
        new Readout("magnetic_ut", "磁场强度", "μT", 1, false),
        new Readout("proximity_cm", "接近距离", "cm", 1, false),
        new Readout("avg_current_ma", "平均电流", "mA", 0, false),
        new Readout("pressure_hpa", "气压", "hPa", 1, false),
        new Readout("ambient_c", "环境温度", "°C", 1, false),
        new Readout("humidity_pct", "相对湿度", "%", 0, false),
        new Readout("remaining_wh", "剩余能量", "Wh", 2, false),
        new Readout("cpu_mhz", "CPU 当前最高频率", "MHz", 0, true)
    };

    final String key, name, unit;
    private final String format;
    private final boolean enabled;

    private Readout(String key, String name, String unit, int precision, boolean enabled) {
        this.key = key;
        this.name = name;
        this.unit = unit;
        this.format = "%." + precision + "f";
        this.enabled = enabled;
    }

    String formatted(JSONObject sample) {
        double x = sample.optDouble(key, Double.NaN);
        if (!Double.isFinite(x)) return "—";
        String prefix = key.equals("gpu") && sample.optBoolean("gpu_cached") ? "≈" : "";
        return prefix + String.format(Locale.ROOT, format, x);
    }

    static String frameState(JSONObject sample, boolean paused, boolean allowed) {
        return OverlayPolicy.waiting(sample.optString("sf_state", ""), paused,
                sample.optBoolean("local_connected"), sample.optBoolean("desktop_held") ||
                "desktop".equals(sample.optString("preview_source", "")), allowed);
    }

    static boolean hasSelected(SharedPreferences prefs) {
        for (Readout item : ALL) if (item.selected(prefs)) return true;
        return false;
    }

    boolean selected(SharedPreferences prefs) { return prefs.getBoolean(key, enabled); }
}
