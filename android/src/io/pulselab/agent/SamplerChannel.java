package io.pulselab.agent;

import android.os.SystemClock;
import java.io.BufferedInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.concurrent.atomic.AtomicLong;
import org.json.JSONObject;

/** One authenticated collector, an ephemeral IPv4 loopback port and bounded responses. */
final class SamplerChannel implements AutoCloseable {
    private final AgentService owner;
    private final String token;
    private final AtomicLong frameSamples = new AtomicLong();
    private volatile ServerSocket server;
    private volatile Peer active;
    private volatile boolean closed;
    private volatile String diagnostic = "等待本机通道";

    SamplerChannel(AgentService service) {
        owner = service;
        byte[] secret = new byte[32];
        new SecureRandom().nextBytes(secret);
        StringBuilder hex = new StringBuilder(64);
        for (byte value : secret) {
            hex.append(Character.forDigit((value & 255) >>> 4, 16));
            hex.append(Character.forDigit(value & 15, 16));
        }
        token = hex.toString();
        new Thread(this::listen, "PulseLab local listener").start();
    }

    String activation() {
        ServerSocket socket = server;
        if (closed || socket == null || socket.isClosed() || !owner.localEnabled())
            return "{\"ok\":false,\"error\":\"本机采集未启用或未就绪\"}";
        JSONObject credentials = new JSONObject();
        Sensors.put(credentials, "port", socket.getLocalPort());
        Sensors.put(credentials, "token", token);
        return credentials.toString();
    }

    private void listen() {
        while (!closed) {
            ServerSocket listener = null;
            try {
                listener = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"));
                server = listener;
                diagnostic = "跨应用呈现帧率需要系统调试授权";
                while (!closed) accept(listener.accept());
            } catch (IOException | RuntimeException unavailable) {
                if (!closed) diagnostic = "本机通道不可用，正在重试";
            } finally {
                server = null;
                if (listener != null) {
                    try { listener.close(); } catch (IOException ignored) {}
                }
            }
            if (!closed) SystemClock.sleep(3000);
        }
    }

    private void accept(Socket socket) {
        boolean retained = false;
        try {
            socket.setSoTimeout(1500);
            socket.setTcpNoDelay(true);
            if (!LocalAuth.server(socket, token)) return;
            socket.setSoTimeout(4000);
            synchronized (this) {
                if (!closed && owner.localEnabled() && active == null) {
                    Peer client = new Peer(socket);
                    active = client;
                    diagnostic = "正在接收本机采样";
                    new Thread(client, "PulseLab local sampler").start();
                    retained = true;
                }
            }
            if (!retained) command(socket, "STOP");
        } catch (IOException | RuntimeException problem) {
            if (active == null) diagnostic = "本机连接失败";
        } finally {
            if (!retained) discard(socket);
        }
    }

    private static void discard(Socket socket) {
        try { socket.close(); } catch (IOException ignored) {}
    }

    private static void command(Socket socket, String value) throws IOException {
        OutputStream out = socket.getOutputStream();
        out.write((value + "\n").getBytes(StandardCharsets.UTF_8));
        out.flush();
    }

    private static String line(InputStream input, long start) throws IOException {
        byte[] bytes = new byte[4096];
        for (int i = 0; i < bytes.length; i++) {
            int c = input.read();
            if (c < 0 || SystemClock.elapsedRealtime() - start > 4500)
                throw new IOException("local sample timed out");
            if (c == '\n') return new String(bytes, 0, i, StandardCharsets.UTF_8);
            bytes[i] = (byte)c;
        }
        throw new IOException("local sample too long");
    }

    private final class Peer implements Runnable {
        final Socket socket;
        volatile boolean stopping;
        volatile long lastResponse;
        volatile long emptySince;
        volatile LiveReadings latest;
        int revision;
        Peer(Socket socket) { this.socket = socket; }

        synchronized void signal(boolean stop) {
            stopping |= stop;
            ++revision;
            if (stopping || !owner.localDemand()) {
                latest = null;
                emptySince = 0;
            }
            notifyAll();
        }

        @Override public void run() {
            try {
                InputStream in = new BufferedInputStream(socket.getInputStream(), 1024);
                while (!closed && !stopping && owner.localEnabled()) {
                    int generation;
                    synchronized (this) { generation = revision; }
                    long start = SystemClock.elapsedRealtime();
                    boolean poll = owner.localDemand();
                    int interval = poll ? owner.previewMs() : 1000;
                    if (!poll) {
                        latest = null;
                        emptySince = 0;
                    }
                    command(socket, poll ? "POLL " + interval : "IDLE");
                    JSONObject packet = new JSONObject(line(in, start));
                    long now = SystemClock.elapsedRealtime();
                    LiveReadings reading = poll ? new LiveReadings(packet, now) : null;
                    synchronized (this) {
                        if (stopping || closed) break;
                        lastResponse = now;
                        if (generation != revision) continue;
                        latest = poll && owner.localDemand() ? reading : null;
                        // Count accepted local FPS packets once, including real
                        // zero-rate samples. UI reads and IDLE replies never count.
                        boolean hasFrame = latest != null && latest.localFrame();
                        if (hasFrame) frameSamples.incrementAndGet();
                        emptySince = OverlayPolicy.missingSince(emptySince, now, latest != null, hasFrame);
                        if (latest != null) owner.sampleReady();
                        long remaining = interval - (SystemClock.elapsedRealtime() - start);
                        wait(Math.max(25, remaining));
                    }
                }
            } catch (Exception disconnected) {
                // The collector can reconnect after a lost or malformed response.
            } finally {
                if (stopping || closed || !owner.localEnabled()) {
                    try { command(socket, "STOP"); } catch (IOException | RuntimeException ignored) {}
                }
                discard(socket);
                synchronized (SamplerChannel.this) {
                    if (active == this) {
                        active = null;
                        diagnostic = stopping ? "本地采集已停止" : "本机采样器已断开，等待重新连接";
                    }
                }
            }
        }
    }

    boolean capable() {
        ServerSocket listener = server;
        return listener != null && !listener.isClosed() && !closed;
    }
    boolean connected() {
        Peer peer = active;
        return peer != null && !peer.stopping && peer.lastResponse > 0
                && SystemClock.elapsedRealtime() - peer.lastResponse < 9500;
    }
    LiveReadings reading() {
        Peer peer = active;
        return peer != null && !peer.stopping ? peer.latest : null;
    }
    long sequence() { return frameSamples.get(); }
    boolean empty() {
        Peer peer = active;
        if (peer == null || peer.stopping) return false;
        long since = peer.emptySince;
        return OverlayPolicy.fallback(since, SystemClock.elapsedRealtime());
    }
    String message() {
        if (!owner.localEnabled()) return "已停用本机采集";
        if (owner.desktopHeld()) return "电脑正式采集中，本机采样已暂停";
        if (!connected()) return diagnostic;
        if (empty()) return "本机呈现帧持续缺测，可连接电脑复核";
        return owner.wantsPreview() ? "本机采样器已连接" : "本机采样器待机";
    }
    void endLocal() {
        Peer peer = active;
        if (peer!=null) peer.signal(true);
    }

    void changed() {
        Peer peer = active;
        if (peer != null) peer.signal(!owner.localEnabled());
    }

    @Override public void close() {
        closed = true;
        Peer peer = active;
        if (peer != null) peer.signal(true);
        ServerSocket listener = server;
        if (listener != null) {
            try { listener.close(); } catch (IOException ignored) {}
        }
    }
}
