package io.pulselab.agent;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.BatteryManager;
import android.os.SystemClock;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.Locale;

/**
 * Same Java package as the shared Wire and Telemetry helpers. The installed
 * application ID is still io.pulselab.example. No dependency on the full APK.
 */
public final class BatteryPeer implements AutoCloseable {
    private final Context context;
    private final Wire wire;
    private boolean preview;
    private Double desktopFps;
    private long receivedMs;

    public BatteryPeer(Context context, String token) {
        this.context = context.getApplicationContext();
        wire = new Wire(token, this::handle);
    }

    public boolean listen() {
        wire.listen("");  // ADB forward only, never bind a LAN address.
        return wire.online;
    }

    public synchronized void preview(boolean enabled) {
        preview = enabled;
        if (!enabled) desktopFps = null;
    }

    public synchronized String previewText() {
        if (!preview) return "电脑回传已关闭";
        if (desktopFps == null) return "电脑回传 FPS  ·  暂无读数";
        if (SystemClock.elapsedRealtime() - receivedMs > 3000)
            return "电脑回传 FPS  ·  已过期";
        return String.format(Locale.ROOT, "电脑回传  ·  %.1f FPS", desktopFps);
    }

    private synchronized boolean receive(String path) {
        // A bare /sample is a status poll. A query carrying no FPS means missing.
        if (preview && path.startsWith("/sample?")) {
            desktopFps = Telemetry.metric(path.substring(8), "fps", 1000);
            receivedMs = SystemClock.elapsedRealtime();
        }
        return preview;
    }

    private String handle(Wire source, String path, boolean local) {
        if (!local || source != wire || !("/sample".equals(path) || path.startsWith("/sample?")))
            return "{\"ok\":false,\"error\":\"仅支持 /sample\"}";
        try {
            JSONObject result = new JSONObject()
                .put("ok", true).put("protocol", 1).put("role", "monitor").put("ip", "")
                .put("wants_preview", receive(path)).put("preview_ms", 1000)
                .put("local_capable", false).put("local_connected", false).put("local_enabled", false);
            // Only authenticated requests reach this worker. No periodic sampling job.
            readBattery(result);
            return result.toString();
        } catch (JSONException | RuntimeException invalid) {
            return "{\"ok\":false,\"error\":\"读取样本失败\"}";
        }
    }

    private void readBattery(JSONObject result) throws JSONException {
        result.put("elapsed_ms", SystemClock.elapsedRealtime());
        Intent state = null;
        try {
            state = context.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        } catch (RuntimeException unavailable) { /* A device may restrict battery broadcasts. */ }
        if (state != null && !state.getBooleanExtra(BatteryManager.EXTRA_PRESENT, true)) return;
        Boolean plugged = null;
        Integer status = null, voltage = null;
        if (state != null) {
            int power = state.getIntExtra(BatteryManager.EXTRA_PLUGGED, -1);
            int mode = state.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
            int mv = state.getIntExtra(BatteryManager.EXTRA_VOLTAGE, -1);
            int level = state.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
            int scale = state.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
            int tenths = state.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Integer.MIN_VALUE);
            if (power >= 0) plugged = power != 0;
            if (mode >= BatteryManager.BATTERY_STATUS_UNKNOWN && mode <= BatteryManager.BATTERY_STATUS_FULL)
                status = mode;
            if (mv >= 2000 && mv <= 10000) voltage = mv;
            if (scale > 0 && level >= 0 && level <= scale) result.put("battery_pct", 100.0 * level / scale);
            if (tenths >= -500 && tenths <= 1000) result.put("battery_c", tenths / 10.0);
            result.put("plugged", plugged).put("battery_status", status).put("voltage_mv", voltage);
            if (mode == BatteryManager.BATTERY_STATUS_CHARGING || Boolean.TRUE.equals(plugged))
                result.put("charging", true);
            else if (mode == BatteryManager.BATTERY_STATUS_DISCHARGING && Boolean.FALSE.equals(plugged))
                result.put("charging", false);
        }
        Double raw;
        try {
            BatteryManager gauge = context.getSystemService(BatteryManager.class);
            if (gauge == null) return;
            raw = Telemetry.milliamps(gauge.getLongProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW));
        } catch (RuntimeException unavailable) { return; }
        if (raw == null || raw == 0) return; // Some unsupported gauges return zero.
        Double current = Telemetry.current(plugged, status, raw);
        result.put("current_raw_ma", raw).put("current_ma", current)
            .put("current_inverted", !raw.equals(current));
        if (Integer.valueOf(BatteryManager.BATTERY_STATUS_DISCHARGING).equals(status))
            result.put("power_w", Telemetry.dischargeWatts(plugged, current, voltage));
    }

    @Override public void close() {
        preview(false);
        wire.close();
    }
}
