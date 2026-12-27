package io.pulselab.agent;

import android.app.KeyguardManager;
import android.app.Service;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import java.io.FileDescriptor;
import java.io.PrintWriter;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONObject;

public final class AgentService extends Service implements Wire.Endpoint {
    static volatile AgentService current;
    static final String LOCAL_ENABLED = "allow_local_sampler";
    static final String STOPPED = "explicit_stop";
    static final String STOP_VERSION = "stop_version";
    static long stopVersion(android.content.Context c) {
        return c.getSharedPreferences(Readout.PREFS, MODE_PRIVATE).getLong(STOP_VERSION,0L);
    }
    private volatile boolean paused;
    private static volatile boolean motionPage;
    private static final String STOP = "io.pulselab.agent.STOP";
    private static final String SUCCESS = "{\"ok\":true}";
    private static final String DENIED = "{\"ok\":false,\"error\":\"请在监视手机前台允许本次拍摄\"}";
    private final Handler main = new Handler(Looper.getMainLooper());
    private final HandlerThread thread = new HandlerThread("PulseLab sensors");
    private Handler worker;
    private volatile boolean alive;
    private Sensors sensors;
    private Overlay overlay;
    private SharedPreferences preferences;
    private PowerManager power;
    private KeyguardManager keyguard;
    private SamplerChannel channel;
    private volatile Wire session;
    private volatile long lastRequest;
    private volatile String transport = "";
    private volatile LiveReadings live;
    private final Object desktopLock = new Object();
    private volatile long heldUntil;
    private volatile boolean cameraMode;
    private boolean cameraAuthorized;
    private long authorizedAt;
    volatile OpticalCamera camera;
    private volatile JSONObject local = new JSONObject();
    final PowerTrace.History powerHistory = new PowerTrace.History();

    @Override public void onCreate() {
        super.onCreate();
        preferences = getSharedPreferences(Readout.PREFS, MODE_PRIVATE);
        MonitorNotice.display(this, true);
        alive = true;
        thread.start();
        worker = new Handler(thread.getLooper());
        sensors = new Sensors(this, worker);
        overlay = new Overlay(this);
        power = getSystemService(PowerManager.class);
        keyguard = getSystemService(KeyguardManager.class);
        channel = new SamplerChannel(this);
        current = this;
        main.post(refresh);
        worker.post(collect);
    }

    void stopMonitoring() {
        if (!alive) return;
        preferences.edit().putBoolean(STOPPED,true).putLong(STOP_VERSION,stopVersion(this)+1).apply();
        stopSelf();
    }

    void setOverlayVisible(boolean enabled) {
        if (!alive || cameraMode || preferences.getBoolean(STOPPED, false)) return;
        if (enabled && (!Settings.canDrawOverlays(this) || !Readout.hasSelected(preferences))) return;
        preferences.edit().putBoolean(OverlayPolicy.SHOW, enabled).apply();
        refreshOverlay();
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && STOP.equals(intent.getAction())) {
            stopMonitoring();
            return START_NOT_STICKY;
        }
        preferences.edit().putBoolean(STOPPED,false).apply();
        String token = intent == null ? null : intent.getStringExtra("token");
        if (token != null && token.matches("[0-9a-f]{64}")) {
            intent.removeExtra("token");
            Wire previous = session;
            session = null;
            if (previous != null) previous.close();
            releaseCamera();
            cameraMode = "camera".equals(intent.getStringExtra("role"));
            lastRequest = 0;
            clearDesktop();
            session = new Wire(token, this);
            refreshOverlay();
            worker.removeCallbacks(collect);
            worker.post(collect);
        }
        return START_NOT_STICKY;
    }

    private final Runnable collect = new Runnable() {
        @Override public void run() {
            if (!alive) return;
            long start = SystemClock.elapsedRealtime();
            Wire wire = session;
            JSONObject data = sensors.read(!isOnline() && !desktopHeld() && (!channel.connected() || paused)
                    && !cameraMode && !WhiteActivity.isShowing());
            if (wire != null) wire.listen(cameraMode ? "" : Sensors.address(AgentService.this));
            Sensors.put(data, "ip", wire == null ? "" : wire.ip);
            Sensors.put(data, "role", cameraMode ? "camera" : "monitor");
            Sensors.put(data, "protocol", 1);
            if (wire == session) {
                powerHistory.add(data);
                local = data;
            }
            if (alive) {
                worker.removeCallbacks(this);
                worker.postDelayed(this, Math.max(100, 1000 - (SystemClock.elapsedRealtime() - start)));
            }
        }
    };
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            if (!alive) return;
            if (cameraAuthorized && SystemClock.elapsedRealtime() - Math.max(authorizedAt, lastRequest) > 12000)
                releaseCamera();
            drawOverlay();
            SelfActivation.tick(AgentService.this);
            main.postDelayed(this, cameraMode ? 1000 : Readout.interval(preferences));
        }
    };

    private void drawOverlay() {
        if (!alive) return;
        if (cameraMode || SelfPanel.floating() || !preferences.getBoolean(OverlayPolicy.SHOW, false)) {
            overlay.hide();
        } else {
            overlay.refresh(snapshot());
        }
    }

    // Deliver the new display packet promptly instead of waiting a second full poll.
    // A draw must never signal a new poll or modify the desktop lease.
    private final AtomicBoolean drawPending = new AtomicBoolean();
    private volatile Runnable readoutChanged;

    void subscribe(Runnable listener) { readoutChanged = listener; }
    void unsubscribe(Runnable listener) {
        if (readoutChanged == listener) readoutChanged = null;
    }

    void sampleReady() {
        if (alive && (overlay.showing() || readoutChanged != null) && drawPending.compareAndSet(false, true)) {
            main.post(() -> {
                drawPending.set(false);
                if (!alive) return;
                Runnable listener = readoutChanged;
                if (listener != null) listener.run();
                if (overlay.showing()) drawOverlay();
            });
        }
    }

    @Override public String handle(Wire source, String path, boolean usb) {
        if (!alive || source == null || source != session) return DENIED;
        // Wire verifies the signed request before dispatch. Activation is never
        // exposed on its LAN listener or as part of a regular sensor snapshot.
        if (path.equals("/local/activate")) {
            if (!usb || cameraMode || !localEnabled() || !channel.capable())
                return "{\"ok\":false,\"error\":\"激活需通过已配对的 ADB 隧道\"}";
            return channel.activation();
        }
        lastRequest = SystemClock.elapsedRealtime();
        transport = usb ? "ADB 隧道" : "局域网";
        if (path.equals("/sample") || path.startsWith("/sample?")) {
            if (path.startsWith("/sample?") && !cameraMode && !WhiteActivity.isShowing())
                desktopPacket(source, path.substring(8));
            JSONObject response = snapshot();
            if (!response.has("elapsed_ms"))
                return "{\"ok\":false,\"error\":\"传感器初始化中\"}";
            return response.toString();
        }
        if (!usb || !cameraMode) return "{\"ok\":false,\"error\":\"相机仅限 USB 监视设备\"}";
        if (path.equals("/frame")) {
            OpticalCamera c = camera;
            if (c == null || c.closed) return DENIED;
            return c.frames.drain();
        }
        if (!path.equals("/camera/start") && !path.equals("/camera/stop"))
            return "{\"ok\":false,\"error\":\"未知请求\"}";
        CountDownLatch done = new CountDownLatch(1);
        AtomicReference<String> result = new AtomicReference<>(DENIED);
        AtomicBoolean valid = new AtomicBoolean(true);
        main.post(() -> {
            try {
                if (!alive || source != session || !valid.get()) return;
                if (path.equals("/camera/stop")) {
                    stopCamera();
                    result.set(SUCCESS);
                } else if (cameraAuthorized) {
                    if (camera != null && camera.closed) return;
                    startCamera();
                    result.set(SUCCESS);
                }
            } finally { done.countDown(); }
        });
        try { done.await(1200, TimeUnit.MILLISECONDS); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        valid.set(false);
        return result.get();
    }

    boolean isCameraMode() { return cameraMode; }
    boolean isAuthorized() { return cameraAuthorized; }
    boolean isOnline() {
        return lastRequest > 0 && SystemClock.elapsedRealtime() - lastRequest < 8000;
    }
    String connection() {
        Wire wire = session;
        if (wire == null) return "本机监测中";
        if (isOnline()) return transport + " 已连接";
        if (!wire.error.isEmpty()) return wire.error;
        return wire.online ? "已配对 · 等待电脑请求" : "正在建立连接";
    }
    String details() {
        Wire wire = session;
        if (wire == null) return localRunning() ? "本地采样器已连接 · 手机独立运行" : SelfActivation.message(this);
        String ip = wire.ip.isEmpty() ? "仅 USB" : "局域网 " + wire.ip;
        return (cameraMode ? "监视设备" : "测试设备") + "   /   " + ip;
    }
    Object cameraSession() { return cameraMode ? session : null; }
    void authorizeCamera(Object pairing) {
        if (!cameraMode || session == null || pairing != session) return;
        authorizedAt = SystemClock.elapsedRealtime();
        cameraAuthorized = true;
        startCamera();
    }
    private void startCamera() {
        if (cameraAuthorized && (camera == null || camera.closed)) camera = new OpticalCamera(this);
    }
    private void stopCamera() {
        if (camera != null) camera.close();
        camera = null;
    }
    void releaseCamera() {
        cameraAuthorized = false;
        stopCamera();
    }
    static void motionVisible(boolean visible) {
        motionPage = visible;
        AgentService service = current;
        if (service != null) service.previewChanged();
    }

    boolean localEnabled() { return preferences.getBoolean(LOCAL_ENABLED, true); }
    boolean localRunning() { return channel.connected(); }
    String localTicket() { return channel.activation(); }
    void endLocal() { channel.endLocal(); }
    int previewMs() { return Readout.interval(preferences); }

    // A timed desktop session owns the presentation counters. A plain status
    // query must neither extend this interval nor replace its measurements.
    private static int holdMs(String query) {
        for (String item : query.split("&")) {
            if (!item.startsWith("hold=")) continue;
            String value = item.substring(5);
            if (!value.matches("[0-9]{1,4}")) return -1;
            int ms = Integer.parseInt(value);
            return ms == 0 || (ms >= 1500 && ms <= 7000) ? ms : -1;
        }
        return -1;
    }

    private void clearDesktop() {
        synchronized (desktopLock) {
            main.removeCallbacks(expireHold);
            live = null;
            heldUntil = 0;
        }
    }

    private final Runnable expireHold = new Runnable() {
        @Override public void run() {
            synchronized (desktopLock) {
                if (!alive || heldUntil == 0) return;
                long remaining = heldUntil - SystemClock.elapsedRealtime();
                if (remaining > 0) {
                    main.removeCallbacks(this);
                    main.postDelayed(this, remaining);
                    return;
                }
                live = null;
                heldUntil = 0;
            }
            channel.changed();
            sampleReady();
        }
    };

    private void desktopPacket(Wire source, String query) {
        int hold = holdMs(query);
        boolean wake;
        synchronized (desktopLock) {
            if (!alive || source != session || cameraMode || WhiteActivity.isShowing()) return;
            if (paused && hold < 0) return; // Explicit timed desktop recording remains independent.
            long now = SystemClock.elapsedRealtime();
            boolean held = heldUntil > now;
            if (hold < 0 && held) return;
            wake = hold == 0 || (hold > 0 && !held) || (hold < 0 && heldUntil != 0);
            main.removeCallbacks(expireHold);
            heldUntil = hold > 0 ? now + hold : 0;
            live = hold == 0 ? null : new LiveReadings(source, query, now);
            if (hold > 0) main.postDelayed(expireHold, hold);
        }
        if (wake) channel.changed();
        sampleReady();
    }

    boolean desktopHeld() { return heldUntil > SystemClock.elapsedRealtime(); }
    boolean localDemand() { return !paused && !desktopHeld() && wantsPreview(); }
    boolean localPaused() { return paused; }
    void togglePause() {
        synchronized (desktopLock) {
            if (!localEnabled() || cameraMode || desktopHeld()) return;
            paused = !paused;
            live = null;
        }
        refreshOverlay();
    }

    boolean wantsPreview() {
        if (!alive || paused || cameraMode || WhiteActivity.isShowing()
                || SelfPanel.floating() || !(MainActivity.isShowing() || motionPage || overlay.showing())) return false;
        return unlocked();
    }

    boolean unlocked() {
        try {
            return power != null && power.isInteractive() && keyguard != null && !keyguard.isKeyguardLocked();
        } catch (RuntimeException unavailable) {
            return false;
        }
    }

    void previewChanged() {
        if (alive) channel.changed();
    }

    JSONObject snapshot() {
        boolean preview = wantsPreview();
        boolean enabled = localEnabled();
        boolean held;
        LiveReadings desktop;
        long now;
        synchronized (desktopLock) {
            now = SystemClock.elapsedRealtime();
            held = heldUntil > now;
            // Handler time pauses in deep sleep; reject expired packets even
            // before the main thread's release callback has had time to run.
            desktop = (paused || heldUntil != 0) && !held ? null : live;
        }
        JSONObject data = LiveReadings.snapshot(local, desktop, isOnline() || held ? session : null,
                preview && enabled && !held && !paused ? channel.reading() : null, now);
        Sensors.put(data, "wants_preview", preview);
        Sensors.put(data, "preview_ms", previewMs());
        Sensors.put(data, "local_enabled", enabled);
        Sensors.put(data, "local_paused", paused);
        Sensors.put(data, "local_capable", channel.capable());
        Sensors.put(data, "local_connected", enabled && channel.connected());
        Sensors.put(data, "local_empty", preview && enabled && !held && channel.empty());
        Sensors.put(data, "desktop_held", held);
        String message = channel.message();
        if (data.optBoolean("gpu_cached")) message += " · ≈ 为两秒内沿用的 GPU 读数";
        Sensors.put(data, "local_message", message);
        return data;
    }

    void refreshOverlay() {
        if (!alive) return;
        if (!localEnabled()) paused = false;
        if (WhiteActivity.isShowing()) clearDesktop();
        main.removeCallbacks(refresh);
        refresh.run();
        channel.changed();
        MonitorNotice.display(this, false);
    }

    private static String number(JSONObject data, String key) {
        return data.isNull(key) ? "NA" : data.optString(key, "NA");
    }

    @Override protected void dump(FileDescriptor fd, PrintWriter writer, String[] args) {
        super.dump(fd, writer, args);
        JSONObject data = snapshot();
        writer.println("PULSESTATS fps=" + number(data, "fps") + " cpu=" + number(data, "cpu")
                + " age=" + data.optLong("preview_age_ms", -1)
                + " refresh=" + data.optInt("preview_ms", 1000)
                + " gpu=" + number(data, "gpu")
                + " wants_preview=" + (data.optBoolean("wants_preview") ? 1 : 0)
                + " overlay=" + (overlay.showing() ? 1 : 0)
                + " opacity=" + OverlayPolicy.opacity(preferences.getInt(OverlayPolicy.OPACITY, OverlayPolicy.DEFAULT_OPACITY))
                + " compact=" + (preferences.getBoolean(OverlayPolicy.COMPACT, false) ? 1 : 0)
                + " source=" + data.optString("preview_source", "none")
                + " local=" + (data.optBoolean("local_connected") ? 1 : 0)
                + " pkg=" + data.optString("local_package", "")
                + " layer=" + (data.optBoolean("layer_ok") ? 1 : 0)
                + " wire=" + (session != null ? 1 : 0)
                + " online=" + (isOnline() ? 1 : 0)
                + " capable=" + (channel.capable() ? 1 : 0)
                + " enabled=" + (localEnabled() ? 1 : 0)
                + " ft=" + number(data, "ft")
                + " low=" + number(data, "low")
                + " appcpu=" + number(data, "appcpu")
                + " pss=" + number(data, "pss")
                + " brightness=" + number(data, "brightness")
                + " hz=" + number(data, "refresh_hz")
                + " power=" + number(data, "power_w")
                + " held=" + (data.optBoolean("desktop_held") ? 1 : 0)
                + " empty=" + (data.optBoolean("local_empty") ? 1 : 0)
                + " gpu_age_ms=" + number(data, "gpu_age_ms")
                + " seq=" + channel.sequence()
                + " sf=" + data.optString("sf_state","")
                + " clock=" + number(data, "cpu_mhz")
                + " paused=" + (paused ? 1 : 0)
                + " pairedSelf=" + (SelfActivation.paired(this) ? 1 : 0)
                + " self=" + SelfActivation.diagnostic()
                + " status=" + channel.message());
    }

    @Override public void onDestroy() {
        alive = false;
        readoutChanged = null;
        SelfActivation.stop(this);
        current = null;
        clearDesktop();
        channel.close();
        main.removeCallbacksAndMessages(null);
        worker.removeCallbacksAndMessages(null);
        releaseCamera();
        Wire wire = session;
        session = null;
        if (wire != null) wire.close();
        sensors.stop();
        thread.quitSafely();
        overlay.hide();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
