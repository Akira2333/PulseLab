package io.pulselab.agent;

import android.os.Handler;
import android.os.SystemClock;
import android.view.FrameMetrics;
import android.view.View;
import android.view.Window;

/** Passive draw count for this Activity's Window only. No redraws or polling. */
final class PageFrames {
    private Window owner;
    private Listener listener;

    /** Call on the window thread. Android delivers callbacks on the supplied looper. */
    synchronized void start(Window window, Handler worker) {
        stop();
        if (window == null || worker == null) return;
        try {
            View decor = window.peekDecorView();
            if (decor != null && decor.isAttachedToWindow() && !decor.isHardwareAccelerated()) return;
            Thread thread = worker.getLooper().getThread();
            if (!thread.isAlive()) return;
            // A distinct listener owns each window of samples. Any delayed callbacks
            // from a previous registration can only touch their old sample buffer.
            Listener next = new Listener(thread);
            window.addOnFrameMetricsAvailableListener(next, worker);
            owner = window;
            listener = next;
        } catch (RuntimeException unavailable) {
            // A detached or unsupported window has no measurable rate.
        }
    }

    /** Any thread. Null while warming up, after callback loss, or when unavailable. */
    synchronized Double rate() {
        return listener == null ? null : listener.rate();
    }

    /** Call on the window thread before shutting down the callback handler. */
    synchronized void stop() {
        Window previous = owner;
        Listener old = listener;
        owner = null;
        listener = null;
        if (previous != null && old != null) {
            try {
                previous.removeOnFrameMetricsAvailableListener(old);
            } catch (RuntimeException alreadyDetached) {
                // No current references to the old buffer remain here.
            }
        }
    }

    private static final class Listener implements Window.OnFrameMetricsAvailableListener {
        private final Thread thread;
        private final PageFrameWindow samples = new PageFrameWindow(SystemClock.elapsedRealtime());

        Listener(Thread thread) { this.thread = thread; }

        @Override public synchronized void onFrameMetricsAvailable(
                Window source, FrameMetrics metrics, int dropped) {
            // Count one delivered render report, never reuse the mutable metrics
            // object or infer a frame from the display's requested refresh rate.
            samples.report(SystemClock.elapsedRealtime(), metrics == null ? -1 : dropped);
        }

        synchronized Double rate() {
            return thread.isAlive() ? samples.rate(SystemClock.elapsedRealtime()) : null;
        }
    }
}

/** Plain JVM logic. All times are monotonic milliseconds under the listener lock. */
final class PageFrameWindow {
    private static final long WIDTH_MS = 2000;
    private final long[] times = new long[1024];
    private int first, size;
    private long cleanSince, last;

    PageFrameWindow(long now) { reset(now); }

    private void reset(long now) {
        first = size = 0;
        cleanSince = last = now;
    }

    private void advance(long now) {
        if (now < last) reset(now);
        last = now;
        // Half-open window (now - WIDTH_MS, now]. Equal timestamps represent
        // distinct reports, including several delivered in one handler turn.
        while (size > 0 && now - times[first] >= WIDTH_MS) {
            first = (first + 1) % times.length;
            size--;
        }
    }

    void report(long now, int dropped) {
        advance(now);
        if (dropped != 0 || size == times.length) {
            // Dropped callbacks are unknown measurements. Never fill gaps.
            reset(now);
            return;
        }
        times[(first + size) % times.length] = now;
        size++;
    }

    Double rate(long now) {
        advance(now);
        if (now - cleanSince < WIDTH_MS) return null;
        return size * 1000.0 / WIDTH_MS;
    }
}
