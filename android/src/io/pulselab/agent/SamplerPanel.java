package io.pulselab.agent;

import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import org.json.JSONObject;

import static io.pulselab.agent.MainActivity.*;

/** Explicit actions for desktop previews, wireless pairing and the local collector. */
final class SamplerPanel {
    final SelfPanel pairing;
    private final MainActivity page;
    private final SharedPreferences prefs;
    private final LinearLayout section;
    private final TextView status, pause, setup;
    private final Switch allowed;
    private final Runnable changed;

    SamplerPanel(MainActivity page, LinearLayout parent, ScrollView scroll, SharedPreferences prefs,
                 TextView setup, Runnable changed) {
        this.page = page;
        this.prefs = prefs;
        this.changed = changed;
        this.setup = setup;
        section = page.panel();
        page.add(parent, section, 12);
        LinearLayout controls = page.row();
        controls.addView(page.label("跨应用帧率与占用", 16, FG, true), page.flex());
        allowed = new Switch(page);
        allowed.setMinHeight(page.dp(48));
        allowed.setText("允许  ");
        allowed.setTextColor(FG);
        allowed.setChecked(prefs.getBoolean(AgentService.LOCAL_ENABLED, true));
        allowed.setOnClickListener(v -> toggleLocal());
        controls.addView(allowed);
        page.add(section, controls, 0);
        status = page.label("", 13, GREEN, false);
        page.add(section, status, 4);
        pause = page.action("");
        page.style(pause, DARK, GREEN);
        pause.setOnClickListener(v -> {
            AgentService active = AgentService.current;
            if (active != null) active.togglePause();
            changed.run();
        });
        page.add(section, pause, 8);
        pairing = new SelfPanel(page, section);
        if (Build.VERSION.SDK_INT < 30) page.add(section, page.label(
                "请在电脑上授权 USB 调试，连接 PulseLab 工作台并选择本机。", 13, FG, false), 8);
        setup.setOnClickListener(v -> openSetup(scroll));
        TextView motion = page.action("打开 30 / 60 FPS 动画自测");
        page.style(motion, TINT, GREEN);
        motion.setOnClickListener(v -> page.startActivity(new Intent(page, MotionActivity.class)));
        page.add(section, motion, 10);
    }

    private void toggleLocal() {
        boolean enable = allowed.isChecked();
        if (!enable) pairing.cancelPairing();
        prefs.edit().putBoolean(AgentService.LOCAL_ENABLED, enable).apply();
        AgentService active = AgentService.current;
        if (active != null) active.refreshOverlay();
        else if (enable) page.beginMonitoring();
        changed.run();
    }

    private void openSetup(ScrollView scroll) {
        AgentService active = AgentService.current;
        if (active != null && active.isCameraMode()) return;
        if (active != null && active.localPaused() && !active.desktopHeld()) {
            active.togglePause();
            changed.run();
            return;
        }
        if (Build.VERSION.SDK_INT >= 30 && allowed.isChecked()) {
            pairing.expand();
            if (SelfActivation.paired(page) && (active == null ||
                    !active.localRunning() && !active.isOnline() && !active.desktopHeld())) {
                pairing.reconnect();
            }
        }
        section.post(() -> scroll.smoothScrollTo(0, Math.max(0, section.getTop() - page.dp(12))));
    }

    void update(AgentService service, JSONObject data, boolean camera) {
        section.setVisibility(camera ? View.GONE : View.VISIBLE);
        pairing.refresh(camera);
        boolean allow = prefs.getBoolean(AgentService.LOCAL_ENABLED, true);
        boolean paired = SelfActivation.paired(page);
        boolean paused = service != null && service.localPaused() && !service.desktopHeld();
        boolean connected = data.optBoolean("local_connected");
        boolean desktop = service != null && (service.isOnline() || service.desktopHeld());
        if (allowed.isChecked() != allow) allowed.setChecked(allow);
        pause.setVisibility(allow && service != null && (paused || connected)
                && !service.desktopHeld() ? View.VISIBLE : View.GONE);
        renderText(pause, paused ? "恢复跨应用采集" : "暂停跨应用采集 · 保留连接");
        String text;
        if (!allow) text = "本机采集已关闭，可使用电脑回传";
        else if (paused) text = "已暂停，继续采集时将复用连接";
        else if (service != null) text = data.optString("local_message", "等待本机通道");
        else if (paired) text = "已配对 · 开启后台监测后可连接";
        else text = "使用系统调试授权读取前台应用的呈现帧率";
        String pkg = data.optString("preview_package", "");
        if (!pkg.isEmpty()) text += "  ·  " + pkg;
        renderText(status, text);
        status.setTextColor(connected && !paused ? GREEN : MUTED);
        setup.setVisibility(!camera && data.isNull("fps") ? View.VISIBLE : View.GONE);
        String title;
        if (paused) title = "恢复跨应用采集";
        else if (desktop || connected || !allow) title = "查看帧率采集设置";
        else if (Build.VERSION.SDK_INT < 30) title = "通过电脑连接 ADB 获取 FPS";
        else title = paired ? "连接本机采样器" : "设置跨应用 FPS";
        renderText(setup, title);
    }
}
