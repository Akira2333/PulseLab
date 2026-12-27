package io.pulselab.agent;

import java.nio.ByteBuffer;
import java.util.ArrayDeque;
import java.util.Base64;

/** A bounded, destructive-read queue. Each image is 2,304 bytes before encoding. */
final class Frames {
    static final int WIDTH = 64, HEIGHT = 36, LIMIT = 120;
    static final class Frame {
        final long nanos;
        final byte[] data;
        Frame(long nanos, byte[] data) { this.nanos = nanos; this.data = data; }
    }
    private ArrayDeque<Frame> pending = new ArrayDeque<>();
    private final ArrayDeque<Long> recent = new ArrayDeque<>();
    private int discarded;
    private volatile Frame latest;

    /** Average 4x4 subpixels per tile. Handle padded rows, pixel strides and non-zero offsets. */
    static byte[] thumbnail(ByteBuffer plane, int rowStride, int pixelStride, int width, int height) {
        byte[] result = new byte[WIDTH * HEIGHT];
        int offset = plane.position();
        for (int j = 0; j < HEIGHT; ++j) {
            for (int i = 0; i < WIDTH; ++i) {
                int total = 0;
                for (int y = 1; y < 8; y += 2) {
                    int row = offset + ((8 * j + y) * height / (HEIGHT * 8)) * rowStride;
                    for (int x = 1; x < 8; x += 2) {
                        int col = (8 * i + x) * width / (WIDTH * 8);
                        total += plane.get(row + col * pixelStride) & 255;
                    }
                }
                result[WIDTH * j + i] = (byte)((total + 8) / 16);
            }
        }
        return result;
    }

    synchronized void push(long nanos, byte[] data) {
        if (data.length != WIDTH * HEIGHT || (latest != null && nanos <= latest.nanos)) return;
        if (pending.size() >= LIMIT) {
            pending.removeFirst();
            discarded++;
        }
        pending.addLast(latest = new Frame(nanos, data));
        recent.addLast(nanos);
        while (recent.size() > LIMIT || nanos - recent.peekFirst() > 1_000_000_000L)
            recent.removeFirst();
    }

    Frame latest() { return latest; }

    synchronized double rate() {
        if (recent.size() < 2) return 0;
        return (recent.size() - 1) * 1e9 / (recent.peekLast() - recent.peekFirst());
    }

    synchronized void reset() {
        pending.clear();
        recent.clear();
        discarded = 0;
        latest = null;
    }

    String drain() {
        final ArrayDeque<Frame> frames;
        final int drops;
        synchronized (this) {
            frames = pending;
            pending = new ArrayDeque<>();
            drops = discarded;
            discarded = 0;
        }
        StringBuilder sb = new StringBuilder(96 + frames.size() * 3120);
        sb.append("{\"ok\":true,\"width\":").append(WIDTH).append(",\"height\":").append(HEIGHT)
            .append(",\"dropped\":").append(drops).append(",\"frames\":[");
        boolean first = true;
        Base64.Encoder encoder = Base64.getEncoder();
        for (Frame frame : frames) {
            if (!first) sb.append(',');
            sb.append("{\"t\":").append(frame.nanos / 1000000.0);
            sb.append(",\"y\":\"").append(encoder.encodeToString(frame.data)).append("\"}");
            first = false;
        }
        return sb.append("]}").toString();
    }
}
