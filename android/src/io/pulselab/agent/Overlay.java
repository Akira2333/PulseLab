package io.pulselab.agent;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.provider.Settings;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONObject;

/** A single non-focusable window, owned and updated only on the service main thread. */
final class Overlay {
    private final AgentService app;
    private final WindowManager manager;
    private final SharedPreferences prefs;
    private final WindowManager.LayoutParams params;
    private volatile LinearLayout window;
    private TextView headline, label;
    private ScrollView details;
    private float downX, downY;
    private int startX, startY;
    private boolean moving;
    private final int slop;

    Overlay(AgentService app) {
        this.app = app;
        manager = app.getSystemService(WindowManager.class);
        prefs = app.getSharedPreferences(Readout.PREFS, Context.MODE_PRIVATE);
        slop = ViewConfiguration.get(app).getScaledTouchSlop();
        params = new WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT);
        params.gravity = Gravity.TOP | Gravity.LEFT;
        params.x = prefs.getInt("x", dp(12));
        params.y = prefs.getInt("y", dp(72));
    }

    private int dp(int unit) { return Math.round(unit * app.getResources().getDisplayMetrics().density); }
    boolean showing() { return window != null; }

    void refresh(JSONObject sample) {
        if (!OverlayPolicy.visible(prefs.getBoolean(OverlayPolicy.SHOW, false),
                Settings.canDrawOverlays(app), MainActivity.isShowing(), WhiteActivity.isShowing(),
                app.isCameraMode(), app.unlocked(), SelfPanel.floating())) {
            hide();
            return;
        }
        boolean compact = prefs.getBoolean(OverlayPolicy.COMPACT, false);
        String source = sample.optString("preview_source", "none");
        boolean basic = "none".equals(source) && !sample.optBoolean("desktop_held");
        String first = null;
        StringBuilder rows = new StringBuilder();
        for (Readout reading : Readout.ALL) {
            if (!reading.selected(prefs)) continue;
            boolean fps = reading == Readout.FPS;
            if (basic && sample.isNull(reading.key) &&
                    (" cpu ft low appcpu gpu pss brightness ").contains(" " + reading.key + " ")) continue;
            String value = reading.formatted(sample) + " " + reading.unit;
            if (fps && sample.isNull("fps"))
                value = "FPS · " + Readout.frameState(sample, app.localPaused(), app.localEnabled());
            if (first == null) {
                first = fps ? value : reading.name + "  " + value;
                if (compact) break;
            } else {
                if (rows.length() > 0) rows.append('\n');
                rows.append(reading.name).append("   ").append(value);
            }
        }
        if (first == null) first = "等待所选读数";
        if (!compact) {
            String origin = sample.optBoolean("desktop_held") ? "电脑测试" :
                    "local".equals(source) ? "本地采集" : "desktop".equals(source) ? "电脑回传" :
                    sample.optBoolean("local_paused") ? "跨应用已暂停" : "本机直读";
            if (!sample.optString("preview_extra", "").isEmpty()) origin += " + 补充";
            if (rows.length() > 0) rows.append('\n');
            rows.append(origin);
        }
        if (window == null && !addWindow()) return;
        MainActivity.renderText(headline, first);
        headline.setContentDescription(first + (compact ? "，点按展开" : "，点按精简"));
        MainActivity.renderText(label, rows.toString());
        details.setVisibility(compact ? View.GONE : View.VISIBLE);
        reposition(params.x, params.y);
    }

    private TextView text(int size, int tint) {
        TextView view = new TextView(app);
        view.setTextColor(tint);
        view.setTextSize(size);
        view.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        view.setFontFeatureSettings("tnum");
        return view;
    }

    private boolean addWindow() {
        LinearLayout content = new LinearLayout(app);
        content.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable background = new GradientDrawable();
        background.setColor(0xff09151e);
        background.setCornerRadius(dp(14));
        background.setStroke(dp(1), 0xff346156);
        content.setBackground(background);
        LinearLayout header = new LinearLayout(app);
        header.setGravity(Gravity.CENTER_VERTICAL);
        headline = text(15, 0xff73f3cf);
        headline.setGravity(Gravity.CENTER_VERTICAL);
        headline.setMinHeight(dp(48));
        headline.setMinWidth(dp(95));
        headline.setMaxWidth(dp(210));
        headline.setPadding(dp(11), 0, dp(4), 0);
        headline.setOnClickListener(v -> {
            boolean compact = prefs.getBoolean(OverlayPolicy.COMPACT, false);
            prefs.edit().putBoolean(OverlayPolicy.COMPACT, !compact).apply();
            refresh(app.snapshot());
        });
        headline.setOnTouchListener(this::drag);
        header.addView(headline, new LinearLayout.LayoutParams(-2, -2, 1));
        TextView close = text(12, 0xffc3d5df);
        close.setText("隐藏");
        close.setContentDescription("隐藏浮窗，可从通知或监测页恢复");
        close.setGravity(Gravity.CENTER);
        close.setOnClickListener(v -> app.setOverlayVisible(false));
        header.addView(close, new LinearLayout.LayoutParams(dp(48), dp(48)));
        content.addView(header, new LinearLayout.LayoutParams(-1, -2));
        details = new ScrollView(app);
        label = text(12, 0xffe1eaf2);
        label.setLineSpacing(dp(3), 1);
        label.setPadding(dp(11), 0, dp(11), dp(9));
        details.addView(label);
        content.addView(details);
        params.alpha = opacity();
        try {
            manager.addView(content, params);
            window = content;
            content.addOnLayoutChangeListener((v, l, t, r, b, oldL, oldT, oldR, oldB) -> {
                if (v == window) reposition(params.x, params.y);
            });
            return true;
        } catch (RuntimeException denied) {
            prefs.edit().putBoolean(OverlayPolicy.SHOW, false).apply();
            return false;
        }
    }

    private float opacity() {
        return OverlayPolicy.opacity(prefs.getInt(OverlayPolicy.OPACITY, OverlayPolicy.DEFAULT_OPACITY)) / 100f;
    }

    private void reposition(int x, int y) {
        if (window == null) return;
        DisplayMetrics screen = app.getResources().getDisplayMetrics();
        int left = OverlayPolicy.position(x, screen.widthPixels, window.getWidth());
        int top = OverlayPolicy.position(y, screen.heightPixels, window.getHeight());
        float alpha = opacity();
        if (params.x == left && params.y == top && params.alpha == alpha) return;
        params.x = left;
        params.y = top;
        params.alpha = alpha;
        try { manager.updateViewLayout(window, params); }
        catch (RuntimeException denied) { hide(); }
    }

    private boolean drag(View v, MotionEvent event) {
        int dx = Math.round(event.getRawX() - downX);
        int dy = Math.round(event.getRawY() - downY);
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downX = event.getRawX();
                downY = event.getRawY();
                startX = params.x;
                startY = params.y;
                moving = false;
                break;
            case MotionEvent.ACTION_MOVE:
                if (Math.abs(dx) > slop || Math.abs(dy) > slop) moving = true;
                if (moving) reposition(startX + dx, startY + dy);
                break;
            case MotionEvent.ACTION_CANCEL:
                reposition(startX, startY);
                break;
            case MotionEvent.ACTION_UP:
                if (moving) prefs.edit().putInt("x", params.x).putInt("y", params.y).apply();
                else v.performClick();
                break;
        }
        return true;
    }

    void hide() {
        if (window == null) return;
        try { manager.removeView(window); } catch (RuntimeException ignored) {}
        window = null;
        headline = label = null;
        details = null;
    }
}
