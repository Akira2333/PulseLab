package io.pulselab.agent;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.Arrays;

/** Loopback interoperability fixture. It contains no Android runtime or device data. */
public final class BridgeFixture {
    private static final Frames frames = new Frames();
    private static String answer(Wire wire, String path, boolean usb) {
        if (path.startsWith("/sample?")) {
            String query = path.substring(8);
            return "{\"fps\":" + Telemetry.metric(query, "fps", 999)
                + ",\"cpu\":" + Telemetry.metric(query, "cpu", 100) + ",\"label\":\"测试手机\"}";
        }
        if (path.equals("/camera/start")) {
            for (int i = 0; i <= 50; ++i) {
                byte[] image = new byte[Frames.WIDTH * Frames.HEIGHT];
                if (i % 2 == 0) Arrays.fill(image, 0, image.length / 2, (byte)200);
                frames.push(i * 20_000_000L, image);
            }
            return "{\"ok\":true}";
        }
        if (path.equals("/frame")) return frames.drain();
        if (path.equals("/camera/stop")) return "{\"ok\":true}";
        return "{\"ok\":false}";
    }
    public static void main(String[] args) throws Exception {
        String token = new BufferedReader(new InputStreamReader(System.in, "US-ASCII")).readLine();
        try (Wire wire = new Wire(token, BridgeFixture::answer);
            ServerSocket socket = new ServerSocket(0, 3, InetAddress.getByName("127.0.0.1"))) {
            socket.setSoTimeout(8000);
            System.out.println(socket.getLocalPort());
            for (int n = 0; n < 6; ++n) {
                try (Socket client = socket.accept()) {
                    client.setSoTimeout(2000);
                    wire.serve(client.getInputStream(), client.getOutputStream(), true);
                }
            }
        }
    }
}
