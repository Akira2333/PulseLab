package io.pulselab.example;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;

/** Shell bootstrap. No token in preferences, saved state, logs or notifications. */
public final class PairActivity extends Activity {
    private boolean handled;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (state != null) finish();
    }

    @Override protected void onPostResume() {
        super.onPostResume();
        if (handled || isFinishing()) return;
        handled = true;
        // Start the connected-device foreground service from a visible activity.
        getWindow().getDecorView().post(this::pair);
    }

    private void pair() {
        if (isFinishing() || isDestroyed()) return;
        Intent input = getIntent();
        try {
            String token = input.getStringExtra("token");
            input.removeExtra("token");
            if (!"monitor".equals(input.getStringExtra("role")) ||
                    token == null || !token.matches("[0-9a-f]{64}")) return;
            boolean requested = input.getBooleanExtra("requested", false);
            if (AgentService.stopped(this) && !requested) return;
            startForegroundService(new Intent(this, AgentService.class)
                .putExtra("token", token).putExtra("requested", requested));
        } catch (IllegalStateException | SecurityException e) {
            Toast.makeText(this, "请解锁手机并打开联调样例，再从电脑手动配对", Toast.LENGTH_LONG).show();
        } finally {
            finish();
        }
    }
}
