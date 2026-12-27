package io.pulselab.agent;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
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
    private SharedPreferences prefs;
    private CameraPanel cameraPanel;
    private ScrollView scroll;
    private TextView state, connection, monitorButton, watts, explanation, notifyButton;
    private TextView performanceTitle, performanceStatus, intervalButton, displayButton;
    private SamplerPanel sampler;
    private SelfPanel self;
    private WindowCadence cadence;
    private OverlayControls overlay;
    private MetricGrid metrics;
    private PowerTrace trace;
    private Object pendingPair;
    private boolean resumed, granted, awaitingOverlay;
    private long lastUpdate;
    private final Runnable onReadoutChanged = this::refreshDisplay;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences(Readout.PREFS, MODE_PRIVATE);
        if (saved != null) {
            awaitingOverlay = saved.getBoolean("awaitingOverlay");
            overlayStopVersion = saved.getLong("overlayStopVersion");
        }
        cadence = new WindowCadence(this, prefs);
        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(DARK);
        LinearLayout page = column();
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
        TextView heading = label("  PulseLab", 22, FG, true);
        brand.addView(heading, flex());
        state = label("", 12, GREEN, true);
        state.setMaxWidth(dp(154));
        state.setBackground(round(TINT, 16, 0));
        state.setPadding(dp(10), dp(6), dp(10), dp(6));
        brand.addView(state);
        add(page, brand, 0);
        TextView device = label(Build.MANUFACTURER + "  " + Build.MODEL + "   /   Android " +
            Build.VERSION.RELEASE, 15, FG, true);
        add(page, device, 16);
        connection = label("", 13, MUTED, false);
        add(page, connection, 5);
        monitorButton = action("");
        monitorButton.setOnClickListener(v -> {
            if (AgentService.current == null) {
                beginMonitoring();
            } else {
                prefs.edit().putBoolean(AgentService.STOPPED,true)
                        .putLong(AgentService.STOP_VERSION, AgentService.stopVersion(this) + 1).apply();
                self.cancelPairing();
                stopService(new Intent(this, AgentService.class));
            }
            ui.postDelayed(this::refreshDisplay, 100);
        });
        add(page, monitorButton, 14);
        notifyButton = action("允许通知，随时恢复浮窗或结束监测");
        style(notifyButton, CARD, MUTED);
        notifyButton.setOnClickListener(v -> requestNotifications());
        add(page, notifyButton, 8);

        cameraPanel = new CameraPanel(this, page, this::cameraClick);

        performanceTitle = label("实时监测", 19, FG, true);
        add(page, performanceTitle, 19);
        performanceStatus = label("", 13, MUTED, false);
        add(page, performanceStatus, 4);
        metrics = new MetricGrid(this, prefs, this::selectionChanged);
        metrics.addRows(page, true);

        TextView setup = action("");
        style(setup, TINT, GREEN);
        add(page, setup, 9);
        overlay = new OverlayControls(this, page, prefs);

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

        sampler = new SamplerPanel(this, page, scroll, prefs, setup, this::refreshDisplay);
        self = sampler.pairing;

        LinearLayout powerPanel = panel();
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
        metrics.addRows(page, false);
        add(page, label("“—” 表示尚未采到有效数据。满充容量仅从可读的电量计节点获取。电流负值表示放电，合加速度含重力。", 12, MUTED, false), 16);
        add(page, label("含 spake2-android 2.2.1 © 2021 Muntashir Al-Islam，LGPLv3。许可、源码和重新链接说明见发行包 licenses/android/NOTICE.md。", 11, MUTED, false), 12);
    }

    private void selectionChanged() {
        if (!Readout.hasSelected(prefs)) {
            setOverlay(false);
            return;
        }
        refreshOverlay();
    }

    void beginMonitoring() {
        if (startMonitor()) requestNotifications();
    }

    private boolean startMonitor() {
        try {
            startForegroundService(new Intent(this, AgentService.class));
            return true;
        } catch (RuntimeException unavailable) {
            message("未能启动后台监测，请允许后台运行后重试");
            return false;
        }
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

    private void requestNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS))
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIFY);
    }
    void toggleOverlay(boolean wanted) {
        if (wanted && !Readout.hasSelected(prefs)) {
            overlay.checked(false);
            message("请先选择至少一项指标");
            return;
        }
        if (wanted && !Settings.canDrawOverlays(this)) {
            overlay.checked(false);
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
        if (enabled && AgentService.current == null && !startMonitor()) enabled = false;
        prefs.edit().putBoolean(OverlayPolicy.SHOW, enabled).apply();
        overlay.checked(enabled);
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
    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putBoolean("awaitingOverlay", awaitingOverlay);
        out.putLong("overlayStopVersion", overlayStopVersion);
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
            if (overlayStopVersion == AgentService.stopVersion(this)) {
                boolean permitted = Settings.canDrawOverlays(this);
                setOverlay(permitted);
                if (!permitted) message("浮窗权限未开启，仍可在监测页查看读数");
            }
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
            service.unsubscribe(onReadoutChanged);
            service.releaseCamera();
            service.refreshOverlay();
        }
        cameraPanel.clear();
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
            if (camera != null && !camera.closed) cameraPanel.draw(camera);
            else cameraPanel.clear();
            ui.postDelayed(this, Math.max(1, Math.min(interval - elapsed, cameraMode ? 100 : interval)));
        }
    };

    private void refreshDisplay() {
        if (!resumed) return;
        lastUpdate = android.os.SystemClock.elapsedRealtime();
        AgentService service = AgentService.current;
        boolean monitoring = service != null;
        if (monitoring) service.subscribe(onReadoutChanged);
        direct.sync(monitoring);
        JSONObject data = monitoring ? service.snapshot() : direct.snapshot();
        boolean floating = monitoring && prefs.getBoolean(OverlayPolicy.SHOW, false) && Settings.canDrawOverlays(this);
        boolean cameraMode = monitoring && service.isCameraMode();
        overlay.update(floating, cameraMode, Readout.FPS.formatted(data));
        renderText(state, monitoring ? service.connection() : "前台监测");
        renderText(connection, monitoring && (service.isOnline() || service.isCameraMode()) ? service.details() :
                monitoring ? (floating ? "切出后可在浮窗查看实时读数" : "后台监测中 · 浮窗已隐藏") :
                "正在读取本机传感器 · 离开本页自动停止");
        String actionTitle = monitoring ? "停止后台监测并断开" : "开启后台监测";
        if (!actionTitle.contentEquals(monitorButton.getText())) {
            monitorButton.setText(actionTitle);
            style(monitorButton, monitoring ? CARD : GREEN, monitoring ? FG : DARK);
        }
        notifyButton.setVisibility(monitoring && Build.VERSION.SDK_INT >= 33 &&
            !granted(Manifest.permission.POST_NOTIFICATIONS) ? View.VISIBLE : View.GONE);
        long age = data.optLong("preview_age_ms", -1);
        String source = data.optString("preview_source", "none");
        boolean received = !"none".equals(source) && age >= 0 && age < 7000;
        boolean advanced = !cameraMode && (received || data.optBoolean("local_connected") || data.optBoolean("desktop_held"));
        renderText(performanceTitle, received ? "实时性能" : "实时监测");
        boolean allow = prefs.getBoolean(AgentService.LOCAL_ENABLED, true);
        boolean paused = monitoring && service.localPaused();
        sampler.update(service, data, cameraMode);
        String frameStatus = Readout.frameState(data, paused, allow);
        metrics.update(data, advanced, paused, frameStatus);
        String status;
        if (cameraMode) status = "当前为监视相机，测试机数据请在电脑端查看";
        else if (paused && !service.desktopHeld()) status = "跨应用采集已暂停";
        else if (!received) {
            Double rate = direct.pageRate();
            status = age >= 7000 ? "性能读数已过期，请检查采集和连接" :
                    rate == null ? "本机直读  /  屏幕刷新率以 Hz 显示" :
                    String.format(Locale.ROOT, "本页绘制  %.1f 次/秒  ·  仅 PulseLab 窗口", rate);
        }
        else {
            String app = data.optString("preview_package", "");
            String fields = data.isNull("fps") ? frameStatus :
                    getPackageName().equals(app) ? "当前为 PulseLab" : "前台画面";
            String provider = "local".equals(source) ? "本地采集" : "电脑回传";
            if (!data.optString("preview_extra", "").isEmpty()) provider += " + 补充";
            status = String.format(Locale.ROOT, "%s  ·  %.1f 秒前  ·  %s", provider, age / 1000.0, fields);
        }
        renderText(performanceStatus, status);
        performanceStatus.setTextColor(!data.isNull("fps") ? GREEN : MUTED);
        scroll.setKeepScreenOn(cameraMode);
        cameraPanel.update(service, cameraMode);
        double value = data.optDouble("power_w", Double.NaN);
        watts.setText(Double.isFinite(value) ? String.format(Locale.ROOT, "%.2f  W", value) : "—  W");
        trace.update(monitoring ? service.powerHistory : direct.history());
        boolean plugged = data.optBoolean("charging", false);
        renderText(explanation, plugged ? "已接外部电源，无法据此计算整机放电功率" :
            Double.isFinite(value) ? "由电池瞬时电流与端电压估算" : "需要可读的放电电流与电池电压");
        explanation.setTextColor(plugged ? WARN : MUTED);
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
    LinearLayout panel() {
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
    RippleDrawable ripple(GradientDrawable base) {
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
