package io.pulselab.agent;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;
import java.util.Locale;
import org.json.JSONObject;

public final class MainActivity extends Activity {
    private static volatile int visibleCount;
    static boolean isShowing() { return visibleCount > 0; }
    static final int FG = 0xfff1f5f9, MUTED = 0xffa1b1c3, GREEN = 0xff54e2bc,
        CARD = 0xff161e28, DARK = 0xff0c1016, TINT = 0xff112c2b, WARN = 0xffffbb7b;
    private static final int CAMERA = 40, NOTIFY = 41;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private DirectMonitor direct;
    private long overlayStopVersion;
    private TextView pauseSampler;
    private SharedPreferences prefs;
    private LinearLayout page, cameraPanel, powerPanel;
    private ScrollView scroll;
    private TextView state, connection, monitorButton, cameraButton, camStatus, watts, explanation, notifyButton;
    private TextView performanceTitle, performanceStatus, intervalButton, displayButton, samplerStatus;
    private Switch localSampler;
    private SelfPanel self;
    private WindowCadence cadence;
    private Switch overlay;
    private ImageView preview;
    private PowerTrace trace;
    private final TextView[] cells = new TextView[Readout.ALL.length];
    private final TextView[] headings = new TextView[Readout.ALL.length];
    private final LinearLayout[] tiles = new LinearLayout[Readout.ALL.length];
    private final LinearLayout[] rows = new LinearLayout[(Readout.ALL.length + 1) / 2];
    private int cardMode = -1;
    private final int[] pixels = new int[Frames.WIDTH * Frames.HEIGHT];
    private Frames.Frame drawn;
    private Object pendingPair;
    private boolean resumed, granted, awaitingOverlay;
    private long lastUpdate;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences(Readout.PREFS, MODE_PRIVATE);
        cadence = new WindowCadence(this, prefs);
        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(DARK);
        page = column();
        page.setPadding(dp(18), dp(16), dp(18), dp(32));
        scroll.addView(page, new ScrollView.LayoutParams(-1, -2));
        setContentView(scroll);
        direct = new DirectMonitor(getApplicationContext(), getWindow(), () -> {
            if (resumed) refreshDisplay();
        });

        LinearLayout brand = row();
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.ic_pulse);
        brand.addView(logo, new LinearLayout.LayoutParams(dp(36), dp(36)));
        TextView heading = label("  PulseLab", 23, FG, true);
        brand.addView(heading, flex());
        state = label("", 12, GREEN, true);
        state.setBackground(round(TINT, 16, 0));
        state.setPadding(dp(10), dp(6), dp(10), dp(6));
        brand.addView(state);
        add(page, brand, 0);
        TextView device = label(Build.MANUFACTURER + "  " + Build.MODEL + "   /   Android " +
            Build.VERSION.RELEASE, 15, FG, true);
        add(page, device, 20);
        connection = label("", 13, MUTED, false);
        add(page, connection, 5);
        monitorButton = action("");
        monitorButton.setOnClickListener(v -> {
            if (AgentService.current == null) {
                startForegroundService(new Intent(this, AgentService.class));
                requestNotifications();
            } else {
                prefs.edit().putBoolean(AgentService.STOPPED,true)
                        .putLong(AgentService.STOP_VERSION, AgentService.stopVersion(this) + 1).apply();
                self.cancelPairing();
                stopService(new Intent(this, AgentService.class));
            }
            ui.postDelayed(this::refreshDisplay, 100);
        });
        add(page, monitorButton, 14);
        notifyButton = action("开启通知，允许从通知栏结束监测");
        style(notifyButton, CARD, MUTED);
        notifyButton.setOnClickListener(v -> requestNotifications());
        add(page, notifyButton, 8);

        cameraPanel = panel();
        add(page, cameraPanel, 16);
        add(cameraPanel, label("光学复核", 19, FG, true), 0);
        add(cameraPanel, label("对准测试屏并固定机位。授权后，电脑可通过 USB 启停后置相机并读取 64 × 36 灰度帧。切到后台将撤销授权。", 13, MUTED, false), 8);
        preview = new ImageView(this);
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        preview.setBackground(round(0xff080c10, 10, 0));
        preview.setContentDescription("后置相机灰度取景");
        LinearLayout.LayoutParams lens = new LinearLayout.LayoutParams(-1, dp(194));
        lens.topMargin = dp(12);
        cameraPanel.addView(preview, lens);
        camStatus = label("", 13, GREEN, false);
        add(cameraPanel, camStatus, 10);
        cameraButton = action("");
        add(cameraPanel, cameraButton, 12);
        cameraButton.setOnClickListener(v -> cameraClick());

        LinearLayout settings = row();
        performanceTitle = label("本机读数", 19, FG, true);
        settings.addView(performanceTitle, flex());
        overlay = new Switch(this);
        overlay.setText("切出显示浮窗  ");
        overlay.setTextColor(FG);
        overlay.setMinHeight(dp(48));
        overlay.setOnClickListener(v -> toggleOverlay());
        settings.addView(overlay);
        add(page, settings, 14);
        performanceStatus = label("", 13, MUTED, false);
        add(page, performanceStatus, 0);
        addReadouts(0, 4);

        LinearLayout options = row();
        intervalButton = action("");
        displayButton = action("");
        style(intervalButton, CARD, GREEN);
        style(displayButton, CARD, GREEN);
        options.addView(intervalButton, flex());
        LinearLayout.LayoutParams second = flex();
        second.leftMargin = dp(9);
        options.addView(displayButton, second);
        intervalButton.setOnClickListener(v -> chooseInterval());
        displayButton.setOnClickListener(v -> cadence.choose(this::updateOptions));
        add(page, options, 10);
        add(page, label("读数间隔控制本页和浮窗。屏幕 Hz 仅请求本页刷新率，切走即释放，实际值由系统决定。", 12, MUTED, false), 8);

        LinearLayout sampler = panel();
        add(page, sampler, 12);
        LinearLayout control = row();
        control.addView(label("跨应用帧率与占用", 16, FG, true), flex());
        localSampler = new Switch(this);
        localSampler.setMinHeight(dp(44));
        localSampler.setText("允许  ");
        localSampler.setTextColor(FG);
        localSampler.setChecked(prefs.getBoolean(AgentService.LOCAL_ENABLED, true));
        localSampler.setOnClickListener(v -> {
            boolean allow = localSampler.isChecked();
            if (!allow) self.cancelPairing();
            prefs.edit().putBoolean(AgentService.LOCAL_ENABLED, allow).apply();
            AgentService active = AgentService.current;
            if (active != null) active.refreshOverlay();
            else if (allow) startForegroundService(new Intent(this, AgentService.class));
            refreshDisplay();
        });
        control.addView(localSampler);
        add(sampler, control, 0);
        samplerStatus = label("", 13, GREEN, false);
        add(sampler, samplerStatus, 4);
        pauseSampler = action("");
        style(pauseSampler, DARK, GREEN);
        pauseSampler.setOnClickListener(v -> {
            AgentService active = AgentService.current;
            if (active != null) active.togglePause();
            refreshDisplay();
        });
        add(sampler, pauseSampler, 8);
        self = new SelfPanel(this, sampler);
        TextView motion = action("打开 30 / 60 FPS 动画自测");
        style(motion, TINT, GREEN);
        motion.setOnClickListener(v -> {
            try {
                startActivity(new Intent().setClassName(this, "io.pulselab.agent.MotionActivity"));
            } catch (RuntimeException unavailable) {
                message("未找到自测页面，请更新配套 APK");
            }
        });
        add(sampler, motion, 10);

        powerPanel = panel();
        add(page, powerPanel, 16);
        LinearLayout title = row();
        title.addView(label("电池侧放电功率", 15, FG, true), flex());
        title.addView(label("最近 60 秒", 12, MUTED, false));
        add(powerPanel, title, 0);
        watts = label("—  W", 37, GREEN, true);
        add(powerPanel, watts, 7);
        trace = new PowerTrace(this);
        powerPanel.addView(trace, new LinearLayout.LayoutParams(-1, dp(72)));
        explanation = label("", 13, MUTED, false);
        add(powerPanel, explanation, 8);

        add(page, label("更多读数", 19, FG, true), 16);
        add(page, label("点选任一读数卡片即可添加到悬浮窗，再点可移除。按住浮窗可拖动。", 13, MUTED, false), 5);
        addReadouts(4, cells.length);
        add(page, label("“—” 表示尚未采到有效数据。满充容量仅从可读的电量计节点获取。电流负值表示放电，合加速度含重力。", 12, MUTED, false), 16);
        add(page, label("含 spake2-android 2.2.1 © 2021 Muntashir Al-Islam，LGPLv3。许可、源码和重新链接说明见发行包 licenses/android/NOTICE.md。", 11, MUTED, false), 12);
    }

    private void addReadouts(int first, int end) {
        for (int i = first; i < end; i += 2) {
            LinearLayout pair = row();
            rows[i / 2] = pair;
            pair.setBaselineAligned(false);
            for (int j = i; j < i + 2 && j < end; j++) {
                final int index = j;
                final Readout reading = Readout.ALL[j];
                LinearLayout cell = column();
                cell.setPadding(dp(13), dp(11), dp(13), dp(11));
                headings[j] = label("", 13, MUTED, false);
                cells[j] = label("—", 18, FG, true);
                add(cell, headings[j], 0);
                add(cell, cells[j], 3);
                cell.setOnClickListener(v -> {
                    prefs.edit().putBoolean(reading.key, !reading.selected(prefs)).apply();
                    styleTile(index);
                    if (!hasSelected()) {
                        prefs.edit().putBoolean("show", false).apply();
                        overlay.setChecked(false);
                    }
                    refreshOverlay();
                });
                tiles[j] = cell;
                styleTile(j);
            }
            add(page, pair, 9);
        }
    }

    // Change the order only when the source changes. Reuse the same cards,
    // preferences and listeners for the short list and the complete grid.
    private void pinReadouts(boolean advanced) {
        int mode = advanced ? 1 : 0;
        if (cardMode == mode) return;
        cardMode = mode;
        performanceTitle.setText(advanced ? "实时性能" : "本机读数");
        String[] priority = advanced ? new String[]{"fps","cpu","gpu","refresh_hz"} :
            new String[]{"cpu_mhz","refresh_hz","battery_c","power_w","battery_pct"};
        boolean[] pinned = new boolean[tiles.length];
        int position = 0;
        for (LinearLayout line : rows) line.removeAllViews();
        for (String key : priority) {
            if (position >= 4) break;
            for (int i = 0; i < tiles.length; i++) {
                if (Readout.ALL[i].key.equals(key)) {
                    place(i, position++);
                    pinned[i] = true;
                    break;
                }
            }
        }
        for (int i = 0; i < tiles.length; i++) if (!pinned[i]) place(i, position++);
    }

    private void place(int index, int position) {
        LinearLayout.LayoutParams slot = flex();
        if (position % 2 != 0) slot.leftMargin = dp(9);
        rows[position / 2].addView(tiles[index], slot);
    }

    private String intervalName(int ms) {
        return ms < 1000 ? ms + " ms" : (ms / 1000) + " 秒";
    }

    private void updateOptions() {
        intervalButton.setText("读数  " + intervalName(Readout.interval(prefs)));
        displayButton.setText("本页  " + cadence.label());
    }

    private void chooseInterval() {
        String[] items = new String[Readout.INTERVALS.length];
        int current = 0;
        for (int i = 0; i < items.length; i++) {
            int ms = Readout.INTERVALS[i];
            items[i] = intervalName(ms);
            if (Readout.interval(prefs) == ms) current = i;
        }
        new AlertDialog.Builder(this).setTitle("监测读数显示间隔")
            .setSingleChoiceItems(items, current, (dialog, which) -> {
                prefs.edit().putInt(Readout.PREVIEW_MS, Readout.INTERVALS[which]).apply();
                dialog.dismiss();
                updateOptions();
                refreshOverlay();
                refreshDisplay();
                ui.removeCallbacks(tick);
                if (resumed) ui.post(tick);
            }).setNegativeButton("取消", null).show();
    }

    private void styleTile(int index) {
        Readout metric = Readout.ALL[index];
        boolean selected = metric.selected(prefs);
        headings[index].setText((selected ? "✓  " : "") + metric.name);
        headings[index].setTextColor(selected ? GREEN : MUTED);
        tiles[index].setBackground(ripple(round(selected ? TINT : CARD, 12, selected ? 0xff286c60 : 0)));
        tiles[index].setSelected(selected);
    }
    private boolean hasSelected() {
        for (Readout reading : Readout.ALL) if (reading.selected(prefs)) return true;
        return false;
    }
    private void requestNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS))
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIFY);
    }
    private void toggleOverlay() {
        boolean wanted = overlay.isChecked();
        if (wanted && !hasSelected()) {
            overlay.setChecked(false);
            message("请先选择至少一项指标");
            return;
        }
        if (wanted && !Settings.canDrawOverlays(this)) {
            overlay.setChecked(false);
            awaitingOverlay = true;
            overlayStopVersion = AgentService.stopVersion(this);
            try {
                startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName())));
            } catch (RuntimeException unavailable) {
                awaitingOverlay = false;
                message("请在系统设置中允许 PulseLab 显示在其他应用上层");
            }
            return;
        }
        setOverlay(wanted);
    }
    private void setOverlay(boolean enabled) {
        prefs.edit().putBoolean("show", enabled).apply();
        overlay.setChecked(enabled);
        if (enabled && AgentService.current == null) startForegroundService(new Intent(this, AgentService.class));
        refreshOverlay();
    }
    private void refreshOverlay() {
        AgentService service = AgentService.current;
        if (service != null) service.refreshOverlay();
    }
    private void cameraClick() {
        AgentService service = AgentService.current;
        if (service == null || !service.isCameraMode()) return;
        if (service.isAuthorized() && (service.camera == null || !service.camera.closed)) {
            service.releaseCamera();
        } else if (granted(Manifest.permission.CAMERA)) {
            service.authorizeCamera(service.cameraSession());
        } else {
            pendingPair = service.cameraSession();
            requestPermissions(new String[] {Manifest.permission.CAMERA}, CAMERA);
        }
        refreshDisplay();
    }

    private boolean granted(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }
    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code == CAMERA) {
            granted = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
            if (!granted) {
                pendingPair = null;
                message("相机未授权。可在应用设置中允许相机权限。");
            }
            if (resumed) applyConsent();
        }
    }
    private void applyConsent() {
        if (!granted) return;
        AgentService service = AgentService.current;
        if (service != null && granted(Manifest.permission.CAMERA)) service.authorizeCamera(pendingPair);
        pendingPair = null;
        granted = false;
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        scroll.scrollTo(0, 0);
    }
    @Override protected void onResume() {
        super.onResume();
        ++visibleCount;
        resumed = true;
        // A cold launch can restore a previously active monitor after a reboot.
        // An explicit Stop always wins until the user presses Start again.
        if (AgentService.current==null && SelfActivation.paired(this) && SelfActivation.enabled(this)
                && !prefs.getBoolean(AgentService.STOPPED,false)) {
            try { startForegroundService(new Intent(this,AgentService.class)); }
            catch (RuntimeException unavailable) { message("请点开启后台监测恢复采集"); }
        }
        direct.resume();
        if (AgentService.current != null) AgentService.current.refreshOverlay();
        cadence.apply();
        updateOptions();
        if (awaitingOverlay) {
            awaitingOverlay = false;
            if (overlayStopVersion == AgentService.stopVersion(this)) setOverlay(Settings.canDrawOverlays(this));
        }
        self.onResume();
        applyConsent();
        refreshDisplay();
        ui.post(tick);
    }
    @Override protected void onPause() {
        resumed = false;
        direct.pause();
        --visibleCount;
        cadence.release();
        ui.removeCallbacksAndMessages(null);
        AgentService service = AgentService.current;
        if (service != null) {
            service.releaseCamera();
            service.refreshOverlay();
        }
        preview.setImageDrawable(null);
        drawn = null;
        super.onPause();
    }

    @Override protected void onStop() {
        self.onStop();
        super.onStop();
    }

    @Override protected void onDestroy() {
        self.destroy();
        super.onDestroy();
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (!resumed) return;
            AgentService service = AgentService.current;
            boolean cameraMode = service != null && service.isCameraMode();
            int interval = Readout.interval(prefs);
            long elapsed = android.os.SystemClock.elapsedRealtime() - lastUpdate;
            if (elapsed >= interval) {
                refreshDisplay();
                elapsed = 0;
            }
            OpticalCamera camera = cameraMode ? service.camera : null;
            if (camera != null && !camera.closed) showPreview(camera);
            else if (drawn != null) {
                preview.setImageDrawable(null);
                drawn = null;
            }
            ui.postDelayed(this, Math.max(1, Math.min(interval - elapsed, cameraMode ? 100 : interval)));
        }
    };

    private void showPreview(OpticalCamera camera) {
        Frames.Frame frame = camera.frames.latest();
        if (frame == null || frame == drawn) return;
        drawn = frame;
        for (int i = 0; i < pixels.length; i++) pixels[i] = 0xff000000 | (frame.data[i] & 255) * 0x010101;
        Bitmap raw = Bitmap.createBitmap(pixels, Frames.WIDTH, Frames.HEIGHT, Bitmap.Config.ARGB_8888);
        Matrix transform = new Matrix();
        int rotation = camera.rotation - 90 * getWindowManager().getDefaultDisplay().getRotation();
        transform.postRotate(rotation);
        preview.setImageBitmap(Bitmap.createBitmap(raw, 0, 0, Frames.WIDTH, Frames.HEIGHT, transform, true));
    }

    private void refreshDisplay() {
        if (!resumed) return;
        lastUpdate = android.os.SystemClock.elapsedRealtime();
        AgentService service = AgentService.current;
        boolean monitoring = service != null;
        direct.sync(monitoring);
        JSONObject data = monitoring ? service.snapshot() : direct.snapshot();
        boolean floating = monitoring && prefs.getBoolean("show", false) && Settings.canDrawOverlays(this);
        // Setting an unchanged Switch on some ROMs animates its thumb on every poll.
        if (overlay.isChecked() != floating) overlay.setChecked(floating);
        renderText(state, monitoring ? service.connection() : "前台监测");
        renderText(connection, monitoring && (service.isOnline() || service.isCameraMode()) ? service.details() :
                monitoring ? (service.localRunning() ? "手机独立采集 · 切出后可在浮窗查看" :
                "后台监测中 · 切出后继续采样") : "正在读取本机传感器 · 离开本页自动停止");
        String actionTitle = monitoring ? "停止后台监测并断开" : "开启后台监测";
        if (!actionTitle.contentEquals(monitorButton.getText())) {
            monitorButton.setText(actionTitle);
            style(monitorButton, monitoring ? CARD : GREEN, monitoring ? FG : DARK);
        }
        notifyButton.setVisibility(monitoring && Build.VERSION.SDK_INT >= 33 &&
            !granted(Manifest.permission.POST_NOTIFICATIONS) ? View.VISIBLE : View.GONE);
        boolean cameraMode = monitoring && service.isCameraMode();
        long age = data.optLong("preview_age_ms", -1);
        String source = data.optString("preview_source", "none");
        boolean received = !"none".equals(source) && age >= 0 && age < 7000;
        boolean advanced = received && (!data.isNull("fps") || !data.isNull("cpu") || !data.isNull("gpu"));
        pinReadouts(advanced);
        boolean allow = prefs.getBoolean(AgentService.LOCAL_ENABLED, true);
        if (localSampler.isChecked() != allow) localSampler.setChecked(allow);
        boolean paused = monitoring && service.localPaused();
        pauseSampler.setVisibility(allow && monitoring && (paused || service.localRunning())
                && !cameraMode && !service.desktopHeld() ? View.VISIBLE : View.GONE);
        renderText(pauseSampler, paused ? "继续采集跨应用性能" : "暂停跨应用采集 · 保留连接");
        String sampler = !allow ? "本地采集已停用" : paused ? "仅显示本机读数，恢复时优先复用连接" :
                !monitoring ? (SelfActivation.paired(this) ? "已配对 · 开启后台监测后可连接" :
                "读取其他应用的呈现帧率需要系统调试授权") : data.optString("local_message", "等待本机通道");
        String pkg = data.optString("local_package", "");
        if (allow && !pkg.isEmpty()) sampler += "  ·  " + pkg;
        renderText(samplerStatus, sampler);
        samplerStatus.setTextColor(data.optBoolean("local_connected") ? GREEN : MUTED);
        self.refresh(cameraMode);
        String status;
        if (cameraMode) status = "当前为监视相机，测试机数据请在电脑端查看";
        else if (!received) {
            Double rate = direct.pageRate();
            status = age >= 7000 ? "性能读数已过期，请检查采集和连接" :
                    rate == null ? "本机直读  /  屏幕刷新率以 Hz 显示" :
                    String.format(Locale.ROOT, "本页绘制  %.1f 次/秒  ·  仅 PulseLab 窗口", rate);
        }
        else {
            String fields = data.isNull("fps") ? "等待可用的呈现帧" :
                    data.isNull("gpu") ? "此轮未获取 GPU" : "前台画面";
            String provider = "local".equals(source) ? "本地采集" : "电脑回传";
            if (!data.optString("preview_extra", "").isEmpty()) provider += " + 补充";
            status = String.format(Locale.ROOT, "%s  ·  %.1f 秒前  ·  %s", provider, age / 1000.0, fields);
        }
        renderText(performanceStatus, status);
        performanceStatus.setTextColor(received ? GREEN : MUTED);
        cameraPanel.setVisibility(cameraMode ? View.VISIBLE : View.GONE);
        scroll.setKeepScreenOn(cameraMode);
        if (cameraMode) {
            OpticalCamera camera = service.camera;
            boolean authorized = service.isAuthorized();
            if (camera == null) {
                camStatus.setText(authorized ? "已暂停 · 电脑可重新开启" : "等待本机授权");
            } else {
                camStatus.setText(camera.closed ? camera.state : String.format(Locale.ROOT, "%s   ·   %.1f 帧/秒", camera.state, camera.frames.rate()));
            }
            boolean failed = camera != null && camera.closed;
            cameraButton.setText(failed ? "重新开启相机" : authorized ? "停止并撤销本次授权" : "允许本次拍摄");
            style(cameraButton, authorized && !failed ? 0xff392d26 : GREEN, authorized && !failed ? WARN : DARK);
        }
        double value = data.optDouble("power_w", Double.NaN);
        watts.setText(Double.isFinite(value) ? String.format(Locale.ROOT, "%.2f  W", value) : "—  W");
        trace.update(monitoring ? service.powerHistory : direct.history());
        boolean plugged = data.optBoolean("charging", false);
        renderText(explanation, plugged ? "已接外部电源，无法据此计算整机放电功率" :
            Double.isFinite(value) ? "由电池瞬时电流与端电压估算" : "需要可读的放电电流与电池电压");
        explanation.setTextColor(plugged ? WARN : MUTED);
        for (int i = 0; i < cells.length; ++i) {
            Readout readout = Readout.ALL[i];
            String key = readout.key;
            String text = readout.formatted(data) + " " + readout.unit;
            if (data.isNull(key)) {
                if ("refresh_hz".equals(key)) {
                    try {
                        float hz = getWindowManager().getDefaultDisplay().getRefreshRate();
                        if (Float.isFinite(hz) && hz > 0)
                            text = String.format(Locale.ROOT, "%.1f Hz", hz);
                    } catch (RuntimeException unavailable) {}
                } else if (!advanced && ("fps".equals(key) || "gpu".equals(key) || "cpu".equals(key)
                        || "ft".equals(key) || "low".equals(key) || "appcpu".equals(key) || "pss".equals(key))) {
                    boolean bound = data.optBoolean("local_connected") || SelfActivation.paired(this);
                    text = paused ? "已暂停" : bound ? (monitoring ? "暂未采到" : "后台已停") :
                            "cpu".equals(key) || "gpu".equals(key) ? "暂不可读" : "需调试授权";
                } else if ("power_w".equals(key) && plugged) {
                    text = "外接供电";
                } else if ("cpu_mhz".equals(key)) {
                    text = "暂不可读";
                }
            }
            if (!text.contentEquals(cells[i].getText())) cells[i].setText(text);
        }
    }

    @Override public void dump(String prefix, java.io.FileDescriptor fd, java.io.PrintWriter out, String[] args) {
        super.dump(prefix, fd, out, args);
        if (direct == null) return;
        JSONObject sample = direct.snapshot();
        out.print("PULSEDIRECT resumed=" + (resumed ? 1 : 0) + " service=" + (AgentService.current != null ? 1 : 0)
                + " paired=" + (SelfActivation.paired(this) ? 1 : 0) + " page_draws=" + direct.pageRate());
        for (String key : new String[]{"elapsed_ms","cpu_mhz","refresh_hz","power_w","battery_c","available_mb","cpu","gpu","fps"})
            out.print(" " + key + "=" + (sample.isNull(key) ? "NA" : sample.optString(key)));
        out.println();
    }

    static void renderText(TextView view, String value) {
        if (!value.contentEquals(view.getText())) view.setText(value);
    }
    int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }
    void message(String text) { Toast.makeText(this, text, Toast.LENGTH_LONG).show(); }
    LinearLayout column() {
        LinearLayout cell = new LinearLayout(this);
        cell.setOrientation(LinearLayout.VERTICAL);
        return cell;
    }
    LinearLayout row() {
        LinearLayout cell = new LinearLayout(this);
        cell.setOrientation(LinearLayout.HORIZONTAL);
        cell.setGravity(Gravity.CENTER_VERTICAL);
        return cell;
    }
    private LinearLayout panel() {
        LinearLayout cell = column();
        cell.setPadding(dp(16), dp(15), dp(16), dp(15));
        cell.setBackground(round(CARD, 16, 0xff202d3b));
        return cell;
    }
    void add(LinearLayout parent, View child, int gap) {
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, -2);
        layout.topMargin = dp(gap);
        parent.addView(child, layout);
    }
    LinearLayout.LayoutParams flex() { return new LinearLayout.LayoutParams(0, -2, 1); }
    GradientDrawable round(int color, int radius, int border) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setCornerRadius(dp(radius));
        drawable.setColor(color);
        if (border != 0) drawable.setStroke(dp(1), border);
        return drawable;
    }
    private RippleDrawable ripple(GradientDrawable base) {
        return new RippleDrawable(ColorStateList.valueOf(0x33ffffff), base, null);
    }
    TextView label(String text, int size, int color, boolean bold) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextColor(color);
        label.setTextSize(size);
        label.setLineSpacing(dp(2), 1);
        if (bold) label.setTypeface(Typeface.DEFAULT_BOLD);
        return label;
    }
    TextView action(String text) {
        TextView button = label(text, 15, FG, true);
        button.setGravity(Gravity.CENTER);
        button.setMinHeight(dp(48));
        button.setFocusable(true);
        return button;
    }
    void style(TextView button, int bg, int fg) {
        button.setBackground(ripple(round(bg, 12, 0)));
        button.setTextColor(fg);
    }
}
