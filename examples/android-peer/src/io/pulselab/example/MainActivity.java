package io.pulselab.example;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** A foreground-only preview. The launcher never consumes pairing extras. */
public final class MainActivity extends Activity {
    private final Handler main = new Handler(Looper.getMainLooper());
    private TextView state, fps;
    private CheckBox show;
    private Button toggle, notify;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        ScrollView page = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(24 * getResources().getDisplayMetrics().density);
        body.setPadding(pad, 2 * pad, pad, pad);
        page.addView(body);
        text(body, "PulseLab   /   Android Peer", 22);
        state = text(body, "", 17);
        text(body, "由电脑通过已授权的 ADB 发起配对。手机仅在收到签名请求时读取电池数据，离开此页面仍可响应。", 15);
        show = new CheckBox(this);
        show.setText("仅在此页面显示电脑回传 FPS");
        show.setOnCheckedChangeListener((v, value) -> render());
        body.addView(show);
        fps = text(body, "", 21);
        text(body, "FPS 来自电脑选定的前台目标。手机端不采集帧率，缺测时不会以屏幕刷新率代替。", 14);
        toggle = new Button(this);
        toggle.setOnClickListener(v -> {
            AgentService.allow(this, AgentService.stopped(this));
            render();
        });
        body.addView(toggle);
        notify = new Button(this);
        notify.setText("允许显示带停止按钮的通知");
        notify.setOnClickListener(v -> {
            if (Build.VERSION.SDK_INT >= 33)
                requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        });
        body.addView(notify);
        setContentView(page);
    }

    private TextView text(LinearLayout body, String value, int sp) {
        TextView line = new TextView(this);
        line.setTextSize(sp);
        line.setText(value);
        line.setPadding(0, 10, 0, 28);
        body.addView(line);
        return line;
    }

    private void render() {
        state.setText(AgentService.status(this));
        fps.setText(AgentService.preview(show.isChecked()));
        toggle.setText(AgentService.stopped(this) ? "允许下次电脑配对" : "停止服务并禁用自动配对");
        notify.setVisibility(Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ? View.VISIBLE : View.GONE);
    }

    private final Runnable update = new Runnable() {
        @Override public void run() {
            render();
            main.postDelayed(this, 1000);
        }
    };

    @Override protected void onResume() {
        super.onResume();
        update.run();
    }

    @Override protected void onPause() {
        main.removeCallbacks(update);
        AgentService.preview(false);
        fps.setText("");
        super.onPause();
    }
}
