"""Synthetic fixtures. No ADB process or phone is used by these tests."""
import shlex
import subprocess
import unittest
from unittest.mock import Mock, patch

from pulselab.adb import Adb, AdbError, parse_devices, check_serial, check_package
from pulselab.metrics import (Counters, Frames, Sampler, build_script, parse_battery, parse_focus,
                              parse_hardware, parse_memory, select_layer, split_output)


BATTERY = """Current Battery Service state:
  AC powered: false
  USB powered: false
  Wireless powered: false
  Charge counter: 3820000
  status: 3
  level: 76
  voltage: 4123
  temperature: 321
"""
HARDWARE = """current_now=1024500
charge_full=4910000
charge_full_design=5000000
/sys/devices/system/cpu/cpu0=1590000
/sys/devices/system/cpu/cpu2=2650000
thermal:cpu-0=45300
thermal:cpu-1=47000
thermal:gpu0=38900
freq_hz=543000000
gpubusy=20 80"""
FOCUS = "mCurrentFocus=Window{ae2 u0 org.lab/.Player}"
LAYERS = """ActivityRecord{... org.lab/.Player}
org.lab/.Player#12
SurfaceView[org.lab/.Player](BLAST)#24
SurfaceView[org.lab.other/.Player](BLAST)#25
Background for SurfaceView[org.lab/.Player](BLAST)#26"""


def latency(*timestamps):
    return "16666667\n0\t0\t0\n" + "\n".join("1 %d 7" % t for t in timestamps)


def proc(user, system, start=40):
    return ("419 (app ) name) S 1 2 3 4 5 6 7 8 9 10 %s %s 0 0 0 0 0 0 %s 1"
            % (user, system, start))


class AdbTests(unittest.TestCase):
    def test_list(self):
        result = parse_devices("""List of devices attached
A1  device usb:1-3 product:abc model:Phone_One device:a transport_id:1
192.0.2.1:3344 offline
adb-XYZ._adb-tls-connect._tcp unauthorized
""")
        self.assertEqual(result[0], dict(serial="A1", state="device", model="Phone One"))
        self.assertEqual(result[1]["serial"], "192.0.2.1:3344")
        self.assertEqual(result[2]["state"], "unauthorized")

    def test_input_boundaries(self):
        for v in ("-s", "x y", "a\n", "a;pwd", None, 1, "../../x", "x|y", ""):
            with self.subTest(value=v):
                self.assertRaises(ValueError, check_serial, v)
                self.assertRaises(ValueError, check_package, v)
        self.assertEqual(check_serial("[fe80::1]:4567"), "[fe80::1]:4567")
        self.assertEqual(check_package("com.foo_1.player"), "com.foo_1.player")
        layer = "SurfaceView[org.lab/.Player]' ; echo spoof '"
        script = build_script("org.lab", layer, False, False)
        line = next(s for s in script.splitlines() if "--latency" in s)
        self.assertEqual(shlex.split(line), ["dumpsys", "-t", "1", "SurfaceFlinger",
                                             "--latency", layer])

    @patch("pulselab.adb.subprocess.run")
    def test_failures(self, run):
        adb = Adb("adb")
        run.side_effect = subprocess.TimeoutExpired("adb", 1)
        self.assertRaisesRegex(AdbError, "超时", adb.shell, "X", "true")
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess([], 1, "", "unauthorized")
        self.assertRaisesRegex(AdbError, "unauthorized", adb.shell, "X", "true")
        run.return_value = subprocess.CompletedProcess([], 0, "package:org.lab\npackage:$(x)", "")
        self.assertEqual(adb.packages("X"), ["org.lab"])
        self.assertEqual(run.call_args[0][0], ["adb", "-s", "X", "shell", "pm list packages"])


class MetricTests(unittest.TestCase):
    def test_battery_and_external_power(self):
        p = parse_battery(BATTERY, HARDWARE)
        self.assertIs(p["charging"], False)
        self.assertEqual(p["current_ma"], -1024.5)
        self.assertEqual(p["charge_mah"], 3820)
        self.assertEqual(p["capacity_mah"], 4910)
        self.assertEqual(p["design_mah"], 5000)
        self.assertEqual(p["battery_c"], 32.1)
        charging = BATTERY.replace("USB powered: false", "USB powered: true").replace("status: 3", "status: 2")
        p = parse_battery(charging, "current_now=-640000")
        self.assertIs(p["charging"], True)
        self.assertEqual(p["current_ma"], 640)
        self.assertIsNone(p["capacity_mah"])
        p = parse_battery("(UPDATES STOPPED)\n" + BATTERY, HARDWARE)
        self.assertTrue(p["battery_simulated"])
        self.assertIsNone(p["charging"])
        self.assertIsNone(p["current_ma"])

    def test_missing_and_invalid_capacity(self):
        p = parse_battery("", "current_now=-2147483648\ncharge_full_design=5000000")
        for k in ("voltage_mv", "charging", "current_ma", "charge_mah", "capacity_mah"):
            self.assertIsNone(p[k])
        p = parse_battery(BATTERY, "charge_full=2200000",
                          "Last learned battery capacity: 4567 mAh")
        self.assertEqual(p["capacity_mah"], 4567)
        self.assertEqual(p["capacity_source"], "batterystats")
        self.assertIsNone(parse_battery(BATTERY, "charge_full=2000000",
                                        "Min learned battery capacity: 4567 mAh")["capacity_mah"])

    def test_hardware_and_memory(self):
        p = parse_hardware(HARDWARE)
        self.assertEqual(p["cpu_cores_mhz"], [1590, None, 2650])
        self.assertEqual(p["cpu_mhz"], 2650)
        self.assertEqual(p["gpu_mhz"], 543)
        self.assertEqual(p["gpu_pct"], 25)
        self.assertEqual(p["cpu_c"], 47)
        self.assertEqual(p["gpu_c"], 38.9)
        self.assertEqual(parse_hardware("load=74@530000000Hz")["gpu_pct"], 74)
        self.assertIsNone(parse_hardware("gpubusy=0 0")["gpu_pct"])
        p = parse_memory("MemTotal: 8192000 kB\nMemAvailable: 2048000 kB",
                         "Java Heap: 10240\n TOTAL PSS: 102400    TOTAL RSS: 245760")
        self.assertEqual((p["mem_mb"], p["mem_total_mb"], p["app_mem_mb"]), (6000,8000,100))
        self.assertEqual((p["app_java_mb"], p["app_rss_mb"]), (10, 240))
        self.assertEqual(parse_memory("", " TOTAL 4096 234")["app_mem_mb"], 4)

    def test_counter_delta_and_reset(self):
        c = Counters()
        a = dict(cpu="cpu 10 0 20 70 0 0 0 0 20 10", proc=proc(9, 1),
                 network="wlan0: 123 0 0 0 0 0 0 0 41", gfx="Total frames rendered: 10")
        b = dict(cpu="cpu 20 0 40 130 10 0 0 0 99 50", proc=proc(10, 5),
                 network="wlan0: 2171 0 0 0 0 0 0 0 1065\nlo: 3000 0 0 0 0 0 0 0 3000",
                 gfx="Total frames rendered: 130")
        self.assertTrue(all(x is None for x in c.sample(a, 1).values()))
        self.assertEqual(c.sample(b, 3), dict(cpu_pct=30, app_cpu_pct=5, cpu_cores_pct=None,
                                             rx_kbs=1, tx_kbs=.5, gfx_fps=60))
        self.assertTrue(all(x is None for x in c.sample(a, 4).values()))
        b["proc"] = proc(10, 5, 75)
        self.assertIsNone(c.sample(b, 5)["app_cpu_pct"])

    def test_focus_layer(self):
        self.assertEqual(parse_focus(FOCUS), "org.lab")
        self.assertIsNone(parse_focus("mCurrentFocus=null\nmFocusedApp=ActivityRecord{u0 org.lab/.Main}"))
        self.assertEqual(select_layer(LAYERS, "org.lab"), "SurfaceView[org.lab/.Player](BLAST)#24")
        self.assertIsNone(select_layer(LAYERS, "org.la"))
        self.assertEqual(select_layer(LAYERS, "org.lab", {select_layer(LAYERS, "org.lab")}),
                         "org.lab/.Player#12")

    def test_android17_layer_needs_exact_name_and_id(self):
        name = "abc123 SurfaceView[org.lab/org.lab.Game](BLAST)#3800"
        plain = "abc123 SurfaceView[org.lab/org.lab.Game]#3799"
        layers = "\n".join((
            "RequestedLayerState{Background for %s parentId=3799}" % name,
            "RequestedLayerState{%s parentId=3799}" % name,
            "RequestedLayerState{%s parentId=3798 relativeParentId=3797 z=-2}" % plain,
        ))
        self.assertEqual(select_layer(layers, "org.lab"), name)
        self.assertEqual(select_layer(layers, "org.lab", {name}), plain)
        self.assertEqual(select_layer(name, "org.lab"), name)
        script = build_script("org.lab", name, False, True, read_pss=False)
        self.assertIn("--latency " + shlex.quote(name), script)
        self.assertIn("batterystats --charged", script)
        self.assertNotIn("meminfo --local", script)

    def test_thermal_trip_limit_excluded_and_hal_screen_telemetry(self):
        p = parse_hardware("""thermal:cpu-hw-trip-0=95000
thermal:cpu-hw-trip-1=95000
thermal:cpu-0-0-1=45600
thermal:gpuss-0=42400
thermal:gpu-trip=90000""")
        self.assertEqual((p["cpu_c"], p["gpu_c"]), (45.6,42.4))
        p = parse_hardware("""Temperature{mValue=44.0, mType=0, mName=CPU0, mStatus=0}
    Temperature{mValue=46.7, mType=0, mName=CPU1, mStatus=0}
    Temperature{mValue=45.1, mType=1, mName=GPU1, mStatus=0}
    Temperature{mValue=35.06524, mType=3, mName=skin, mStatus=0}
    Temperature{mValue=72.1, mType=9, mName=nsp1, mStatus=0}
    mScreenBrightness=0.3106879
/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq:883200
/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq:3628800
/sys/devices/system/cpu/cpu2/cpufreq/scaling_max_freq:4608000""")
        self.assertEqual((p["cpu_c"],p["gpu_c"],p["skin_c"]), (46.7,45.1,35.065))
        self.assertEqual(p["brightness_pct"], 31.07)
        self.assertEqual(p["cpu_cores_mhz"], [883.2])
        self.assertEqual(p["cpu_limits_mhz"], [3628.8, None, 4608])
        for invalid in ("-1","NaN","2","256"):
            self.assertIsNone(parse_hardware("mScreenBrightness="+invalid)["brightness_pct"])

    def test_pss_is_scoped_by_process_and_foreground(self):
        def output(t, process, mem="", focus=FOCUS):
            return ("@@PL:focus\n%s\n@@PL:proc\n%s\n@@PL:pss\n%s\n"
                    "@@PL:clock\n%s\n@@PL:gfx\nTotal frames rendered: %s\n@@PL:done"
                    % (focus,process,mem,t,t*30))
        pss = "TOTAL PSS: 98304"
        p1, p2 = proc(9,1), proc(4,1,75)
        adb = Mock()
        adb.shell.side_effect = [
            output(1,p1,pss), output(2,p1), output(3,p2), output(4,p2,pss),
            output(5,p2,focus="mCurrentFocus=null"), output(6,p2,pss),
            output(7,p2), output(8,p2),
        ]
        sampler = Sampler(adb, "DEVICE", "org.lab")
        sampler.pss_interval = 2
        with patch("pulselab.metrics.time.monotonic", side_effect=[1,1.5,2,3,4,5,7,8]):
            first = sampler.sample()
            self.assertEqual(first["app_mem_age_s"], 0)
            self.assertFalse(first["app_mem_cached"])
            cached = sampler.sample()
            self.assertNotIn("meminfo --local", adb.shell.call_args[0][1])
            self.assertEqual(cached["app_mem_mb"], 96)
            self.assertTrue(cached["app_mem_cached"])
            self.assertEqual(cached["app_mem_age_s"], .5)
            self.assertEqual(cached["gfx_fps"], 30)
            self.assertIsNone(sampler.sample()["app_mem_mb"])  # restarted process
            self.assertEqual(sampler.sample()["app_mem_mb"], 96)
            self.assertIsNone(sampler.sample()["app_mem_mb"])  # lost focus
            self.assertEqual(sampler.sample()["app_mem_mb"], 96)
            self.assertIsNone(sampler.sample()["app_mem_mb"])  # expired, read failed
            self.assertIn("meminfo --local", adb.shell.call_args[0][1])
            self.assertIsNone(sampler.sample()["app_mem_age_s"])
            self.assertIn("meminfo --local", adb.shell.call_args[0][1])

    def test_per_core_utilization(self):
        c = Counters()
        c.sample({"cpu": "cpu 10 0 0 10\ncpu0 5 0 0 5\ncpu2 5 0 0 5"}, 1)
        p = c.sample({"cpu": "cpu 20 0 0 20\ncpu0 14 0 0 6\ncpu2 6 0 0 14"}, 2)
        self.assertEqual(p["cpu_pct"], 50)
        self.assertEqual(p["cpu_cores_pct"], [90, None, 10])

    def test_present_intervals_and_non_recounting(self):
        sf = Frames()
        base = 10**12
        self.assertIsNone(sf.sample(latency(base))["fps"])
        stamps = [base + i*16666667 for i in range(61)]
        values = sf.sample(latency(*stamps, 2**63-1))
        self.assertEqual(values["fps"], 60)
        self.assertEqual(values["sf_frames"], 60)
        self.assertEqual(values["frame_ms"], 16.667)
        self.assertEqual(values["frame_intervals_ms"], [16.666667] * 60)
        self.assertEqual(values["sf_refresh_hz"], 60)
        self.assertEqual(values["jank"], 0)
        self.assertFalse(values["sf_suspect"])
        self.assertEqual(sf.sample(latency(*stamps))["fps"], 0)
        self.assertEqual(sf.sample(latency(*stamps))["frame_intervals_ms"], [])
        # After a static poll the moving interval sequence starts at the first
        # new stamp. Use three intervals to characterize a 200 ms outlier.
        values = sf.sample(latency(*stamps, stamps[-1]+16666667, stamps[-1]+33333334,
                                   stamps[-1]+50000001, stamps[-1]+250000001))
        self.assertEqual(values["jank"], 1)
        self.assertEqual(values["big_jank"], 1)
        self.assertEqual(values["frame_max_ms"], 200)
        self.assertEqual(values["frame_p99_ms"], 200)
        self.assertTrue(sf.sample(latency(base))["sf_suspect"])

    def test_resuming_from_idle_does_not_recount_the_gap(self):
        stream = Frames()
        start = 10**9
        stream.sample(latency(start), 1)
        quiet = stream.sample(latency(start), 2)
        fresh = [2 * start + round(i * start / 60) for i in range(1, 61)]
        moving = stream.sample(latency(start, *fresh), 3)
        self.assertEqual((quiet["fps"], moving["fps"], moving["sf_frames"]), (0, 60, 60))
        self.assertEqual(len(moving["frame_intervals_ms"]), 59)
        self.assertEqual((moving["big_jank"], moving["sf_elapsed_s"]), (0, 1))
        stream.sample(latency(*fresh), 4)
        one = stream.sample(latency(*fresh, 5 * start), 5)
        self.assertEqual((one["sf_frames"], one["fps"], one["frame_intervals_ms"]), (1, 1, []))

    def test_focus_activity_precedes_list_order_and_resets_on_navigation(self):
        layers = "SurfaceView[org.lab/org.lab.Player]#4\nSurfaceView[org.lab/.Previous]#5"
        adb = Mock()
        def bulk(focus, t):
            history = latency(1, t)
            return f"@@PL:focus\n{focus}\n@@PL:layers\n{layers}\n@@PL:sf\n{history}\n@@PL:done"
        adb.shell.side_effect = [bulk(FOCUS, 10), bulk(FOCUS, 15),
                                 bulk(FOCUS.replace("Player", "Previous"), 25)]
        sampler = Sampler(adb, "DEVICE", "org.lab")
        self.assertEqual(sampler.sample()["sf_layer"], layers.splitlines()[0])
        self.assertIsNone(sampler.sample()["fps"])
        changed = sampler.sample()
        self.assertEqual(changed["sf_layer"], layers.splitlines()[1])
        self.assertIsNone(changed["fps"])

    def test_delayed_frames_do_not_count_as_one_second(self):
        stream = Frames()
        stream.sample(latency(100), 1)
        row = stream.sample(latency(100, *(100 + i * 33333333 for i in range(1, 43))), 2)
        self.assertTrue(row["sf_suspect"])
        self.assertIn("不连续", row["sf_note"])
        self.assertEqual(row["fps"], 30)

    def test_empty_buffer_stays_on_focused_activity(self):
        from pulselab.surface import LayerTracker
        tracker = LayerTracker()
        layers = "VRI-org.lab/.Player#4\nSurfaceView[org.lab/.Previous]#5"
        for i in range(4):
            row = tracker.sample({"layers": layers, "sf": ""}, "org.lab", "org.lab.Player", i)
            self.assertEqual(row["sf_layer"], layers.splitlines()[0])
            self.assertIsNone(row["fps"])

    def test_stale_same_activity_sibling_requires_observed_progress(self):
        layers = "SurfaceView[org.lab/.Player]#4\nSurfaceView[org.lab/.Player]#5"
        adb = Mock()
        messages = []
        for other in (None, None, None, None, 200, 201, None):
            fields = {"focus": FOCUS, "layers": layers, "sf": latency(100)}
            if other:
                fields["alternate"] = latency(other)
            messages.append("".join("@@PL:%s\n%s\n" % row for row in fields.items()) + "@@PL:done")
        adb.shell.side_effect = messages
        sampler = Sampler(adb, "DEVICE", "org.lab")
        with patch("pulselab.metrics.time.monotonic", side_effect=range(7)):
            rows = [sampler.sample() for _ in messages]
        self.assertEqual(rows[4]["sf_layer"], layers.splitlines()[1])
        self.assertEqual(rows[5]["sf_layer"], layers.splitlines()[0])
        self.assertIsNone(rows[5]["fps"])
        self.assertEqual(rows[6]["sf_layer"], layers.splitlines()[0])
        self.assertIn("mark alternate", adb.shell.call_args_list[4].args[1])

    def test_invalid_and_overflow(self):
        sf = Frames()
        self.assertIsNone(sf.sample("Permission denied")["fps"])
        self.assertIsNone(sf.sample(latency(0, 2**63-1))["fps"])
        sf.sample(latency(100))
        p = sf.sample(latency(*[10**9+i*8333333 for i in range(121)]))
        self.assertTrue(p["sf_suspect"])
        self.assertIn("环形", p["sf_note"])
        self.assertEqual(p["fps"], 120)
        self.assertEqual(len(p["frame_intervals_ms"]), 120)

    def test_auto_target_changes_and_holes(self):
        def bulk(focus, data):
            return "@@PL:focus\n%s\n@@PL:layers\n%s\n@@PL:sf\n%s\n@@PL:done" % (focus, LAYERS, data)
        adb = Mock()
        adb.shell.side_effect = [
            bulk(FOCUS, ""), bulk(FOCUS, latency(100)), bulk(FOCUS, latency(100, 16666767)),
            bulk(FOCUS.replace("org.lab", "org.other"), latency(100, 16666767, 33333434)),
            bulk("", "")]
        sampler = Sampler(adb, "DEVICE", "")
        self.assertTrue(sampler.sample()["is_foreground"])
        self.assertIsNone(sampler.sample()["fps"])
        self.assertEqual(sampler.sample()["fps"], 60)
        self.assertIsNone(sampler.sample()["fps"])
        self.assertFalse(sampler.sample()["is_foreground"])
        self.assertRaises(AdbError, split_output, "@@PL:cpu\ncpu 1 2 3 4")
        self.assertRaises(AdbError, split_output, "@@PL:cpu\n1\n@@PL:cpu\n2\n@@PL:done")
