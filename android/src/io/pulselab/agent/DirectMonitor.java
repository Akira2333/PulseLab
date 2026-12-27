package io.pulselab.agent;

import android.content.Context;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Window;
import org.json.JSONObject;

/** Activity-scoped sensors. All lifecycle calls run on the window thread.
 *  Only the worker owns Sensors. Each ownership change starts a fresh history. */
final class DirectMonitor {
    private final Context app;
    private final Window window;
    private final Runnable firstSample;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final PageFrames frames = new PageFrames();
    private final Object lifecycle = new Object();
    private HandlerThread thread;
    private Handler worker;
    private long generation;
    private boolean resumed;
    private volatile Capture active;

    DirectMonitor(Context applicationContext, Window window, Runnable onFirstSample) {
        this.app = applicationContext;
        this.window = window;
        this.firstSample = onFirstSample;
    }

    void resume() {
        if (resumed) return;
        resumed = true;
        synchronized (lifecycle) {
            ++generation;
            if (thread == null) {
                thread = new HandlerThread("PulseLab page sensors");
                thread.start();
                worker = new Handler(thread.getLooper());
            }
        }
        frames.start(window, worker);
        sync(AgentService.current != null);
    }

    void pause() {
        if (!resumed) return;
        resumed = false;
        frames.stop();
        sync(true);
        // Finish unregistering on the original queue before retiring it. A
        // quick resume reuses the same queue, behind the previous cleanup.
        final long paused = generation;
        worker.post(() -> {
            synchronized (lifecycle) {
                if (generation != paused) return;
                thread.quitSafely();
                thread = null;
                worker = null;
            }
        });
    }

    void sync(boolean serviceRunning) {
        boolean needed = resumed && !serviceRunning && AgentService.current == null;
        Capture previous = active;
        if (previous != null && (!needed || previous.finished)) {
            active = null;
            main.removeCallbacks(previous.ready);
            previous.queue.removeCallbacks(previous);
            previous.queue.post(previous::stop);
        }
        if (needed && active == null) {
            Capture next = new Capture(worker);
            active = next;
            next.queue.post(next);
        }
    }

    JSONObject snapshot() {
        Capture reading = active;
        return reading != null && reading.current() ? reading.sample : new JSONObject();
    }

    PowerTrace.History history() {
        Capture reading = active;
        return reading != null && reading.current() ? reading.history : null;
    }

    Double pageRate() { return resumed ? frames.rate() : null; }

    private final class Capture implements Runnable {
        final Handler queue;
        final PowerTrace.History history = new PowerTrace.History();
        volatile JSONObject sample = new JSONObject();
        volatile boolean finished;
        private Sensors sensors;
        private boolean announced;

        Capture(Handler queue) { this.queue = queue; }

        boolean current() {
            return active == this && !finished && AgentService.current == null;
        }

        final Runnable ready = () -> {
            if (current() && firstSample != null) firstSample.run();
        };

        @Override public void run() {
            if (!current()) { stop(); return; }
            long begin = SystemClock.elapsedRealtime();
            try {
                if (sensors == null) sensors = new Sensors(app, queue);
                if (!current()) { stop(); return; }
                JSONObject next = sensors.read();
                if (!current()) { stop(); return; }
                history.add(next);
                sample = next;
                if (!announced) {
                    announced = true;
                    main.post(ready);
                }
            } catch (RuntimeException unavailable) {
                // A temporarily unavailable device API must not kill this looper.
                sample = new JSONObject();
            }
            if (!current()) { stop(); return; }
            queue.postDelayed(this, Math.max(100, 1000 - (SystemClock.elapsedRealtime() - begin)));
        }

        void stop() {
            if (finished) return;
            finished = true;
            queue.removeCallbacks(this);
            main.removeCallbacks(ready);
            if (sensors != null) {
                try { sensors.stop(); } catch (RuntimeException unavailable) {}
                sensors = null;
            }
        }
    }
}
