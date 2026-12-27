package io.pulselab.agent;

import android.app.ActivityManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.hardware.display.DisplayManager;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.TrafficStats;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Handler;
import android.os.PowerManager;
import android.os.SystemClock;
import android.view.Display;
import java.io.BufferedReader;
import java.io.FileReader;
import java.net.Inet4Address;
import java.net.InetAddress;
import org.json.JSONException;
import org.json.JSONObject;

final class Sensors implements SensorEventListener {
    private final Context app;
    private final SensorManager sensors;
    private final BatteryManager gauge;
    private volatile Intent battery;
    private boolean registered;
    private Double light, pressure, accel, ambient, humidity;
    private Double gyroscope, proximity, magnetometer;
    private long fullRaw = -1;
    private String source;
    private long readAt = -60000;
    private long lastRx = -1, lastTx = -1, lastNetAt = -1;
    private long frequencyRetry;
    private ReadableLoad basicLoad;

    private Double currentClock(long now) {
        if (now < frequencyRetry) return null;
        long maximum = 0;
        for (int core = 0; core < 16; core++) {
            String path = "/sys/devices/system/cpu/cpu"+core+"/cpufreq/scaling_cur_freq";
            try (BufferedReader in = new BufferedReader(new FileReader(path),64)) {
                long khz = Long.parseLong(in.readLine().trim());
                if (khz > maximum && khz <= 10000000) maximum = khz;
            } catch (Exception unavailable) { /* inaccessible or offline */ }
        }
        if (maximum > 0) return maximum / 1000.0;
        frequencyRetry = now + 60000;
        return null;
    }
    private final BroadcastReceiver receiver = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { battery = intent; }
    };

    Sensors(Context context, Handler worker) {
        app = context;
        sensors = app.getSystemService(SensorManager.class);
        gauge = app.getSystemService(BatteryManager.class);
        try {
            battery = app.registerReceiver(receiver, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            registered = true;
        } catch (RuntimeException ignored) {}
        int[] types = { Sensor.TYPE_LIGHT, Sensor.TYPE_PRESSURE, Sensor.TYPE_ACCELEROMETER,
            Sensor.TYPE_AMBIENT_TEMPERATURE, Sensor.TYPE_RELATIVE_HUMIDITY,
            Sensor.TYPE_GYROSCOPE, Sensor.TYPE_PROXIMITY, Sensor.TYPE_MAGNETIC_FIELD };
        for (int type : types) {
            try {
                Sensor sensor = sensors.getDefaultSensor(type);
                if (sensor != null) sensors.registerListener(this, sensor, SensorManager.SENSOR_DELAY_NORMAL, worker);
            } catch (RuntimeException ignored) {}
        }
    }

    void stop() {
        if (sensors != null) sensors.unregisterListener(this);
        if (registered) app.unregisterReceiver(receiver);
    }

    @Override public void onSensorChanged(SensorEvent e) {
        double v = e.values[0];
        if (!Double.isFinite(v)) return;
        switch (e.sensor.getType()) {
            case Sensor.TYPE_LIGHT: light = v; break;
            case Sensor.TYPE_PRESSURE: pressure = v; break;
            case Sensor.TYPE_AMBIENT_TEMPERATURE: ambient = v; break;
            case Sensor.TYPE_RELATIVE_HUMIDITY: humidity = v; break;
            case Sensor.TYPE_PROXIMITY: proximity = v; break;
            case Sensor.TYPE_GYROSCOPE:
            case Sensor.TYPE_MAGNETIC_FIELD:
            case Sensor.TYPE_ACCELEROMETER:
                double y = e.values[1], z = e.values[2];
                if (!Double.isFinite(y) || !Double.isFinite(z)) break;
                double norm = Math.sqrt(v * v + y * y + z * z);
                if (e.sensor.getType() == Sensor.TYPE_GYROSCOPE) gyroscope = norm;
                else if (e.sensor.getType() == Sensor.TYPE_MAGNETIC_FIELD) magnetometer = norm;
                else accel = norm;
                break;
        }
    }
    @Override public void onAccuracyChanged(Sensor s, int accuracy) {}

    private long gauge(int key) {
        try { return gauge.getLongProperty(key); }
        catch (RuntimeException ignored) { return Long.MIN_VALUE; }
    }

    private void readFullCharge(long now) {
        if (now - readAt < 60000) return;
        readAt = now;
        fullRaw = -1;
        source = null;
        for (String supply : new String[] {"battery", "bms"}) {
            String path = "/sys/class/power_supply/" + supply + "/charge_full";
            try (BufferedReader reader = new BufferedReader(new FileReader(path))) {
                long raw = Long.parseLong(reader.readLine().trim());
                if (Telemetry.full(raw, null) != null) {
                    fullRaw = raw;
                    source = supply + "/charge_full";
                    break;
                }
            } catch (Exception ignored) {
                // No fallback to design capacity or division by the battery percentage.
            }
        }
    }

    JSONObject read() { return read(true); }

    JSONObject read(boolean basicAllowed) {
        JSONObject data = new JSONObject();
        final long now = SystemClock.elapsedRealtime();
        if (basicAllowed && basicLoad == null) basicLoad = new ReadableLoad();
        if (basicLoad != null) basicLoad.sample(now, basicAllowed);
        if (basicAllowed) {
            put(data, "basic_cpu_pct", basicLoad.cpu());
            put(data, "basic_gpu_pct", basicLoad.gpu());
            put(data, "cpu", basicLoad.cpu());
            put(data, "gpu", basicLoad.gpu());
        }
        Intent b = battery;
        Boolean plugged = null;
        Integer voltage = null, status = null;
        Double percent = null, temperature = null;
        if (b != null) {
            int level = b.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
            int scale = b.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
            if (scale > 0 && level >= 0 && level <= scale) percent = 100.0 * level / scale;
            int mv = b.getIntExtra(BatteryManager.EXTRA_VOLTAGE, -1);
            if (mv > 0 && mv < 30000) voltage = mv;
            int tenths = b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, -1000);
            if (tenths >= -500 && tenths <= 1600) temperature = tenths / 10.0;
            int power = b.getIntExtra(BatteryManager.EXTRA_PLUGGED, -1);
            if (power >= 0) plugged = power != 0;
            status = b.getIntExtra(BatteryManager.EXTRA_STATUS, BatteryManager.BATTERY_STATUS_UNKNOWN);
        }
        Double rawAmps = Telemetry.milliamps(gauge(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW));
        Double amps = Telemetry.current(plugged, status, rawAmps);
        Double average = Telemetry.milliamps(gauge(BatteryManager.BATTERY_PROPERTY_CURRENT_AVERAGE));
        Double remaining = Telemetry.remaining(gauge(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER));
        long energy = gauge(BatteryManager.BATTERY_PROPERTY_ENERGY_COUNTER);
        readFullCharge(now);
        Double full = Telemetry.full(fullRaw, remaining);
        put(data, "elapsed_ms", now);
        put(data, "cpu_mhz", currentClock(now));
        put(data, "charging", plugged);
        put(data, "battery_status", status);
        put(data, "voltage_mv", voltage);
        put(data, "current_raw_ma", rawAmps);
        put(data, "current_inverted", rawAmps != null && !rawAmps.equals(amps));
        put(data, "current_ma", amps);
        put(data, "avg_current_ma", average);
        put(data, "power_w", Integer.valueOf(BatteryManager.BATTERY_STATUS_CHARGING).equals(status)
            ? null : Telemetry.dischargeWatts(plugged, amps, voltage));
        put(data, "battery_pct", percent);
        put(data, "battery_c", temperature);
        put(data, "charge_mah", remaining);
        put(data, "capacity_mah", full);
        put(data, "capacity_source", full == null ? null : source);
        put(data, "remaining_wh", energy > 0 ? energy / 1e9 : null);
        put(data, "light_lux", light);
        put(data, "pressure_hpa", pressure);
        put(data, "accel_ms2", accel);
        put(data, "gyro_rads", gyroscope);
        put(data, "magnetic_ut", magnetometer);
        put(data, "proximity_cm", proximity);
        put(data, "ambient_c", ambient);
        put(data, "humidity_pct", humidity);
        try {
            long rx = TrafficStats.getTotalRxBytes();
            long tx = TrafficStats.getTotalTxBytes();
            put(data, "rx_kbs", Telemetry.rate(rx, lastRx, now - lastNetAt));
            put(data, "tx_kbs", Telemetry.rate(tx, lastTx, now - lastNetAt));
            lastRx = rx; lastTx = tx; lastNetAt = now;
        } catch (RuntimeException ignored) {}
        Integer thermal = null;
        Double refresh = null;
        if (Build.VERSION.SDK_INT >= 29) {
            try { thermal = app.getSystemService(PowerManager.class).getCurrentThermalStatus(); }
            catch (RuntimeException ignored) {}
        }
        try {
            Display screen = app.getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
            if (screen != null && screen.getRefreshRate() > 0) refresh = (double) screen.getRefreshRate();
        } catch (RuntimeException ignored) {}
        put(data, "thermal_status", thermal);
        put(data, "refresh_hz", refresh);
        try {
            ActivityManager.MemoryInfo mem = new ActivityManager.MemoryInfo();
            app.getSystemService(ActivityManager.class).getMemoryInfo(mem);
            put(data, "available_mb", mem.availMem / 1048576.0);
            put(data, "total_mb", mem.totalMem / 1048576.0);
        } catch (RuntimeException ignored) {}
        return data;
    }

    static void put(JSONObject data, String key, Object value) {
        try { data.put(key, value == null ? JSONObject.NULL : value); }
        catch (JSONException ignored) {}
    }

    /** Publish a reachable WLAN/Ethernet address only. Never bind the cellular interface. */
    static String address(Context context) {
        try {
            ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
            for (Network network : manager.getAllNetworks()) {
                NetworkCapabilities caps = manager.getNetworkCapabilities(network);
                if (caps == null || !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
                    || (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                        && !caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))) continue;
                LinkProperties links = manager.getLinkProperties(network);
                if (links == null) continue;
                for (LinkAddress link : links.getLinkAddresses()) {
                    InetAddress ip = link.getAddress();
                    if (ip instanceof Inet4Address && ip.isSiteLocalAddress()) return ip.getHostAddress();
                }
            }
        } catch (RuntimeException ignored) {}
        return "";
    }
}
