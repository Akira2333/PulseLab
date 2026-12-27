package io.pulselab.example;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

import io.pulselab.agent.BatteryPeer;

/** One foreground connection at a time. Lifecycle and UI access are on the main thread. */
public final class AgentService extends Service {
    private static final String CHANNEL = "peer", STOP = "io.pulselab.example.STOP";
    private static final int IMMUTABLE = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
    private static BatteryPeer active;
    private static String status = "等待电脑配对";
    private final Handler main = new Handler(Looper.getMainLooper());

    static boolean stopped(Context context) {
        return context.getSharedPreferences(CHANNEL, MODE_PRIVATE).getBoolean("stopped", false);
    }

    static void allow(Context context, boolean allowed) {
        context.getSharedPreferences(CHANNEL, MODE_PRIVATE).edit().putBoolean("stopped", !allowed).apply();
        if (!allowed) {
            close();
            context.stopService(new Intent(context, AgentService.class));
        }
    }

    static String status(Context context) {
        return stopped(context) ? "已停止，自动配对已禁用" : status;
    }

    static String preview(boolean enabled) {
        if (active == null) return "尚未建立会话";
        active.preview(enabled);
        return active.previewText();
    }

    private static void close() {
        if (active != null) active.close();
        active = null;
        status = "等待电脑配对";
    }

    private Notification notification() {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(
            CHANNEL, "电池联调", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, 1,
            new Intent(this, AgentService.class).setAction(STOP), IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle("PulseLab 联调样例").setContentText("已启用 ADB 电池数据接口")
            .setContentIntent(open).setOngoing(true)
            .addAction(new Notification.Action.Builder((android.graphics.drawable.Icon) null, "停止", stop).build())
            .build();
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        if (intent != null && STOP.equals(intent.getAction())) {
            allow(this, false);
            return START_NOT_STICKY;
        }
        String token = intent == null ? null : intent.getStringExtra("token");
        if (intent != null) intent.removeExtra("token");
        if (token == null || !token.matches("[0-9a-f]{64}") ||
                (stopped(this) && !intent.getBooleanExtra("requested", false))) {
            if (active == null) stopSelf(id);
            return START_NOT_STICKY;
        }
        close();
        try {
            startForeground(1, notification());
        } catch (RuntimeException denied) {
            status = "前台服务受限，请检查系统设置并重新配对";
            stopSelf(id);
            return START_NOT_STICKY;
        }
        allow(this, true);
        status = "正在启动电池接口";
        BatteryPeer session = new BatteryPeer(this, token);
        active = session;
        new Thread(() -> {
            boolean online = session.listen();
            main.post(() -> {
                if (active != session) return;
                if (online) status = "电池接口已就绪  ·  ADB 隧道";
                else {
                    close();
                    status = "端口不可用，请停止其他 PulseLab 手机服务再配对";
                    stopSelf(id);
                }
            });
        }, "Peer-Start").start();
        return START_NOT_STICKY;
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onDestroy() {
        if (active != null) close();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
