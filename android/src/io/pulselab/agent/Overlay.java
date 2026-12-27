package io.pulselab.agent;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.provider.Settings;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.WindowManager;
import android.widget.TextView;
import org.json.JSONObject;

final class Overlay {
    private final Context app;
    private final WindowManager manager;
    private final SharedPreferences prefs;
    private final WindowManager.LayoutParams params;
    private volatile TextView label;
    private float downX, downY;
    private int startX, startY;

    Overlay(Context app) {
        this.app = app;
        manager = app.getSystemService(WindowManager.class);
        prefs = app.getSharedPreferences(Readout.PREFS, Context.MODE_PRIVATE);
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

    boolean showing() { return label != null; }

    void refresh(JSONObject sample) {
        if (WhiteActivity.isShowing() || MainActivity.isShowing() || !prefs.getBoolean("show", false) || !Settings.canDrawOverlays(app)) {
            hide();
            return;
        }
        StringBuilder rows = new StringBuilder();
        String source = sample.optString("preview_source", "none");
        boolean basic = "none".equals(source) && !sample.optBoolean("desktop_held");
        boolean selected = false;
        for (Readout reading : Readout.ALL) {
            if (!reading.selected(prefs)) continue;
            selected = true;
            if (basic && sample.isNull(reading.key) &&
                    (" fps cpu ft low appcpu gpu pss brightness ").contains(" "+reading.key+" ")) continue;
            if (rows.length() > 0) rows.append('\n');
            rows.append(reading.name).append("  ").append(reading.formatted(sample)).append(" ").append(reading.unit);
        }
        if (!selected) { hide(); return; }
        if (rows.length() == 0) rows.append("所选指标暂无数据");
        String origin = sample.optBoolean("desktop_held") ? "电脑测试" : "local".equals(source) ? "本地采集" :
                "desktop".equals(source) ? "电脑回传" :
                sample.optBoolean("local_paused") ? "跨应用已暂停" : "本机直读";
        if (!sample.optString("preview_extra", "").isEmpty()) origin += " + 补充";
        rows.insert(0, origin + "\n");
        if (label == null) {
            TextView view = new TextView(app);
            view.setTextColor(0xff86f5d2);
            view.setTextSize(12);
            view.setTypeface(Typeface.DEFAULT_BOLD);
            view.setLineSpacing(dp(2), 1);
            view.setPadding(dp(10), dp(6), dp(10), dp(6));
            GradientDrawable background = new GradientDrawable();
            background.setColor(0xe80b181f);
            background.setCornerRadius(dp(10));
            background.setStroke(dp(1), 0x6654e2bc);
            view.setBackground(background);
            view.setOnTouchListener((v, event) -> {
                switch (event.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downX = event.getRawX(); downY = event.getRawY();
                        startX = params.x; startY = params.y;
                        break;
                    case MotionEvent.ACTION_MOVE:
                        params.x = Math.max(0, startX + Math.round(event.getRawX() - downX));
                        params.y = Math.max(0, startY + Math.round(event.getRawY() - downY));
                        try { manager.updateViewLayout(v, params); }
                        catch (RuntimeException ex) { hide(); }
                        break;
                    case MotionEvent.ACTION_UP:
                        prefs.edit().putInt("x", params.x).putInt("y", params.y).apply();
                        break;
                }
                return true;
            });
            try {
                manager.addView(view, params);
                label = view;
            } catch (RuntimeException denied) {
                prefs.edit().putBoolean("show", false).apply();
                return;
            }
        }
        String text = rows.toString();
        if (!text.contentEquals(label.getText())) label.setText(text);
    }

    void hide() {
        if (label == null) return;
        try { manager.removeView(label); } catch (RuntimeException ignored) {}
        label = null;
    }
}
