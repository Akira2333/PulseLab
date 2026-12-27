package io.pulselab.agent;

/** Presentation choices shared by the monitor, floating window and notification. */
final class OverlayPolicy {
    static final String SHOW = "show";
    static final String OPACITY = "overlay_opacity";
    static final String COMPACT = "overlay_compact";
    static final int MIN_OPACITY = 25;
    static final int DEFAULT_OPACITY = 90;

    private OverlayPolicy() {}

    static int opacity(int value) {
        return Math.max(MIN_OPACITY, Math.min(100, value));
    }

    static int position(int value, int screen, int size) {
        return Math.max(0, Math.min(value, screen - size));
    }

    static boolean visible(boolean enabled, boolean permitted, boolean foreground, boolean testing,
                           boolean camera, boolean unlocked, boolean pairing) {
        return enabled && permitted && !foreground && !testing && !camera && unlocked && !pairing;
    }

    static String waiting(String stage, boolean paused, boolean connected, boolean desktop, boolean allowed) {
        if (desktop) return "等待电脑呈现帧";
        if (paused) return "已暂停";
        if (!connected) return allowed ? "待配对或连接" : "本机采集已关";
        switch (stage) {
            case "focus": return "等待前台应用";
            case "switch": return "正在切换应用";
            case "baseline": return "正在建立基线";
            case "list_unavailable": return "图层列表不可读";
            case "no_layer": return "等待可用图层";
            case "latency_unavailable": return "时间戳不可读";
            case "no_present": return "等待新画面";
            default: return "等待呈现帧";
        }
    }

    // System CPU or memory alone cannot satisfy a frame preview request.
    static long missingSince(long previous, long now, boolean preview, boolean hasFrame) {
        if (!preview || hasFrame) return 0;
        return previous == 0 ? now : previous;
    }

    static boolean fallback(long since, long now) {
        return since > 0 && now - since >= 5000;
    }
}
