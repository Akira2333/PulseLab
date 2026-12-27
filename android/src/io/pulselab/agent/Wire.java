package io.pulselab.agent;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** The session and both listeners share one replay cache. No public pairing route. */
final class Wire implements AutoCloseable {
    static final int USB_PORT = 39861;
    static final int LAN_PORT = 39862;
    interface Endpoint {
        String handle(Wire source, String path, boolean usb);
    }

    private final Endpoint endpoint;
    private final SecretKeySpec key;
    private final Map<String,Boolean> used = new LinkedHashMap<String,Boolean>() {
        @Override protected boolean removeEldestEntry(Map.Entry<String,Boolean> eldest) {
            return size() > 8192;
        }
    };
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(
        2, 4, 15, TimeUnit.SECONDS, new ArrayBlockingQueue<>(8));
    private final ScheduledThreadPoolExecutor deadlines = new ScheduledThreadPoolExecutor(1);
    private volatile ServerSocket usb, lan;
    private volatile boolean closed;
    volatile String ip = "";
    volatile String error = "";
    volatile boolean online;

    Wire(String token, Endpoint endpoint) {
        if (token == null || !token.matches("[0-9a-f]{64}")) throw new IllegalArgumentException("token");
        this.key = new SecretKeySpec(token.getBytes(StandardCharsets.UTF_8), "HmacSHA256");
        this.endpoint = endpoint;
        deadlines.setRemoveOnCancelPolicy(true);
    }

    synchronized void listen(String address) {
        if (closed) return;
        error = "";
        if (usb == null || usb.isClosed()) {
            try {
                usb = open("127.0.0.1", USB_PORT, true);
            } catch (IOException | SecurityException e) {
                error = "USB 端口不可用";
            }
        }
        online = usb != null && !usb.isClosed();
        if (!address.equals(ip) || (lan != null && lan.isClosed())) {
            stopListening(lan);
            lan = null;
            ip = "";
            if (!address.isEmpty()) {
                try {
                    lan = open(address, LAN_PORT, false);
                    ip = address;
                } catch (IOException | SecurityException e) {
                    error = "局域网不可用，尝试 USB";
                }
            }
        }
    }

    private ServerSocket open(String address, int port, boolean local) throws IOException {
        ServerSocket server = new ServerSocket();
        try {
            server.setReuseAddress(true);
            server.bind(new InetSocketAddress(InetAddress.getByName(address), port), 8);
        } catch (IOException | SecurityException ex) {
            stopListening(server);
            throw ex;
        }
        new Thread(() -> {
            while (!closed && !server.isClosed()) {
                try {
                    Socket client = server.accept();
                    ScheduledFuture<?> deadline = null;
                    try {
                        // Bound read and write lifetimes even when the peer stops receiving.
                        deadline = deadlines.schedule(
                            () -> disconnect(client), 4, TimeUnit.SECONDS);
                        final ScheduledFuture<?> expiry = deadline;
                        workers.execute(() -> {
                            try {
                                client.setSoTimeout(1500);
                                serve(client.getInputStream(), client.getOutputStream(), local);
                            } catch (IOException | RuntimeException ignored) {
                                // Interrupted transfer or malformed peer. Continue accepting.
                            } finally {
                                expiry.cancel(false);
                                disconnect(client);
                            }
                        });
                    } catch (RejectedExecutionException full) {
                        if (deadline != null) deadline.cancel(false);
                        disconnect(client);
                    }
                } catch (IOException e) {
                    stopListening(server);
                }
            }
        }, "PulseLab-" + port).start();
        return server;
    }

    private static void disconnect(Socket socket) {
        try { socket.close(); } catch (IOException ignored) {}
    }
    private static void stopListening(ServerSocket socket) {
        if (socket != null) try { socket.close(); } catch (IOException ignored) {}
    }

    private byte[] mac(byte[] first, byte[] second) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(key);
            mac.update(first);
            return mac.doFinal(second);
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private static String hex(byte[] bytes) {
        final String digits = "0123456789abcdef";
        StringBuilder out = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) out.append(digits.charAt((b & 255) >>> 4)).append(digits.charAt(b & 15));
        return out.toString();
    }

    private boolean accept(String path, String nonce, String signature) {
        if (nonce == null || !nonce.matches("[0-9a-f]{32}") ||
            signature == null || !signature.matches("[0-9a-f]{64}")) return false;
        String expected = hex(mac((path + "\n").getBytes(StandardCharsets.UTF_8), nonce.getBytes(StandardCharsets.UTF_8)));
        if (!MessageDigest.isEqual(expected.getBytes(StandardCharsets.US_ASCII),
                signature.getBytes(StandardCharsets.US_ASCII))) return false;
        synchronized (used) { return used.put(nonce, Boolean.TRUE) == null; }
    }

    private static String headers(InputStream stream) throws IOException {
        InputStream in = new BufferedInputStream(stream, 1024);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        int tail = 0;
        for (int n = 0; n < 4096; n++) {
            int c = in.read();
            if (c < 0 || c > 127 || c == 0) throw new IOException("headers");
            tail = (tail << 8) | c;
            if (tail == 0x0d0a0d0a) return bytes.toString("US-ASCII");
            bytes.write(c);
        }
        throw new IOException("headers too long");
    }

    void serve(InputStream request, OutputStream response, boolean local) throws IOException {
        String[] lines = headers(request).trim().split("\r\n");
        String[] verb = lines[0].split(" ");
        if (verb.length != 3 || !"GET".equals(verb[0]) || !verb[1].startsWith("/") ||
                verb[1].length() > 180 || !verb[2].matches("HTTP/1\\.[01]")) {
            throw new IOException("request");
        }
        String path = verb[1], nonce = null, signature = null;
        for (int i = 1; i < lines.length; i++) {
            int colon = lines[i].indexOf(':');
            if (colon < 1) throw new IOException("header");
            String name = lines[i].substring(0, colon).trim().toLowerCase(Locale.ROOT);
            if ("x-nonce".equals(name)) {
                if (nonce != null) throw new IOException("nonce");
                nonce = lines[i].substring(colon + 1).trim();
            } else if ("x-signature".equals(name)) {
                if (signature != null) throw new IOException("signature");
                signature = lines[i].substring(colon + 1).trim();
            }
        }
        String head;
        byte[] body;
        if (closed || !accept(path, nonce, signature)) {
            head = "HTTP/1.1 403 Forbidden\r\n";
            body = "{}".getBytes(StandardCharsets.US_ASCII);
        } else {
            body = endpoint.handle(this, path, local).getBytes(StandardCharsets.UTF_8);
            if (closed) return;
            head = "HTTP/1.1 200 OK\r\nX-Signature: " +
                hex(mac(nonce.getBytes(StandardCharsets.UTF_8), body)) + "\r\n";
        }
        head += "Content-Type: application/json; charset=utf-8\r\nCache-Control: no-store\r\n" +
            "Connection: close\r\nContent-Length: " + body.length + "\r\n\r\n";
        response.write(head.getBytes(StandardCharsets.US_ASCII));
        response.write(body);
        response.flush();
    }

    @Override public synchronized void close() {
        closed = true;
        online = false;
        stopListening(usb);
        stopListening(lan);
        workers.shutdown();
        deadlines.shutdown();
    }
}
