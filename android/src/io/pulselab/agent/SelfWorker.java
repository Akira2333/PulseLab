package io.pulselab.agent;

import android.app.Service;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.util.concurrent.TimeUnit;
import io.github.muntashirakon.adb.AbsAdbConnectionManager;
import io.github.muntashirakon.adb.AdbStream;
import io.github.muntashirakon.adb.AdbPairingRequiredException;

/** Private, short-lived process. Supports exactly one command on this device, no remote host argument. */
public final class SelfWorker extends Service {
    static final int PAIR=1, ACTIVATE=2, FORGET=3;
    private static final String DEVICE = "127.0.0.1";
    private volatile boolean stopped;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger endpoint = new Messenger(new Handler(Looper.getMainLooper(), m -> {
        final Messenger reply=m.replyTo;
        final int operation=m.what;
        final Bundle b=m.getData();
        if (reply!=null && !stopped) new Thread(() -> execute(operation,b,reply),"PulseLab wireless").start();
        return true;
    }));

    @Override public IBinder onBind(Intent intent) { return endpoint.getBinder(); }
    @Override public void onDestroy() {
        stopped = true;
        super.onDestroy();
        // This service is the only component of :wireless. Dispose of the library's
        // process-global TLS context and any native work that exceeded our deadline.
        if (Build.VERSION.SDK_INT>=28 && (getPackageName()+":wireless").equals(android.app.Application.getProcessName()))
            Process.killProcess(Process.myPid());
    }

    private static final class Client extends AbsAdbConnectionManager {
        final SelfIdentity id;
        Client(SelfIdentity identity) {
            id=identity;
            setApi(Build.VERSION.SDK_INT);
            setTimeout(5,TimeUnit.SECONDS);
            setThrowOnUnauthorised(true);
        }
        @Override protected PrivateKey getPrivateKey() { return id.key; }
        @Override protected Certificate getCertificate() { return id.certificate; }
        @Override protected String getDeviceName() { return "PulseLab@Android"; }
    }

    private void execute(int op, Bundle b, Messenger reply) {
        Client client=null;
        String step="identity", reason="";
        int port=b.getInt("port");
        boolean success=false;
        try {
            if (op==FORGET) {
                step="forget";
                SelfIdentity.erase(this);
            } else {
                if (op!=PAIR && op!=ACTIVATE) return;
                if (port==0) {
                    step="discover";
                    port=SelfDiscovery.find(this,op==PAIR,5500);
                    if (port==0 && op==ACTIVATE) port=b.getInt("previous",0);
                }
                if (port<1024 || port>65535 || stopped) throw new IOException();
                step="identity";
                client=new Client(SelfIdentity.open(this,op==PAIR));
                if (op==PAIR) {
                    step="pair";
                    String code=b.getString("code","");
                    b.remove("code");
                    if (!code.matches("[0-9]{6}") || stopped || !client.pair(DEVICE,port,code)) throw new IOException();
                } else {
                    step="connect";
                    if (stopped || !client.connect(DEVICE,port)) throw new IOException();
                    step="collector";
                    if (stopped) return;
                    launch(client,b.getInt("sink"),b.getString("session",""));
                }
            }
            success=true;
        } catch (AdbPairingRequiredException denied) {
            step="renew";
        } catch (Exception | LinkageError problem) {
            reason=problem.getClass().getSimpleName();
        } finally {
            b.clear();
            if (client!=null) try { client.disconnect(); } catch (Exception ignored) {}
            Message result=Message.obtain(null,op,success?1:0,port);
            result.getData().putString("stage",step);
            result.getData().putString("reason",reason);
            if (!stopped) try { reply.send(result); } catch (Exception ignored) {}
        }
    }

    private void launch(Client client,int sink,String secret) throws Exception {
        String path = getApplicationInfo().sourceDir;
        if (sink<1024 || sink>65535 || !secret.matches("[a-f0-9]{64}") ||
            !path.matches("/data/app/(?:[a-zA-Z0-9_=~-]+/)?io\\.pulselab\\.agent-[a-zA-Z0-9_=~-]+/base\\.apk"))
            throw new IOException();
        // Token travels on stdin only. No file on /sdcard or /data/local/tmp.
        String cmd="shell:[ \"$(id -u)\" = 2000 ] && [ -r "+path+" ] || exit 1; "+
                   "echo READY; read -r key || exit 1; echo \"$key\" | CLASSPATH="+path+
                   " nohup app_process /system/bin io.pulselab.agent.LocalCollector "+sink+
                   " >/dev/null 2>&1 & echo STARTED";
        try (AdbStream stream=client.openStream(cmd)) {
            expect(stream,"READY");
            if (stopped) throw new IOException();
            byte[] bytes=(secret+"\n").getBytes(StandardCharsets.US_ASCII);
            stream.write(bytes,0,bytes.length);
            stream.flush();
            expect(stream,"STARTED");
        }
    }

    private static void expect(AdbStream stream, String marker) throws Exception {
        byte[] data = new byte[128];
        StringBuilder received=new StringBuilder();
        while (received.length()<512) {
            int n=stream.read(data,0,data.length);
            if (n<=0) break;
            received.append(new String(data,0,n,StandardCharsets.US_ASCII));
            if (received.indexOf(marker)>=0) return;
        }
        throw new IOException();
    }
}
