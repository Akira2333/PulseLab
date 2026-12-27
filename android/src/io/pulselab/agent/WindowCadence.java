package io.pulselab.agent;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.view.Display;
import android.view.WindowManager;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.Locale;
import java.util.TreeSet;

/** A request for the monitor activity alone. Never write system settings or
 *  attach a frame-rate preference to an overlay above another application. */
final class WindowCadence {
    private static final String KEY = "monitor_hz";
    private final Activity page;
    private final SharedPreferences prefs;
    private float requested;

    WindowCadence(Activity page, SharedPreferences prefs) {
        this.page = page;
        this.prefs = prefs;
    }

    private ArrayList<Float> options() {
        TreeSet<Float> hz = new TreeSet<>();
        hz.add(0f);
        try {
            Display display = page.getWindowManager().getDefaultDisplay();
            Display.Mode current = display.getMode();
            for (Display.Mode mode : display.getSupportedModes()) {
                if (mode.getPhysicalWidth() != current.getPhysicalWidth()
                        || mode.getPhysicalHeight() != current.getPhysicalHeight()) continue;
                float rate = mode.getRefreshRate();
                if (Float.isFinite(rate) && rate > 0) hz.add(rate);
            }
        } catch (RuntimeException unavailable) {
            // Some devices expose no switchable modes. System default remains valid.
        }
        return new ArrayList<>(hz);
    }

    private String format(float rate) {
        if (rate == 0) return "跟随系统";
        return String.format(Locale.ROOT, rate == Math.round(rate) ? "%.0f Hz" : "%.2f Hz", rate);
    }

    String label() { return format(requested); }

    void choose(Runnable changed) {
        ArrayList<Float> options = options();
        String[] names = new String[options.size()];
        names[0] = "跟随系统";
        for (int i = 1; i < names.length; i++) names[i] = format(options.get(i));
        new AlertDialog.Builder(page).setTitle("仅本页请求的屏幕刷新率")
            .setSingleChoiceItems(names, Math.max(0, options.indexOf(requested)), (dialog, which) -> {
                prefs.edit().putFloat(KEY, options.get(which)).apply();
                dialog.dismiss();
                apply();
                changed.run();
            }).setNegativeButton("取消", null).show();
    }

    void apply() {
        float selection = prefs.getFloat(KEY, 0);
        setRate(!page.isInMultiWindowMode() && options().contains(selection) ? selection : 0);
    }

    void release() { setRate(0); }

    private void setRate(float hz) {
        try {
            WindowManager.LayoutParams params = page.getWindow().getAttributes();
            if (params.preferredRefreshRate != hz) {
                params.preferredRefreshRate = hz;
                page.getWindow().setAttributes(params);
            }
            requested = hz;
        } catch (RuntimeException denied) {
            requested = 0;
            if (hz > 0) Toast.makeText(page, "设备未接受刷新率请求", Toast.LENGTH_SHORT).show();
        }
    }
}
