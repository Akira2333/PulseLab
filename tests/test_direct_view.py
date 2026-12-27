"""Host-only checks for the Android foreground readout. No ADB or hardware."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android/src/io/pulselab/agent"


def source(name):
    return (SRC / (name + ".java")).read_text(encoding="utf-8-sig")


def method(text, name):
    """Extract one ordinary Java method, ignoring braces in strings/comments."""
    match = re.search(r"\b" + re.escape(name) + r"\s*\([^{};]*\)\s*\{", text)
    if not match:
        raise AssertionError("Missing method " + name)
    depth = 1
    body = text[match.end():]
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/|[{}]', body):
        depth += (token[0] == "{") - (token[0] == "}")
        if depth == 0:
            return body[:token.start()]
    raise AssertionError("Unclosed method " + name)


class DirectReadoutTests(unittest.TestCase):
    def test_basic_hardware_fields_are_independent_of_frame_telemetry(self):
        sensors = source("Sensors")
        read = method(sensors, "read")
        if "read(true)" in read:
            read = method(sensors.replace("read()", "readDefault()"), "read")
        keys = set(re.findall(r'\bput\(\s*data,\s*"(\w+)"', read))
        self.assertTrue({"elapsed_ms", "refresh_hz", "cpu_mhz", "power_w",
                         "voltage_mv", "current_ma", "battery_c", "battery_pct",
                         "available_mb"} <= keys)
        self.assertFalse(keys.intersection({"fps","ft","low","appcpu","pss"}))
        self.assertIn("getRefreshRate()", read)
        self.assertIn("Telemetry.dischargeWatts(", read)
        self.assertNotIn("AgentService", read)
        self.assertNotIn("SelfActivation", read)

    def test_sensor_cleanup_releases_subscriptions(self):
        stop = method(source("Sensors"), "stop")
        self.assertIn("unregisterListener(", stop)
        self.assertIn("unregisterReceiver(", stop)

    def test_public_readouts_keep_clock_display_and_fps_units_separate(self):
        rows = re.findall(r'new Readout\("([^"]+)",\s*"[^"]+",\s*"([^"]*)"', source("Readout"))
        fields = dict(rows)
        self.assertEqual(len(fields), len(rows))
        self.assertEqual(fields["refresh_hz"], "Hz")
        self.assertEqual(fields["cpu_mhz"], "MHz")
        self.assertEqual(fields["cpu"], "%")
        self.assertEqual(fields["fps"], "FPS")
        self.assertEqual(fields["ft"], "ms")
        self.assertEqual(fields["power_w"], "W")

    def test_current_window_draw_count_cannot_be_published_as_application_fps(self):
        page = source("PageFrames")
        self.assertIn("implements Window.OnFrameMetricsAvailableListener", page)
        self.assertIn(".addOnFrameMetricsAvailableListener(", page)
        self.assertIn(".removeOnFrameMetricsAvailableListener(", page)
        self.assertNotRegex(page, r"getRefreshRate\(|Choreographer|\.invalidate\(|postInvalidate")
        self.assertNotRegex(page, r"JSONObject|LiveReadings|SurfaceFlinger|AgentService")
        for target in ("Sensors","LiveReadings","Overlay","LocalCollector","SamplerChannel"):
            self.assertNotIn("PageFrames", source(target), target)

    def test_main_activity_has_a_direct_sensor_and_history_path(self):
        main = source("MainActivity")
        display = re.sub(r"\s+", "", method(main, "refreshDisplay"))
        self.assertIn("new DirectMonitor(", main)
        self.assertIn("direct.resume()", method(main, "onResume"))
        self.assertIn("direct.pause()", method(main, "onPause"))
        self.assertLess(display.index("direct.sync(monitoring)"), display.index("direct.snapshot()"))
        self.assertIn("monitoring?service.snapshot():direct.snapshot()", display)
        self.assertIn("monitoring?service.powerHistory:direct.history()", display)
        self.assertNotIn("startForegroundService(", display)
        monitor = source("DirectMonitor")
        self.assertNotRegex(monitor, r"\b(?:startForegroundService|startService|bindService)\s*\(")
        self.assertNotRegex(monitor, r'"(?:fps|ft|low|preview_source|appcpu|gpu)"')

    def test_automatic_service_start_requires_authorization_and_no_explicit_stop(self):
        resume = re.sub(r"\s+", "", method(source("MainActivity"),"onResume"))
        self.assertIn("direct.resume()", resume)
        if "startForegroundService(" in resume:
            guarded = resume.split("startForegroundService(",1)[0]
            self.assertIn("SelfActivation.paired(this)", guarded)
            self.assertIn("SelfActivation.enabled(this)", guarded)
            self.assertIn("!prefs.getBoolean(AgentService.STOPPED,false)", guarded)

    def test_same_second_history_change_invalidates_old_power_curve(self):
        code = re.sub(r"\s+", "",method(source("PowerTrace"),"update"))
        self.assertLess(code.index("source!=lastSource"),code.index("source.copy("))
        self.assertLess(code.index("lastSecond=Long.MIN_VALUE"),code.index("source.copy("))

    def test_page_rate_is_ui_only(self):
        main = source("MainActivity")
        self.assertIn("direct.pageRate()", main)
        self.assertIn("本页绘制", main)
        self.assertNotRegex(main, r'(?:\.put\(|put\([^,]+,)\s*"(?:fps|ft|low)"')
        for target in ("Readout","Overlay","LiveReadings","AgentService"):
            self.assertNotIn("pageRate()", source(target), target)
            self.assertNotIn("DirectMonitor", source(target), target)

    def test_an_expired_desktop_session_cannot_suppress_basic_load_forever(self):
        service = re.sub(r"\s+", "", source("AgentService"))
        self.assertIn("sensors.read(!isOnline()&&!desktopHeld()", service)
        self.assertIn("LiveReadings.snapshot(local,desktop,isOnline()||held?session:null,", service)

    def test_basic_overlay_honors_user_selection_and_only_skips_unavailable_loads(self):
        overlay = re.sub(r"\s+", "", method(source("Overlay"), "refresh"))
        self.assertIn("MainActivity.isShowing()", overlay)
        self.assertLess(overlay.index("!reading.selected(prefs)"),overlay.index("rows.append("))
        self.assertIn("basic&&sample.isNull(reading.key)", overlay)
        self.assertNotIn("getRefreshRate(", overlay)

    def test_pausing_discards_old_previews_but_keeps_the_connection_and_timed_recordings(self):
        service = re.sub(r"\s+", "", source("AgentService"))
        self.assertIn("if(paused&&hold<0)return", service)
        self.assertIn("desktop=(paused||heldUntil!=0)&&!held?null:live", service)
        self.assertIn("(!channel.connected()||paused)", service)
        self.assertIn("paused", method(source("AgentService"), "wantsPreview"))
        toggle = method(source("AgentService"), "togglePause")
        self.assertIn("desktopHeld()", toggle)
        self.assertIn("live = null", toggle)
        self.assertNotRegex(toggle, r"stopService|endLocal|channel.close|\.signal\(true\)")
        self.assertIn('"IDLE"', source("SamplerChannel"))

    def test_pair_confirmation_requires_a_new_receipt_not_just_old_preferences(self):
        coordinator = source("SelfActivation")
        ack = method(coordinator, "result")
        self.assertLess(ack.index("m.arg1!=1"), ack.index("++pairingReceipts"))
        self.assertLess(ack.index("op==SelfWorker.PAIR"), ack.index("++pairingReceipts"))
        self.assertEqual(coordinator.count("++pairingReceipts"), 1)
        panel = source("SelfPanel")
        self.assertIn("SelfActivation.pairingReceipts() != previousReceipt", panel)
        self.assertIn("portText.isEmpty() ? 0", panel)

    def test_old_permission_callbacks_cannot_restart_stopped_service(self):
        self.assertIn("overlayStopVersion == AgentService.stopVersion(this)", source("MainActivity"))
        self.assertIn("AgentService.stopVersion(app) != version", source("SelfPanel"))
        self.assertIn("putLong(STOP_VERSION,stopVersion(this)+1)", source("AgentService"))
        self.assertIn("putLong(AgentService.STOP_VERSION", source("MainActivity"))


def jdk_tools():
    """Resolve the JDK through JAVA_HOME or PATH."""
    suffix = ".exe" if os.name == "nt" else ""
    search = []
    if os.getenv("JAVA_HOME"):
        search.append(Path(os.environ["JAVA_HOME"]) / "bin")
    if shutil.which("javac"):
        search.append(Path(shutil.which("javac")).parent)
    for folder in search:
        java, javac = [folder / (name + suffix) for name in ("java","javac")]
        if java.is_file() and javac.is_file():
            return str(java), str(javac)
    raise unittest.SkipTest("JDK required for the JVM lifecycle harness")


STUBS = {
    "android.content.Context": """
        public class Context {
            public Context getApplicationContext() { return this; }
        }""",
    "android.os.SystemClock": """
        public class SystemClock {
            public static long now;
            public static long elapsedRealtime() { return now; }
            public static void sleep(long ignored) { throw new AssertionError("unexpected sleep"); }
        }""",
    "android.os.Looper": """
        import java.util.ArrayList;
        public class Looper {
            private static final Looper MAIN = new Looper();
            static Looper current = MAIN;
            static final ArrayList<Task> queue = new ArrayList<>();
            static class Task {
                final Handler owner;
                final Runnable action;
                final long due;
                Task(Handler h,Runnable a,long t) { owner=h; action=a; due=t; }
            }
            public static Looper getMainLooper() { return MAIN; }
            public static Looper myLooper() { return current; }
            public Thread getThread() { return Thread.currentThread(); }
            boolean closed;
            public static boolean one() {
                for (int i=0; i<queue.size(); i++) {
                    Task t=queue.get(i);
                    if (t.due > SystemClock.now) continue;
                    queue.remove(i);
                    current=t.owner.getLooper();
                    try { t.action.run(); } finally { current=MAIN; }
                    return true;
                }
                return false;
            }
            public static void drain() {
                int left=100;
                while (one()) if (--left<0) throw new AssertionError("busy scheduling loop");
            }
        }""",
    "android.os.HandlerThread": """
        public class HandlerThread {
            public static int active;
            final Looper loop=new Looper();
            public HandlerThread(String name) {}
            public void start() { active++; }
            public Looper getLooper() { return loop; }
            public boolean quitSafely() {
                if (!loop.closed) active--;
                loop.closed=true;
                Looper.queue.removeIf(t -> t.owner.getLooper()==loop && t.due>SystemClock.now);
                return true;
            }
        }""",
    "android.os.Handler": """
        public class Handler {
            final Looper loop;
            public Handler() { this(Looper.myLooper()); }
            public Handler(Looper l) { loop=l; }
            public Looper getLooper() { return loop; }
            public boolean post(Runnable r) { return postDelayed(r,0); }
            public boolean postDelayed(Runnable r,long delay) {
                if (loop.closed) return false;
                Looper.queue.add(new Looper.Task(this,r,SystemClock.now+delay));
                return true;
            }
            public void removeCallbacks(Runnable r) {
                Looper.queue.removeIf(t -> t.owner==this && t.action==r);
            }
            public void removeCallbacksAndMessages(Object token) {
                Looper.queue.removeIf(t -> t.owner==this);
            }
        }""",
    "org.json.JSONObject": """
        import java.util.*;
        public class JSONObject {
            public int stamp;
            private final Map<String,Object> data=new HashMap<>();
            public Object opt(String key) { return data.get(key); }
            public boolean has(String key) { return data.containsKey(key); }
            public JSONObject put(String key,Object value) { data.put(key,value); return this; }
            public Iterator<String> keys() { return data.keySet().iterator(); }
            public boolean isNull(String name) { return opt(name)==null; }
            public String optString(String key,String fallback) { return isNull(key)?fallback:opt(key).toString(); }
            public long optLong(String key,long fallback) {
                return opt(key) instanceof Number ? ((Number)opt(key)).longValue() : fallback;
            }
            public double optDouble(String key,double fallback) {
                return opt(key) instanceof Number ? ((Number)opt(key)).doubleValue() : fallback;
            }
        }""",
    "io.pulselab.agent.Wire": "class Wire {}",
    "org.json.JSONException": "public class JSONException extends RuntimeException {}",
    "io.pulselab.agent.LocalAuth": """
        class LocalAuth {
            static boolean client(java.net.Socket socket,String token) {
                throw new AssertionError("unexpected transport");
            }
        }""",
    "io.pulselab.agent.AgentService": """
        class AgentService { static AgentService current; }""",
    "io.pulselab.agent.PowerTrace": """
        class PowerTrace {
            static class History {
                int count;
                synchronized void add(org.json.JSONObject sample) { count++; }
            }
        }""",
    "io.pulselab.agent.Sensors": """
        import android.os.*;
        import org.json.JSONObject;
        class Sensors {
            static int subscriptions,reads;
            static Runnable duringRead;
            boolean disposed;
            static void put(JSONObject data,String key,Object value) { data.put(key,value); }
            Sensors(android.content.Context c,Handler ignored) {
                subscriptions++;
                assert subscriptions==1 : "overlapping foreground subscriptions";
            }
            JSONObject read() {
                assert Looper.myLooper()!=Looper.getMainLooper() : "UI thread performed sensor read";
                assert !disposed;
                reads++;
                if (duringRead!=null) duringRead.run();
                JSONObject data=new JSONObject();
                data.stamp=(int)SystemClock.now;
                data.put("elapsed_ms",SystemClock.now);
                return data;
            }
            void stop() {
                assert !disposed;
                disposed=true;
                subscriptions--;
            }
        }""",
    "android.view.View": """
        public class View {
            public boolean hardware=true;
            public boolean isAttachedToWindow() { return true; }
            public boolean isHardwareAccelerated() { return hardware; }
        }""",
    "android.view.FrameMetrics": "public class FrameMetrics {}",
    "android.view.Window": """
        public class Window {
            public interface OnFrameMetricsAvailableListener {
                void onFrameMetricsAvailable(Window window, FrameMetrics metrics, int missed);
            }
            public final View decor = new View();
            public OnFrameMetricsAvailableListener current;
            public boolean deny;
            public View peekDecorView() { return decor; }
            public void addOnFrameMetricsAvailableListener(OnFrameMetricsAvailableListener cb, android.os.Handler h) {
                if (deny) throw new IllegalStateException();
                if (current != null) throw new AssertionError("duplicate registration");
                current = cb;
            }
            public void removeOnFrameMetricsAvailableListener(OnFrameMetricsAvailableListener cb) {
                if (current != cb) throw new AssertionError("removed wrong listener");
                current = null;
            }
        }""",
}

HARNESS = """
    import android.os.*;
    import android.view.*;
    import org.json.JSONObject;
    public class Lifecycle {
        static void page() {
            Handler h = new Handler();
            PageFrames p = new PageFrames();
            Window w = new Window();
            w.deny = true;
            p.start(w,h);
            assert p.rate() == null && w.current == null;
            w.deny = false;
            w.decor.hardware = false;
            p.start(w,h);
            assert p.rate() == null && w.current == null;
            w.decor.hardware = true;
            p.start(w,h);
            Window.OnFrameMetricsAvailableListener old = w.current;
            assert old != null && p.rate() == null;
            SystemClock.now = 1900;
            old.onFrameMetricsAvailable(w,new FrameMetrics(),0);
            SystemClock.now = 2000;
            assert p.rate() == 0.5;
            p.start(w,h);
            assert w.current != null && w.current != old;
            SystemClock.now = 3000;
            old.onFrameMetricsAvailable(w,new FrameMetrics(),0);
            SystemClock.now = 4000;
            assert p.rate() == 0.0 : "previous window counted after replacement";
            w.current.onFrameMetricsAvailable(w,new FrameMetrics(),1);
            assert p.rate() == null : "missed delivery cannot be treated as an empty frame";
            p.stop();
            p.stop();
            assert w.current == null && p.rate() == null;
        }
        static void direct() {
            SystemClock.now=10000;
            Window w = new Window();
            final int[] callbacks = {0};
            DirectMonitor monitor = new DirectMonitor(new android.content.Context(),w,() -> {
                assert Looper.myLooper() == Looper.getMainLooper();
                callbacks[0]++;
            });
            monitor.sync(false);
            Looper.drain();
            assert Sensors.reads==0 && monitor.history()==null && monitor.snapshot()!=null;

            // No monitoring service, no permission interaction, no five-second UI delay.
            monitor.resume();
            monitor.sync(false);
            Looper.drain();
            assert w.current!=null && monitor.pageRate()==null;
            assert callbacks[0]==1 && Sensors.subscriptions==1 && Sensors.reads==1;
            assert monitor.snapshot().stamp==SystemClock.now;
            PowerTrace.History initial=monitor.history();
            assert initial!=null && initial.count==1;
            SystemClock.now+=1000;
            monitor.sync(false);
            Looper.drain();
            assert callbacks[0]==1 && Sensors.reads==2 && initial.count==2;

            // The worker must detect an intervening foreground service between UI ticks.
            AgentService.current=new AgentService();
            SystemClock.now+=1500;
            Looper.drain();
            assert Sensors.reads==2;
            monitor.sync(true);
            monitor.sync(true);
            Looper.drain();
            assert Sensors.subscriptions==0 && monitor.history()==null;
            assert w.current!=null : "service should not own this window's frame listener";

            AgentService.current=null;
            monitor.sync(false);
            Looper.drain();
            assert callbacks[0]==2 && Sensors.subscriptions==1;
            assert monitor.history()!=initial && monitor.history().count==1;
            assert monitor.snapshot().stamp==SystemClock.now;
            monitor.pause();
            monitor.pause();
            Looper.drain();
            assert w.current==null && monitor.pageRate()==null && monitor.history()==null;
            assert HandlerThread.active==0 && Sensors.subscriptions==0;

            // Stop between the sensor result and the main callback. No stale repaint.
            monitor.resume();
            int before=Sensors.reads;
            for(int i=0;i<10 && before==Sensors.reads;i++) Looper.one();
            assert Sensors.reads>before && callbacks[0]==2;
            monitor.pause();
            SystemClock.now+=15000;
            Looper.drain();
            assert callbacks[0]==2 && HandlerThread.active==0 && Sensors.subscriptions==0;

            AgentService.current=new AgentService();
            before=Sensors.reads;
            monitor.resume();
            Looper.drain();
            assert Sensors.reads==before && Sensors.subscriptions==0 && w.current!=null;
            monitor.pause();
            Looper.drain();
            assert HandlerThread.active==0 && w.current==null;

            // A missing frame callback API cannot take out the hardware panel.
            AgentService.current=null;
            w.deny=true;
            Sensors.duringRead=() -> { throw new SecurityException("permission denied"); };
            monitor.resume();
            Looper.drain();
            assert callbacks[0]==2 && monitor.pageRate()==null;
            assert monitor.snapshot().stamp==0 && monitor.history().count==0;
            Sensors.duringRead=null;
            SystemClock.now+=1000;
            Looper.drain();
            assert callbacks[0]==3 && monitor.snapshot().stamp==SystemClock.now;

            // Resume before the queued removal has executed; old cleanup must
            // release listeners without terminating the replacement queue.
            monitor.pause();
            monitor.resume();
            monitor.resume();
            Looper.drain();
            assert callbacks[0]==4 && Sensors.subscriptions==1 && HandlerThread.active==1;

            // A service can take over while an expensive hardware call is pending.
            PowerTrace.History previous=monitor.history();
            Sensors.duringRead=() -> AgentService.current=new AgentService();
            SystemClock.now+=1000;
            Looper.drain();
            assert monitor.snapshot().stamp==0 && previous.count==1;
            assert monitor.history()==null && Sensors.subscriptions==0;
            monitor.pause();
            Looper.drain();
            assert HandlerThread.active==0;
        }
        static void sources() {
            Wire pc=new Wire();
            JSONObject base=new JSONObject().put("refresh_hz",120).put("cpu_mhz",3200)
                    .put("battery_c",33.2).put("power_w",1.234).put("elapsed_ms",1000L)
                    .put("basic_cpu_pct",0).put("basic_gpu_pct",17.5);
            JSONObject result=LiveReadings.snapshot(base,null,null,null,1000);
            assert result.optDouble("refresh_hz",0)==120 && result.optDouble("cpu_mhz",0)==3200;
            assert result.isNull("fps") && result.isNull("ft") && result.isNull("low");
            assert "none".equals(result.opt("preview_source"));
            assert result.optDouble("cpu",-1)==0 && result.optDouble("gpu",-1)==17.5;
            assert LiveReadings.snapshot(base,null,null,null,3499).optDouble("gpu",-1)==17.5;
            assert LiveReadings.snapshot(base,null,null,null,3500).isNull("gpu");
            assert LiveReadings.snapshot(base,null,null,null,999).isNull("gpu");
            assert LiveReadings.snapshot(base,null,pc,null,1000).isNull("gpu");
            LiveReadings stream=new LiveReadings(pc,"fps=30&cpu=15&pkg=com.example",1000);
            result=LiveReadings.snapshot(base,stream,pc,null,2000);
            assert result.optDouble("fps",-1)==30 && result.optDouble("cpu",-1)==15;
            assert result.isNull("gpu") : "stale basic source must not fill desktop gap";
            assert result.optDouble("refresh_hz",0)==120 && "desktop".equals(result.opt("preview_source"));
            assert LiveReadings.snapshot(base,stream,new Wire(),null,2000).isNull("fps");
            result=LiveReadings.snapshot(base,stream,pc,null,8000);
            assert result.isNull("fps") && result.optDouble("battery_c",0)==33.2;
            JSONObject packet=new JSONObject().put("fps",0).put("layer_ok",true);
            result=LiveReadings.snapshot(base,null,null,new LiveReadings(packet,8000),8100);
            assert result.optDouble("fps",-1)==0 && "local".equals(result.opt("preview_source"));
            packet.put("layer_ok",false);
            assert LiveReadings.snapshot(base,null,null,new LiveReadings(packet,8000),8100).isNull("fps");
        }
        static void loads() {
            int[] probes={0,0};
            ReadableLoad load=new ReadableLoad(path -> {
                if (path.equals("/proc/stat")) {
                    int i=++probes[0];
                    return "cpu "+(i*25)+" 0 0 "+(i*75)+" 0 0 0 0";
                }
                assert path.endsWith("/gpu_busy_percentage");
                if (++probes[1]==1) throw new SecurityException();
                return "23%";
            });
            load.sample(1000,true);
            assert load.cpu()==null && load.gpu()==null;
            load.sample(2000,true);
            assert load.cpu()==25.0 && load.gpu()==null;
            load.sample(3000,false);
            assert load.cpu()==null && load.gpu()==null && probes[0]==2;
            load.sample(4000,true);
            assert load.cpu()==null;
            load.sample(61000,true);
            assert load.cpu()==null && load.gpu()==23.0 && probes[1]==2;
        }
        public static void main(String[] args) {
            switch(args[0]) {
                case "page": page(); break;
                case "direct": direct(); break;
                case "sources": sources(); break;
                case "loads": loads(); break;
                default: throw new AssertionError("unknown scenario");
            }
            System.out.println("Lifecycle checks passed");
        }
    }
"""


class DirectLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.java, javac = jdk_tools()
        work = tempfile.TemporaryDirectory(prefix="direct-view-")
        cls.addClassCleanup(work.cleanup)
        folder = Path(work.name)
        files = [str(SRC / filename) for filename in
                 ("PageFrames.java","DirectMonitor.java","LiveReadings.java","Telemetry.java",
                  "ReadableLoad.java","LocalCollector.java","LocalSignals.java","LocalTwin.java")]
        for name, body in {**STUBS,"io.pulselab.agent.Lifecycle":HARNESS}.items():
            package, _, simple = name.rpartition(".")
            target = folder / (simple + ".java")
            target.write_text("package " + package + ";\n" + body, encoding="utf-8")
            files.append(str(target))
        cls.options = dict(cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                           encoding="utf-8",errors="replace",timeout=35,
                           creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        build = subprocess.run([javac,"--release","8","-proc:none","-encoding","UTF-8",
                                "-cp",".","-d",".",*files], **cls.options)
        if build.returncode:
            raise AssertionError(build.stdout)

    def scenario(self,name):
        run = subprocess.run([self.java,"-ea","-cp",".","io.pulselab.agent.Lifecycle",name], **self.options)
        self.assertEqual(run.returncode,0,run.stdout)
        self.assertIn("Lifecycle checks passed", run.stdout)

    def test_window_switch_dropped_reports_and_no_hardware_acceleration(self):
        self.scenario("page")

    def test_first_callback_pause_resume_service_takeover_and_sensor_error(self):
        self.scenario("direct")

    def test_no_fps_from_display_refresh_and_no_fallback_into_partial_streams(self):
        self.scenario("sources")

    def test_unprivileged_cpu_baseline_and_gpu_backoff_are_independent(self):
        self.scenario("loads")


if __name__ == "__main__":
    unittest.main()
