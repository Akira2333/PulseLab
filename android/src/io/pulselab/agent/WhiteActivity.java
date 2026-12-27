package io.pulselab.agent;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager.LayoutParams;
import java.io.FileDescriptor;
import java.io.PrintWriter;

/** Centered white test patch. Brightness overrides apply only to this window. */
public final class WhiteActivity extends Activity {
    private static volatile int visibleCount;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final Runnable expire = this::stopStage;
    private long deadline;
    private int level = -1;
    private int apl = 100;
    private boolean drawn;
    private View surface;
    private boolean resumed;

    static boolean isShowing() { return visibleCount > 0; }

    @Override protected void onStart() {
        super.onStart();
        ++visibleCount;
        if (AgentService.current != null) AgentService.current.refreshOverlay();
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        // Never relaunch a previous bright stage after a process restart.
        if (state != null || !readLevel(getIntent())) {
            stopStage();
            return;
        }
        Window window = getWindow();
        window.setWindowAnimations(0);
        window.setStatusBarColor(Color.WHITE);
        window.setNavigationBarColor(Color.WHITE);
        if (Build.VERSION.SDK_INT >= 29) {
            window.setNavigationBarContrastEnforced(false);
            window.setStatusBarContrastEnforced(false);
        }
        if (Build.VERSION.SDK_INT >= 30) window.setDecorFitsSystemWindows(false);
        surface = new View(this) {
            private final Paint white = new Paint();
            @Override protected void onDraw(Canvas canvas) {
                canvas.drawColor(apl == 100 ? Color.WHITE : Color.BLACK);
                if (apl == 0 || apl == 100) {
                    drawn = true;
                    return;
                }
                // Scale both dimensions by sqrt(area fraction). Round once per
                // axis and keep the edges sharp, without gray antialias pixels.
                double scale = Math.sqrt(apl / 100.0);
                int w = (int) Math.round(getWidth() * scale);
                int h = (int) Math.round(getHeight() * scale);
                int x = (getWidth() - w) / 2;
                int y = (getHeight() - h) / 2;
                white.setColor(Color.WHITE);
                canvas.drawRect(x, y, x + w, y + h, white);
                drawn = true;
            }
        };
        surface.setSoundEffectsEnabled(false);
        surface.setOnClickListener(v -> stopStage());
        setContentView(surface);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (!readLevel(intent)) stopStage();
        else if (resumed) applyStage();
    }

    private boolean readLevel(Intent intent) {
        int next = intent == null ? -1 : intent.getIntExtra("level", -1);
        int nextApl = intent == null ? 100 : intent.getIntExtra("apl", 100);
        if (next < 1 || next > 100 || nextApl < 0 || nextApl > 100) return false;
        level = next;
        apl = nextApl;
        drawn = false;
        deadline = SystemClock.elapsedRealtime() + 90_000L;
        return true;
    }

    @Override protected void onResume() {
        super.onResume();
        if (isFinishing()) return;
        resumed = true;
        applyStage();
    }

    private void applyStage() {
        long remaining = deadline - SystemClock.elapsedRealtime();
        if (level < 1 || remaining <= 0 || isInMultiWindowMode()) {
            stopStage();
            return;
        }
        Window window = getWindow();
        int border = apl == 100 ? Color.WHITE : Color.BLACK;
        window.setStatusBarColor(border);
        window.setNavigationBarColor(border);
        surface.invalidate();
        LayoutParams attributes = window.getAttributes();
        attributes.screenBrightness = level / 100f;
        if (Build.VERSION.SDK_INT >= 28) {
            attributes.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
                    ? LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                    : LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        window.setAttributes(attributes);
        window.addFlags(LayoutParams.FLAG_KEEP_SCREEN_ON | LayoutParams.FLAG_FULLSCREEN);
        immersive();
        ui.removeCallbacks(expire);
        ui.postDelayed(expire, remaining);
    }

    @Override public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (focus && resumed && level > 0) immersive();
    }

    private void immersive() {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController ctl = getWindow().getInsetsController();
            if (ctl != null) {
                ctl.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                ctl.hide(WindowInsets.Type.systemBars());
            }
        } else {
            getWindow().getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN |
                    View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE |
                    View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        }
    }

    private void restoreWindow() {
        ui.removeCallbacks(expire);
        Window window = getWindow();
        LayoutParams attributes = window.getAttributes();
        attributes.screenBrightness = LayoutParams.BRIGHTNESS_OVERRIDE_NONE;
        window.setAttributes(attributes);
        window.clearFlags(LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    private void stopStage() {
        level = -1;
        restoreWindow();
        finish();
    }

    @Override protected void onPause() {
        resumed = false;
        restoreWindow();
        super.onPause();
    }

    @Override protected void onStop() {
        if (!isFinishing()) stopStage();
        --visibleCount;
        if (AgentService.current != null) AgentService.current.refreshOverlay();
        super.onStop();
    }

    @Override protected void onDestroy() {
        ui.removeCallbacks(expire);
        super.onDestroy();
    }

    @Override public void dump(String prefix, FileDescriptor fd, PrintWriter writer, String[] args) {
        super.dump(prefix, fd, writer, args);
        int current = Integer.MIN_VALUE;
        try {
            BatteryManager battery = getSystemService(BatteryManager.class);
            if (battery != null) current = battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW);
        } catch (RuntimeException unavailable) {
            // The desktop treats the framework's missing-value sentinel as an invalid reading.
        }
        boolean active = resumed && drawn && level > 0 && !isFinishing() && hasWindowFocus()
                && !isInMultiWindowMode() && SystemClock.elapsedRealtime() < deadline;
        writer.println(prefix + "PULSEWHITE level=" + level + " current=" + current +
                " active=" + (active ? 1 : 0) + " apl=" + apl);
    }
}
