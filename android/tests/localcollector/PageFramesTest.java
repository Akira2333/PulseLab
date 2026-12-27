package io.pulselab.agent;

/** JVM-only tests. The counter class has no dependency on the Android runtime. */
public final class PageFramesTest {
    private static void check(Double actual, Double expected, String name) {
        if (expected == null ? actual != null : !expected.equals(actual))
            throw new AssertionError(name + ": expected " + expected + ", got " + actual);
    }

    public static void main(String[] args) {
        PageFrameWindow idle = new PageFrameWindow(400);
        check(idle.rate(2399), null, "warm-up");
        check(idle.rate(2400), 0.0, "static page");
        idle.report(2450, 0);
        idle.report(2450, 0);
        idle.report(2550, 0);
        check(idle.rate(2550), 1.5, "count delivered reports, including simultaneous ones");
        check(idle.rate(4449), 1.5, "last millisecond before expiry");
        check(idle.rate(4450), 0.5, "expire left boundary");
        check(idle.rate(4550), 0.0, "stopped drawing");

        PageFrameWindow live = new PageFrameWindow(0);
        for (int i = 1; i <= 2400; i++) {
            long t = i * 1000L / 120;
            live.report(t, 0);
            if (i % 120 == 0 && i >= 240) check(live.rate(t), 120.0, "rolling and wraparound");
        }
        live.report(20001, 3);
        check(live.rate(20001), null, "dropped callback");
        live.report(21000, 0);
        check(live.rate(22000), null, "loss still intersects window");
        check(live.rate(22001), 0.5, "clean full window after loss");
        live.report(22100, 1);
        live.report(23100, 2);
        check(live.rate(24100), null, "each loss restarts warm-up");
        check(live.rate(25100), 0.0, "idle after loss");
        live.report(25200, -1);
        check(live.rate(25201), null, "invalid report");
        check(live.rate(100), null, "clock rollback");
        check(live.rate(2100), 0.0, "clock recovery");

        PageFrameWindow burst = new PageFrameWindow(0);
        for (int i = 0; i < 1025; i++) burst.report(2000, 0);
        check(burst.rate(2000), null, "overflow is missing, never a clipped rate");
        check(burst.rate(4000), 0.0, "overflow recovery");
        PageFrameWindow fresh = new PageFrameWindow(4000);
        burst.report(4500, 0);
        check(fresh.rate(4500), null, "new listener warm-up");
        check(fresh.rate(6000), 0.0, "late report stays in previous session");
        System.out.println("PageFramesTest passed");
    }
}
