package io.pulselab.agent;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.provider.Settings;

/** Notification buttons address only an existing service. A stale action cannot restart sampling. */
public final class MonitorNotice extends BroadcastReceiver {
    private static final int ID = 42;
    private static final String CHANNEL = "sampling";
    private static final String SHOW = "io.pulselab.agent.SHOW_OVERLAY";
    private static final String HIDE = "io.pulselab.agent.HIDE_OVERLAY";
    private static final String STOP = "io.pulselab.agent.STOP_MONITOR";
    private static final String REVISION = "revision";

    @Override public void onReceive(Context context, Intent intent) {
        AgentService service = AgentService.current;
        if (service == null || intent.getLongExtra(REVISION, -1) != AgentService.stopVersion(context)) return;
        String action = intent.getAction();
        if (STOP.equals(action)) service.stopMonitoring();
        else if (HIDE.equals(action)) service.setOverlayVisible(false);
        else if (SHOW.equals(action)) service.setOverlayVisible(true);
    }

    private static Notification.Action action(AgentService service, String action, String title) {
        Intent message = new Intent(service, MonitorNotice.class).setAction(action)
                .putExtra(REVISION, AgentService.stopVersion(service));
        PendingIntent tap = PendingIntent.getBroadcast(service, 0, message,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Action.Builder(null, title, tap).build();
    }

    static void display(AgentService service, boolean initial) {
        NotificationManager manager = service.getSystemService(NotificationManager.class);
        if (initial) manager.createNotificationChannel(
                new NotificationChannel(CHANNEL, "监测状态", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(service, 1,
                new Intent(service, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        SharedPreferences prefs = service.getSharedPreferences(Readout.PREFS, Context.MODE_PRIVATE);
        boolean show = prefs.getBoolean(OverlayPolicy.SHOW, false) && Settings.canDrawOverlays(service);
        String hint = show ? "已开启浮窗 · 点按调整读数和透明度" : "浮窗已隐藏 · 点按打开监测页";
        Notification.Builder builder = new Notification.Builder(service, CHANNEL)
                .setContentTitle(service.isCameraMode() ? "PulseLab 光学复核" : "PulseLab 正在监测")
                .setContentText(service.isCameraMode() ? "点按管理本次相机授权" : hint)
                .setSmallIcon(R.drawable.ic_status).setOnlyAlertOnce(true)
                .setOngoing(true).setContentIntent(open);
        if (!service.isCameraMode() && Settings.canDrawOverlays(service) && Readout.hasSelected(prefs))
            builder.addAction(action(service, show ? HIDE : SHOW, show ? "隐藏浮窗" : "恢复浮窗"));
        builder.addAction(action(service, STOP, "结束监测"));
        if (initial) {
            service.startForeground(ID, builder.build());
        } else if (manager.areNotificationsEnabled()) {
            try { manager.notify(ID, builder.build()); }
            catch (SecurityException denied) { /* Notification access can change while monitoring. */ }
        }
    }
}
