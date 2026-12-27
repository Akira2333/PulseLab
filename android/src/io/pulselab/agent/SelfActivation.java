package io.pulselab.agent;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.SystemClock;
import org.json.JSONObject;

/** Main process coordinator. Paired identity, wireless transport and live sampler
 * are independent. A completed shell launch is not proof of a working sampler. */
final class SelfActivation {
    private static final Handler UI = new Handler(Looper.getMainLooper());
    private static Attempt pending;
    private static volatile String status = "";
    private static volatile String stage = "idle";
    private static long next;
    private static int failures;
    private static long pairingReceipts;
    static long pairingReceipts() { return pairingReceipts; }
    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("self_activation",Context.MODE_PRIVATE);
    }
    static boolean paired(Context c) {
        return !prefs(c).getBoolean("erasing",false) && prefs(c).getBoolean("paired",false);
    }
    static boolean enabled(Context c) { return prefs(c).getBoolean("auto",true); }
    static String message(Context c) {
        if (pending==null && prefs(c).getBoolean("erasing",false)) return "尚未完成清除，请再次点「忘记授权」";
        if (pending!=null || status.length()>0) return status;
        return paired(c) ? "已保存配对，开启无线调试可重新连接" : "首次配对后可在手机上自动重连";
    }
    static String diagnostic() { return stage; }
    static void setEnabled(Context c,boolean enabled) {
        prefs(c).edit().putBoolean("auto",enabled).apply();
        if (!enabled && pending!=null && pending.automatic) pending.cancel();
        status = enabled ? "" : "已关闭自动连接，可手动连接";
        failures=0;
        next=0;
    }
    static void pair(Context c,int port,String code) {
        if (code==null || !code.matches("[0-9]{6}")) { status="请填写系统显示的六位配对码";return; }
        begin(c,SelfWorker.PAIR,port,code,false);
    }
    static void start(Context c,int port) {
        if (!paired(c)) { status="请先完成本机配对"; return; }
        begin(c,SelfWorker.ACTIVATE,port,null,false);
    }
    static void forget(Context c) {
        if (pending!=null) pending.cancel();
        prefs(c).edit().putBoolean("erasing",true).apply();
        next=0;
        AgentService service=AgentService.current;
        if (service!=null) service.endLocal();
        begin(c,SelfWorker.FORGET,0,null,false);
    }
    private static void begin(Context c,int op,int port,String code,boolean automatic) {
        if (op!=SelfWorker.FORGET && prefs(c).getBoolean("erasing",false)) {
            status="上次未完成移除，请再次点「忘记授权」";return;
        }
        if (Build.VERSION.SDK_INT<30) { status="手机配对需要 Android 11 或以上";return; }
        if (port!=0 && (port<1024 || port>65535)) { status="请输入无线调试页面的有效端口";return; }
        if (pending!=null) {
            if (pending.automatic && !automatic) pending.cancel();
            else return;
        }
        AgentService agent=AgentService.current;
        if (op!=SelfWorker.FORGET && (agent==null || agent.isCameraMode() || !agent.localEnabled())) {
            status="请开启监测并允许本地采集";return;
        }
        if (op==SelfWorker.ACTIVATE && agent.localRunning()) {
            stage="connected"; status="本机采样器已连接";return;
        }
        Attempt task=new Attempt(c.getApplicationContext(),agent,op,automatic);
        pending=task;
        task.args.putInt("port",port);
        if (code!=null) task.args.putString("code",code);
        if (op==SelfWorker.ACTIVATE) task.args.putInt("previous",prefs(c).getInt("last",0));
        stage=op==SelfWorker.FORGET?"forget":op==SelfWorker.PAIR?"pairing":"starting";
        status=op==SelfWorker.FORGET?"正在移除授权":op==SelfWorker.PAIR?"正在与本机配对…":"正在查找本机无线调试并启动采样…";
        // Unbind can cause the previous :wireless service to exit asynchronously.
        UI.postDelayed(() -> { if (pending==task) task.bind(); },550);
    }
    static void tick(AgentService agent) {
        if (agent!=AgentService.current || Build.VERSION.SDK_INT<30) return;
        if (!agent.localEnabled() || agent.isCameraMode()) { stop(agent);return; }
        if (pending!=null) return;
        if (agent.localRunning()) {
            failures=0;
            if (paired(agent)) { stage="connected";status="本机采样器已连接，可断开电脑"; }
            return;
        }
        if ("connected".equals(stage)) { stage="idle";status="采样器已停止"; }
        if (prefs(agent).getBoolean("erasing",false) || SystemClock.elapsedRealtime()<next || !enabled(agent) || !paired(agent)
                || !agent.localDemand() || agent.isOnline() || SelfPanel.floating()) return;
        begin(agent,SelfWorker.ACTIVATE,0,null,true);
    }
    static void stop(AgentService agent) {
        if (pending!=null && pending.owner==agent && pending.op!=SelfWorker.FORGET) pending.cancel();
        if (pending==null) {
            next=0;
            failures=0;
            stage="idle";
            status="";
        }
    }
    private static String advice(String key) {
        switch (key) {
            case "identity": return "无法读取本机身份，请忘记授权后重新配对";
            case "discover": return "未发现本机端口，请检查无线调试或手动输入端口";
            case "pair": return "配对失败，请保持系统弹窗打开并检查新配对码及配对端口";
            case "connect": return "无法连接，请检查无线调试主页的连接端口或重新配对";
            case "renew": return "系统已不认可本机授权，请重新配对";
            case "collector": return "无线已连接，但系统未能启动采样器，请检查调试权限";
            case "forget": return "身份移除失败，请在系统无线调试中撤销 PulseLab";
            default: return "本机连接超时或不可用，请检查无线调试后重试";
        }
    }

    private static final class Attempt implements ServiceConnection {
        final Context context;
        final AgentService owner;
        final int op;
        final boolean automatic;
        final Bundle args=new Bundle();
        boolean bound;
        final Runnable expiry=() -> fail("timeout","");
        Attempt(Context context,AgentService agent,int op,boolean automatic) {
            this.context=context;
            owner=agent;
            this.op=op;
            this.automatic=automatic;
        }
        void bind() {
            UI.postDelayed(expiry,19000);
            try {
                bound=context.bindService(new Intent(context,SelfWorker.class),this,Context.BIND_AUTO_CREATE);
                if (!bound) fail("unavailable","");
            } catch (RuntimeException denied) { fail("unavailable",""); }
        }
        @Override public void onServiceConnected(ComponentName name, IBinder binder) {
            if (pending!=this) return;
            try {
                if (op==SelfWorker.ACTIVATE) {
                    if (owner!=AgentService.current || !owner.localEnabled() || owner.isCameraMode()) { cancel();return; }
                    JSONObject t=new JSONObject(owner.localTicket());
                    args.putInt("sink",t.getInt("port"));
                    args.putString("session",t.getString("token"));
                }
                Message m=Message.obtain(null,op);
                m.replyTo=new Messenger(new Handler(Looper.getMainLooper(),this::result));
                m.setData(args);
                new Messenger(binder).send(m);
                args.clear();
            } catch (Exception unavailable) { fail("unavailable",""); }
        }
        @Override public void onServiceDisconnected(ComponentName name) { fail("unsupported",""); }
        @Override public void onBindingDied(ComponentName name) { fail("unavailable",""); }
        @Override public void onNullBinding(ComponentName name) { fail("unavailable",""); }
        void detach() {
            args.clear();
            if (bound) {
                bound=false;
                try { context.unbindService(this); } catch (RuntimeException ignored) {}
            }
        }
        void cancel() {
            if (pending==this) pending=null;
            UI.removeCallbacks(expiry);
            detach();
        }
        void fail(String key,String reason) {
            if (pending!=this) return;
            cancel();
            stage=key+(reason.matches("[A-Za-z0-9_]{1,55}")?"_"+reason:"");
            status=advice(key);
            failures++;
            next=SystemClock.elapsedRealtime()+(failures>=3?90000L:18000L);
        }
        boolean result(Message m) {
            if (pending!=this || m.what!=op) return true;
            if (m.arg1!=1) {
                fail(m.getData().getString("stage",""),m.getData().getString("reason",""));
                return true;
            }
            if (op==SelfWorker.FORGET) {
                prefs(context).edit().clear().apply();
                cancel();status="已移除手机端授权，请在系统配对列表中同步移除 PulseLab";stage="forgot";
            } else if (op==SelfWorker.PAIR) {
                prefs(context).edit().putBoolean("paired",true).apply();
                ++pairingReceipts;
                cancel();
                stage="paired";status="配对成功，正在准备采集";
                next=SystemClock.elapsedRealtime()+2500;
                UI.postDelayed(() -> {
                    if (owner==AgentService.current && owner.localEnabled() && paired(context) && pending==null)
                        start(context,0);
                },600);
            } else {
                prefs(context).edit().putInt("last",m.arg2).apply();
                detach();
                stage="heartbeat";status="正在等待本机采样器响应";
                waitConnected(22);
            }
            return true;
        }
        void waitConnected(int left) {
            if (pending!=this) return;
            if (AgentService.current!=owner || !owner.localEnabled()) { cancel();return; }
            if (owner.localRunning()) {
                cancel(); failures=0;next=0;
                stage="connected";status="手机已独立连接";
            } else if (left<=0) fail("collector","");
            else UI.postDelayed(()-> waitConnected(left-1),250);
        }
    }
}
