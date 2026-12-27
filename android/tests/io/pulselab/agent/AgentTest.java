package io.pulselab.agent;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

public final class AgentTest {
    private static final String KEY = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    private static final String NONCE = "fedcba9876543210fedcba9876543210";
    private static final String QUERY = "/sample?fps=89.8&cpu=12.34";
    private static final String SIGNATURE = "dbcae5785adfc0f80d3bb0d28fc36017ffe61f57470dadf4aaec826d9724d759";
    private static String send(Wire wire, String target, String headers, boolean local) throws Exception {
        String request = "GET " + target + " HTTP/1.1\r\nHost: phone\r\n" + headers + "\r\n";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        wire.serve(new ByteArrayInputStream(request.getBytes(StandardCharsets.UTF_8)), out, local);
        return out.toString("UTF-8");
    }
    private static void protocol() throws Exception {
        final int[] called = {0};
        try (Wire wire = new Wire(KEY, (source, path, local) -> {
            called[0]++;
            assert local && path.equals(QUERY);
            return "{\"msg\":\"中文\"}";
        })) {
            String headers = "X-nonce: " + NONCE + "\r\nx-SIGNATURE: " + SIGNATURE + "\r\n";
            assert send(wire, "/pair", "", true).contains("403 Forbidden");
            assert send(wire, "/frame", headers, false).contains("403 Forbidden");
            assert send(wire, QUERY + "0", headers, true).contains("403 Forbidden");
            try { send(wire, QUERY, headers + headers, true); throw new AssertionError(); }
            catch (IOException expected) {}
            try { send(wire, QUERY, "X: " + new String(new char[5000]).replace('\0', 'B') + "\r\n", true);
                  throw new AssertionError(); }
            catch (IOException expected) {}
            String result = send(wire, QUERY, headers, true);
            assert result.startsWith("HTTP/1.1 200 OK");
            assert result.contains("X-Signature: b2ee04e393959643ffc5efb1152a94261956b3411dc5baf30054e44bda335bc3\r\n");
            assert result.endsWith("Content-Length: 16\r\n\r\n{\"msg\":\"中文\"}");
            assert send(wire, QUERY, headers, false).contains("403 Forbidden");
            assert called[0] == 1;
        }
    }
    private static void battery() {
        assert Telemetry.rate(4096, 2048, 500) == 4.0;
        assert Telemetry.rate(4096, -1, 1000) == null;
        assert Telemetry.rate(1, 8, 1000) == null;
        assert Telemetry.milliamps(Integer.MIN_VALUE) == null;
        assert Telemetry.milliamps(Long.MIN_VALUE) == null;
        assert Telemetry.milliamps(-1234000) == -1234;
        assert Telemetry.current(false, 3, 688.0) == -688;
        assert Telemetry.current(false, 3, -688.0) == -688;
        assert Telemetry.current(true, 3, 688.0) == 688;
        assert Telemetry.current(null, 3, 688.0) == 688;
        assert Telemetry.current(false, 2, 688.0) == 688;
        assert Telemetry.current(false, null, 688.0) == 688;
        assert Telemetry.current(false, 3, 30001.0) == 30001;
        assert Telemetry.current(false, 3, null) == null;
        assert Math.abs(Telemetry.dischargeWatts(false, Telemetry.current(false, 3, 688.0), 4413) - 3.036144) < 1e-8;
        assert Telemetry.full(5000, null) == null;
        assert Telemetry.full(5000000, 5500.0) == null;
        assert Telemetry.full(5000000, 4900.0) == 5000;
        assert Telemetry.remaining(3178200) == 3178.2;
        assert Telemetry.dischargeWatts(true, -200.0, 3900) == null;
        assert Telemetry.dischargeWatts(null, -200.0, 3900) == null;
        assert Telemetry.dischargeWatts(false, 200.0, 3900) == null;
        assert Telemetry.dischargeWatts(false, -200.0, 1500) == null;
        assert Telemetry.dischargeWatts(false, -200.0, 3900) == 0.78;
        assert Telemetry.metric("cpu=12.34&fps=0", "fps", 960) == 0;
        assert Telemetry.metric("cpu=101&fps=60", "cpu", 100) == null;
        assert Telemetry.metric("cpu=NaN", "cpu", 100) == null;
    }
    private static void camera() {
        ByteBuffer padded = ByteBuffer.allocate(150 * 36 + 3);
        padded.position(3);
        for (int y = 0; y < 36; y++)
            for (int x = 0; x < 64; x++)
                padded.put(3 + 150 * y + 2 * x, (byte) (x + 4 * y));
        byte[] tile = Frames.thumbnail(padded, 150, 2, 64, 36);
        assert tile.length == 2304 && (tile[2303] & 255) == 203 && tile[2] == 2;
        Frames frames = new Frames();
        for (long i = 0; i < 125; i++) frames.push(i * 10_000_000L, tile);
        frames.push(49L, tile);
        assert frames.rate() == 100;
        String result = frames.drain();
        assert result.contains("\"dropped\":5") && result.contains("\"t\":50.0");
        assert result.contains("\"t\":1240.0") && !result.contains("\"t\":40.0");
        assert result.split("\"y\":").length == 121;
        assert frames.drain().endsWith("\"frames\":[]}");
        frames.reset();
        assert frames.rate() == 0 && frames.latest() == null;
    }
    public static void main(String[] args) throws Exception {
        if (!AgentTest.class.desiredAssertionStatus()) throw new IllegalStateException("Enable -ea");
        battery();
        camera();
        protocol();
        System.out.println("PulseLab JVM tests passed: battery and power, overlay values, Y-plane and frame queue, signed wire protocol.");
    }
}
