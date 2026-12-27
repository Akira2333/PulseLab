package io.pulselab.agent;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;

/** Only Android shell/system can invoke this component (android.permission.DUMP). */
public final class PairActivity extends Activity {
    private boolean launched;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (state != null) finish();
    }

    @Override protected void onPostResume() {
        super.onPostResume();
        if (launched || isFinishing()) return;
        launched = true;
        // Start the connected-device foreground service from a resumed activity.
        getWindow().getDecorView().post(this::pair);
    }

    private void pair() {
        if (isFinishing() || isDestroyed()) return;
        try {
            String token = getIntent().getStringExtra("token");
            String role = getIntent().getStringExtra("role");
            if ("monitor".equals(role) && getSharedPreferences(Readout.PREFS,MODE_PRIVATE)
                    .getBoolean(AgentService.STOPPED,false)
                    && !getIntent().getBooleanExtra("requested",false)) return;
            getIntent().removeExtra("token");
            if (token == null || !token.matches("[0-9a-f]{64}") ||
                    (!"monitor".equals(role) && !"camera".equals(role))) return;
            startForegroundService(new Intent(this, AgentService.class)
                .putExtra("token", token).putExtra("role", role));
            if ("camera".equals(role)) {
                startActivity(new Intent(this, MainActivity.class).addFlags(
                    Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
            }
        } catch (IllegalStateException | SecurityException ex) {
            Toast.makeText(this, "系统限制配对，请先启动 PulseLab 本机监测再重试", Toast.LENGTH_LONG).show();
        } finally {
            finish();
        }
    }
}
