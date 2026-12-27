package io.pulselab.agent;

import java.util.Arrays;
import java.util.Collections;

/** Offline main. Compile against LocalSignals.class from the collector source.
 * No Android runtime, shell, device or sensor access is required to run these tests. */
public final class LocalSignalsTest {
    private static void require(boolean valid, String name) {
        if (!valid) throw new AssertionError(name);
    }

    private static void approx(Double actual, double expected, String name) {
        require(actual != null && Math.abs(actual - expected) < 0.0001, name);
    }

    private static String latency(long... stamps) {
        StringBuilder data = new StringBuilder("8333333\n");
        for (long t : stamps) data.append("0\t").append(t).append("\t0\n");
        return data.toString();
    }

    private static void layers() {
        String expected = "com.android.settings";
        String current = "mCurrentFocus=Window{59be6d3 u0 com.android.settings/com.android.settings.SubSettings}";
        String stale = "mFocusedApp=ActivityRecord{abc u0 demo.other/.Screen}";
        require(expected.equals(LocalSignals.focus(stale + "\n" + current)), "current priority");
        require(LocalSignals.focus("mCurrentFocus=null\n" + stale) == null, "lock screen");
        require("demo.other".equals(LocalSignals.focus(stale)), "fallback");
        require(LocalSignals.focus("mCurrentFocus=Window{u0 bad;id/.Activity}") == null, "malformed package");
        String vri = "VRI-com.android.settings/.Settings$SubSettings#816";
        String main = "SurfaceView[com.android.settings/.Game](BLAST)#820";
        String window = "59be6d3 com.android.settings/.Settings#815";
        String data = "RequestedLayerState{" + vri + " parentId=2}\n" + window + "\n"
            + "Background for " + main + "\nActivityRecord{com.android.settings/.Settings}\n"
            + "SurfaceView[com.android.settings.extra/.Game](BLAST)#999";
        require(vri.equals(LocalSignals.layer(data, expected, Collections.<String>emptySet())), "VRI and nested class");
        String activity = "VRI-com.android.settings/.SubSettings#831";
        java.util.Set<String> previous = new java.util.HashSet<>();
        String list = activity + "\n" + data;
        require(LocalSignals.alternative(list, expected, previous, LocalSignals.component(current), activity) == null,
            "do not use an unrelated stale Activity during warm-up");
        require(previous.isEmpty() && activity.equals(LocalSignals.layer(list, expected, previous,
            LocalSignals.component(current))), "retry an initially empty VRI on the next poll");
        require(activity.equals(LocalSignals.layer(activity + "\n" + data + "\n" + main, expected,
                Collections.<String>emptySet(), LocalSignals.component(current))), "same app, new Activity");
        require(main.equals(LocalSignals.layer(data + "\n" + main, expected, Collections.<String>emptySet())), "game surface");
        require(window.equals(LocalSignals.layer(data, expected, Collections.singleton(vri))), "fallback to window");
        require(LocalSignals.layer(data, "com.android.set", Collections.<String>emptySet()) == null, "no prefix match");
        require(LocalSignals.layer("VRI-com.android.settings/.Settings;id",expected,Collections.<String>emptySet()) == null, "reject command syntax");
    }

    private static String task(long birth,long user,long kernel) {
        String[] fields = new String[20];
        Arrays.fill(fields, "0");
        fields[0] = "R";
        fields[11] = Long.toString(user);
        fields[12] = Long.toString(kernel);
        fields[19] = Long.toString(birth);
        return "734 (child name) ) " + String.join(" ", fields);
    }

    private static void counters() {
        String first = "cpu 100 0 50 850 0 0 0 0 5 0";
        String next = "cpu 150 0 80 900 20 0 0 0 99 0";
        LocalSignals s = new LocalSignals();
        require(s.cpu(first) == null, "cpu baseline");
        approx(s.cpu(next), 80.0 / 1.5, "idle includes iowait, excludes guest ticks");
        require(s.cpu(first) == null, "decreasing counters");
        require(s.cpu(null) == null && s.cpu(next) == null, "permission loss resets baseline");
        approx(LocalSignals.percent("  23.5 %"), 23.5, "gpu percent");
        require(LocalSignals.percent("100.1%") == null, "invalid percent");
        require(s.busy("0 0",0) == null && s.gpuAt() < 0, "no data cannot mean 0%");
        approx(s.busy("  37468 1001079", 0), 100.0 * 37468 / 1001079, "kgsl");
        approx(s.busy("0 0", 500),100.0 * 37468 / 1001079,"cached positive-duration interval");
        require(s.gpuAt()==0,"invalid interval does not refresh timestamp");
        approx(s.busy("100 200", 1000), 100.0 * 37568 / 1001279, "weighted window");
        approx(s.busy("0 0", 2000),50,"expired first interval");
        require(s.busy("0 0", 3000)==null && s.gpuAt()<0,"entire window expired");
        approx(s.busy("0 100", 3100), 0, "old GPU samples expire");
        require(s.busy("20 1", 4000) == null, "impossible busy ratio");
        require(s.appCpu(LocalSignals.task("734", task(77, 100, 40)),first) == null, "app baseline");
        approx(s.appCpu(LocalSignals.task("734", task(77, 105, 50)),next),10, "app main process CPU");
        require(s.appCpu(LocalSignals.task("734", task(99, 111, 50)),next) == null, "PID reused");
        require(LocalSignals.task("735", task(77, 100, 40)) == null, "pid mismatch");
        require(LocalSignals.task("734", "734 (bad) R 2") == null, "truncated stat");
        approx(LocalSignals.pss("** MEMINFO in pid 734 [org.test] **\n TOTAL PSS: 15360  TOTAL RSS: 19000","734","org.test"),15,"PSS in MiB");
        require(LocalSignals.pss("MEMINFO in pid 735 [org.test]\n TOTAL 15360","734","org.test") == null,"wrong PSS owner");
        approx(LocalSignals.brightness(" mScreenBrightness=0.417"),41.7,"brightness");
        require(LocalSignals.brightness("mScreenBrightness=127") == null,"unscaled brightness rejected");
    }

    private static void frames() {
        LocalSignals s = new LocalSignals();
        require(!s.present("16666666\n"), "empty frame history");
        long t = 1000000000L;
        require(s.present(latency(0,t,Long.MAX_VALUE)) && s.fps == null, "first snapshot");
        require(s.present(latency(0,t,Long.MAX_VALUE)), "stationary");
        approx(s.fps, 0, "stationary zero");
        require(s.ft == null && s.low == null, "stationary no synthetic interval");
        s.present(latency(t,t+2000000000L,t+2010000000L));
        approx(s.fps,100,"do not count a previously reported static gap twice");
        s.resetFrames();
        s.present(latency(t));
        long[] stamps = new long[101];
        stamps[0]=t;
        for(int i=1;i<stamps.length;i++) stamps[i]=stamps[i-1]+(i==42?100000000:10000000);
        s.present(latency(stamps));
        approx(s.fps,100000.0/1090,"100 intervals");
        approx(s.ft,10.9,"mean frame time");
        approx(s.low,10,"1% low by slowest interval");
        s.present(latency(3000000000L,3010000000L,3010000000L,3020000000L));
        approx(s.fps,100,"ring wrap only visible intervals and deduplication");
        require(s.low == null,"ring gap clears low history");
        s.present(latency(t));
        require(s.fps == null && s.haveBaseline(),"timestamp rollback");
        s.resetFrames();
        require(s.fps == null && s.low == null && !s.haveBaseline(),"layer switch");
        require(!s.present(latency(0,Long.MAX_VALUE)),"sentinels are not frames");
    }

    private static void twins() {
        String name="SurfaceView[com.example.game/.Main](BLAST)#";
        String current=name+"805", spare=name+"806", vri="VRI-com.example.game/.Main#807";
        String both=current+"\nRequestedLayerState{"+spare+" parentId=55}\n"+vri;
        require(spare.equals(LocalSignals.sibling(both,current)),"same render target, different id");
        require(LocalSignals.sibling(both+"\n"+name+"808",current)==null,"ambiguous extra targets");
        require(LocalSignals.sibling(spare,current)==null,"original vanished");
        LocalSignals primary = new LocalSignals();
        LocalTwin probe = new LocalTwin();
        long t=1000000000L;
        primary.present(latency(t));
        primary.present(latency(t));
        probe.scan(current+"\n"+vri,current);
        for(int i=0;i<5;i++) {
            require(probe.request(primary,1000*i)==null,"single stationary SurfaceView ignores UI layer");
            approx(primary.fps,0,"static without spare stays zero");
        }
        probe.scan(both,current);
        require(probe.request(primary,5000)==null,"one static poll does not trigger extra dump");
        require(spare.equals(probe.request(primary,6000)),"two consecutive static readings");
        require(!probe.accept(primary,latency(t,t+10000000),6000),"one snapshot cannot prove movement");
        approx(primary.fps,0,"one stale ring keeps zero");
        require(spare.equals(probe.request(primary,7000)),"verify again");
        require(!probe.accept(primary,latency(t,t+10000000),7000),"stationary spare rejected");
        require(probe.request(primary,8000)==null,"retry backoff");
        require(spare.equals(probe.request(primary,15000)),"recheck after backoff");
        require(!probe.accept(primary,latency(t,t+10000000),15000),"new baseline required");
        probe.scan(both,current);
        require(spare.equals(probe.request(primary,16000)),"same sibling remains eligible");
        require(probe.accept(primary,latency(t+10000000,t+20000000,t+30000000),16000),"verified increasing timestamps");
        approx(primary.fps,100,"only new intervals are counted");
        require(primary.low==null,"no 1% low inherited from old surface");
        primary.present(latency(t+30000000,t+40000000));
        approx(primary.fps,100,"continue from verified surface's baseline");
        probe.scan(both,current);
        require(probe.request(primary,20000)==null,"moving primary needs no secondary sample");
    }

    public static void main(String[] args) {
        layers();
        counters();
        frames();
        twins();
        System.out.println("PASS LocalSignals");
    }
}
