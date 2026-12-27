"""No device access. Test the iOS bridge with deterministic, synthetic telemetry."""
import json
import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from pulselab.ios import IOSMonitor, SampleBuilder, locate, ERRORS
from pulselab.ios_energy import IOSPower
from pulselab.analysis import forecast, summarize
from pulselab.insights import interval_report, profile
from pulselab.projects import export_project, import_project, edit, _digest, encode
from pulselab.store import Store
from tools import session_report


DEVICE = dict(id="ios-0123456789abcdef", model="Test Phone", version="18.4.1", build="DEMO01", transport="wifi")


def tick(t, update=None, fps=60, **changes):
    battery = dict(updated=update, ma=-1000, mv=4000, plugged=False, charging=False,
                   temperature=34, design=4200, capacity=4000, level=81)
    battery.update(changes)
    return dict(kind="sample", at=t, fps=fps, frame_rx=t if fps is not None else None, frame_state="ok",
                battery_rx=t, battery=battery, battery_state="ok")


def series(n=62, period=20):
    builder = SampleBuilder()
    return [builder.sample(tick(t, 1700000000+period*(t//period)), t) for t in range(n)]


def energy(samples):
    acc = IOSPower()
    for p in samples:
        acc.add(p)
    return acc


class IOSReadings(unittest.TestCase):
    def test_only_new_battery_updates_are_watts(self):
        rows = series()
        self.assertEqual([p["t"] for p in rows if p["power_w"] is not None], [20,40,60])
        self.assertEqual(rows[39]["ios_battery_age_s"], 19)
        self.assertEqual(rows[40]["power_w"], 4)
        self.assertEqual(rows[40]["ios_update_interval_s"], 20)
        self.assertIsNone(rows[41]["current_ma"])
        self.assertTrue(all("frame_ms" not in p and "frame_intervals_ms" not in p for p in rows))
        self.assertAlmostEqual(energy(rows).seconds, 40)
        self.assertAlmostEqual(energy(rows).wh, 4*40/3600)
        self.assertEqual(energy(rows[21:40]).seconds, 0)
        self.assertEqual(energy(rows[21:]).seconds, 20)

    def test_missing_stale_reversed_current_and_malformed_supply(self):
        for update in (dict(charging=True), dict(plugged=True), dict(charging=None), dict(plugged=None),
                       dict(ma=1000), dict(ma=0), dict(ma=-60000), dict(mv=900), dict(mv=11200),
                       dict(mv=True), dict(ma=float("nan")), dict(plugged=0)):
            with self.subTest(update=update):
                b=SampleBuilder()
                b.sample(tick(0,1), 0)
                self.assertIsNone(b.sample(tick(1,2,**update),1)["power_w"])
        b=SampleBuilder()
        for k,value in enumerate([None,None,30,30,29,300,300]):
            self.assertIsNone(b.sample(tick(k,value),k)["power_w"])
        stale=b.sample(tick(90,300),7)
        self.assertIsNone(stale["power_w"])
        self.assertIn("超时",b.power_status)

    def test_usb_suppresses_discharge_even_when_diagnostics_claim_unplugged(self):
        builder = SampleBuilder("usb")
        samples = [builder.sample(tick(i, 100 + i, fps=30), i) for i in range(6)]
        samples.append(builder.sample(dict(tick(6), battery=None, battery_state="missing"), 6))
        self.assertTrue(all(p["plugged"] and p["power_w"] is None for p in samples))
        self.assertTrue(all(p["link"] == "iOS USB" and p["current_ma"] is None for p in samples))
        self.assertEqual((samples[1]["fps"], samples[1]["battery_c"], samples[1]["battery_pct"]),
                         (30, 34, 81))
        self.assertEqual(energy(samples).seconds, 0)
        self.assertIn("USB", builder.power_status)
        self.assertNotEqual(samples[0]["link"], SampleBuilder().sample(tick(0), 0)["link"])

    def test_frames_are_independent_of_battery(self):
        b=SampleBuilder()
        for i,fps in enumerate((0,59.99,120,None,False,float("inf"),999,-1)):
            event=tick(i, fps=fps)
            event.update(battery=None,battery_state="unavailable")
            p=b.sample(event,i)
            self.assertEqual(p["fps"],fps if i<3 else None)
            self.assertEqual(p["is_foreground"],i<3)
            self.assertIsNone(p["power_w"])
        self.assertIn("诊断",b.power_status)
        duplicate=b.sample(dict(tick(8, fps=60),frame_rx=2),8)
        self.assertIsNone(duplicate["fps"])

    def test_battery_packet_requires_a_known_reading_even_on_usb(self):
        for mode in ("usb", "wifi"):
            builder = SampleBuilder(mode)
            invalid = [{"updated": 123}, {"opaque": 42}, {"level": None, "ma": True},
                       {"temperature": 101, "mv": -1, "charging": "1"}]
            for t, battery in enumerate(invalid, start=1):
                result = builder.sample(dict(at=t, battery_rx=t, battery=battery), t)
                self.assertNotIn("ios_battery_rx_s", result)
                self.assertFalse(result["is_foreground"])
                self.assertIn("error", result)
            for t, field in enumerate(({"charging": False}, {"level": 0}, {"temperature": 0}), start=5):
                result = builder.sample(dict(at=t, battery_rx=t, battery=field), t)
                self.assertTrue(result["is_foreground"])
                self.assertEqual(result["ios_battery_rx_s"], t)

    def test_power_does_not_depend_on_fps(self):
        b=SampleBuilder()
        points=[b.sample(dict(tick(i,i+1,fps=None),frame_state="unavailable"),i) for i in range(8)]
        self.assertEqual(energy(points).seconds,6)
        self.assertIn("FPS 不可用",b.frame_status)
        self.assertTrue(all(p["fps"] is None for p in points))

    def test_no_integration_across_connection_interruption_or_splice(self):
        for change in (dict(charging=True), dict(plugged=True), dict(is_foreground=False),
                       dict(ios_power_epoch=987), dict(error="中断"),dict(break_before=True),
                       dict(splice_before=True),dict(simulated=True),dict(ios_sample=None)):
            points=series()
            points[32].update(change)
            self.assertEqual(energy(points).seconds,20,change)
        points=series()
        self.assertEqual(energy(points[:22]+points[33:]).seconds,20)

    def test_mismatched_reread_cannot_falsify_energy(self):
        points=series()
        points[40]["power_w"]=17
        self.assertEqual(energy(points).seconds,0)
        points=series()
        points[40]["ios_battery_updated_s"]=points[20]["ios_battery_updated_s"]
        self.assertLessEqual(energy(points).seconds,40)
        points=series()
        points[40]["ios_battery_updated_s"]+=234
        self.assertEqual(energy(points).seconds,0)

    def test_strict_monotonic_clock(self):
        b=SampleBuilder()
        b.sample(tick(2,1),0)
        for bad in (2,-1,True,"3",None,float("inf"),1e12):
            with self.assertRaises(ValueError):
                b.sample(tick(bad,2),1)

    def test_single_real_alignment_but_no_interval(self):
        pts=series(21)
        self.assertEqual(sum(p["power_w"] is not None for p in pts),1)
        self.assertEqual(energy(pts).seconds,0)

    def test_reports_select_sparse_updates_without_extrapolation(self):
        points=series()
        result=summarize(iter(points))
        self.assertEqual((result["ios_screen"],result["power_w"],result["seconds"]),(True,4,40))
        selected=interval_report(points,profile(),start=21,end=60)["summary"]
        self.assertEqual((selected["power_w"],selected["seconds"]),(4,20))
        self.assertIsNone(interval_report(points,profile(),start=21,end=59)["summary"]["power_w"])
        dense=interval_report(series(period=1),profile())["summary"]
        for key in ("mj_per_frame","low_1_fps","p99_ms","frame_ms","frame_mean_ms"):
            self.assertIsNone(dense[key])
        with self.assertRaisesRegex(ValueError,"iOS"):
            forecast([(result,1)],4000,3.85,95)


class IOSLifecycle(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        home = patch("pulselab.ios.Path.home", return_value=self.base)
        home.start()
        self.addCleanup(home.stop)
        with patch.object(Store,"examples"):
            self.store=Store(self.base/"lab.db")
        self.ios=IOSMonitor(self.base,self.store)
        self.addCleanup(self.ios.close)
        self.env=patch.dict("os.environ",{"PULSELAB_IOS_PYTHON":""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def installed(self):
        script=self.base/"tools"/"ios_worker.py"
        python = (self.base/"Library"/"Application Support"/"PulseLab"/"ios-venv"/"bin"/"python3"
                  if sys.platform == "darwin" else self.base/"build"/"ios-venv"/"Scripts"/"python.exe")
        for path in (script,python):
            path.parent.mkdir(parents=True)
            path.touch()
        return python,script

    def wait_idle(self):
        deadline=time.monotonic()+3
        while time.monotonic()<deadline and self.ios.state()["busy"]:
            time.sleep(.01)
        self.assertFalse(self.ios.state()["busy"])

    def test_macos_worker_prefers_bundled_script_with_external_runtime(self):
        _, sibling = self.installed()
        root = self.base/"PulseLab.app"/"Contents"
        worker = root/"Resources"/"tools"/"ios_worker.py"
        worker.parent.mkdir(parents=True)
        worker.touch()
        with (patch("sys.platform", "darwin"), patch("sys.frozen", True, create=True),
              patch("sys.executable", str(root/"MacOS"/"PulseLab"))):
            python, script = locate(self.base)
            self.assertEqual(script, worker)
            self.assertEqual(python, self.base/"Library"/"Application Support"/"PulseLab"/"ios-venv"/"bin"/"python3")
            self.assertNotEqual(script, sibling)
            override = self.base/"custom interpreter"
            with patch.dict("os.environ", {"PULSELAB_IOS_PYTHON": str(override)}):
                self.assertEqual(locate(self.base), (override, worker))
            with patch.dict("os.environ", {"PULSELAB_IOS_PYTHON": "relative.py"}):
                self.assertIsNone(locate(self.base)[0])
            bundle = self.base/"_MEI_temp"
            cli_script = bundle/"tools"/"ios_worker.py"
            cli_script.parent.mkdir(parents=True)
            cli_script.touch()
            with patch("sys._MEIPASS", str(bundle), create=True):
                self.assertEqual(locate(self.base), (python, cli_script))
            with patch("sys.executable", str(self.base/"PulseLab-CLI")):
                self.assertEqual(locate(self.base), (None, None))

    def test_transport_is_validated_and_retained_across_scan_and_stream(self):
        self.installed()
        seen = []
        found = dict(DEVICE, transport="usb")

        def wire(python, script, stop, device, transport):
            seen.append((device, transport))
            if not device:
                yield dict(kind="device", **found)
            else:
                yield dict(kind="connected", **found)
                for t in range(4):
                    yield tick(t, 1000 + t, fps=30)
        with patch("pulselab.ios._events", wire):
            with self.assertRaises(ValueError):
                self.ios.handle("ios-scan", {"transport": "lan"})
            self.ios.handle("ios-scan", {"transport": "usb"})
            self.wait_idle()
            state = self.ios.state()
            self.assertEqual((state["devices"], state["transport"]), ([found], "usb"))
            self.assertIn(state["platform"], ("macos", "windows", "other"))
            with self.assertRaisesRegex(ValueError, "连接方式"):
                self.ios.handle("ios-start", dict(device=found["id"], transport="wifi"))
            self.assertFalse(self.store.runs())
            rid = self.ios.handle("ios-start", dict(device=found["id"]))
            self.wait_idle()
        self.assertEqual(seen, [("", "usb"), (found["id"], "usb")])
        self.assertEqual(self.ios.state()["error"], "")
        self.assertEqual(self.store.meta(rid)["fps"], 30)
        self.assertIsNone(self.store.meta(rid)["power_w"])
        copy = import_project(self.store, export_project(self.store, rid))
        self.assertEqual(self.store.points(copy)[0]["link"], "iOS USB")

    def test_mixed_scan_drops_partial_device_list(self):
        self.installed()

        def wire(*args):
            yield dict(DEVICE, kind="device", transport="usb")
            yield dict(DEVICE, kind="device")
        with patch("pulselab.ios._events", wire):
            self.ios.handle("ios-scan", {"transport": "usb"})
            self.wait_idle()
        state = self.ios.state()
        self.assertEqual(state["devices"], [])
        self.assertEqual(state["error"], ERRORS["protocol"])

    def test_no_discovery_until_explicit_and_installed(self):
        with patch("pulselab.ios.subprocess.Popen") as popen:
            self.assertFalse(self.ios.state()["installed"])
            with self.assertRaisesRegex(ValueError,"ios_setup"):
                self.ios.handle("ios-scan",{})
            paths=self.installed()
            self.assertEqual(locate(self.base/"dist"),paths)
            self.assertTrue(self.ios.state()["installed"])
            with self.assertRaises(ValueError):
                IOSMonitor(self.base,self.store,enabled=False).handle("ios-scan",{})
            with self.assertRaises(ValueError):
                self.ios.handle("ios-start",{"device":"not-discovered"})
            popen.assert_not_called()

    def test_sample_cache_project_export_and_reopen(self):
        self.installed()
        def wire(python,script,stop,device,transport):
            self.assertEqual(transport, "wifi")
            if not device:
                yield dict(kind="device",**DEVICE)
                return
            yield dict(kind="connected",**DEVICE)
            for t in range(62):
                yield tick(t, 1000+(t//20)*20, fps=120)
            raise RuntimeError(ERRORS["lost"])
        with patch("pulselab.ios._events",wire):
            self.ios.handle("ios-scan",{})
            self.wait_idle()
            self.assertEqual(self.ios.state()["devices"],[DEVICE])
            rid=self.ios.handle("ios-start",dict(device=DEVICE["id"],name="测试"))
            self.wait_idle()
            self.assertIn("中断",self.ios.state()["error"])
            self.assertIsNone(self.ios.state()["power_w"])
        points=self.store.points(rid)
        self.assertEqual(len(points),62)
        self.assertEqual(energy(points).seconds,40)
        self.assertEqual(self.store.meta(rid)["fps"],120)
        self.assertEqual(self.store.context(rid)["hardware"]["rom"],"iOS 18.4.1 DEMO01")
        payload=export_project(self.store,rid)
        self.assertFalse(any(k in payload for k in (b"UDID",b"PairRecord",b"WiFiMACAddress")))
        copy_id=import_project(self.store,payload)
        self.assertEqual(self.store.points(copy_id),points)
        self.assertEqual(json.loads(payload)["run"]["package"],"")
        self.assertEqual(self.store.meta(copy_id)["seconds"],40)
        report=session_report.read_session(self.store.db,copy_id)
        self.assertEqual(report["summary"]["power_w"],4)
        html=session_report.render(report)
        self.assertIn("Core Animation", html)
        self.assertIn("4.000 W",html)
        self.assertNotIn("SurfaceFlinger",html)
        self.assertNotIn("Android",html)
        self.assertNotIn(DEVICE["id"],html)
        self.assertNotIn("跟随前台",html)

    def test_splice_undo_and_refusal_of_simulated_or_mixed_telemetry(self):
        rid=self.store.start("iOS",DEVICE["model"],DEVICE["id"],"",1)
        for i,p in enumerate(series()):
            self.store.append(rid,i,p)
        self.store.finish(rid)
        cmd=dict(action="exclude",mode="splice",start=28,end=32)
        edit(self.store,rid,cmd)
        self.assertEqual(self.store.meta(rid)["seconds"],20)
        copy_id=import_project(self.store,export_project(self.store,rid))
        self.assertEqual(self.store.meta(copy_id)["seconds"],20)
        edit(self.store,rid,dict(action="undo"))
        self.assertEqual(self.store.meta(rid)["seconds"],40)
        with self.assertRaisesRegex(ValueError,"iOS"):
            edit(self.store,rid,dict(cmd,mode="simulate"))
        payload=export_project(self.store,rid)
        for modification in ("redo","timing","mixed"):
            obj=json.loads(payload)
            del obj["sha256"]
            if modification=="redo":
                obj["history"][0].update(mode="simulate",seed=9321)
            elif modification=="timing":
                obj["samples"][0]["mj_per_frame"]=3
            else:
                del obj["samples"][0]["ios_sample"]
            obj["sha256"]=_digest(obj)
            with self.assertRaisesRegex(ValueError,"iOS"):
                import_project(self.store,encode(obj).encode())

    def test_offline_lab_does_not_discover_or_record(self):
        from pulselab.lab import Lab
        self.installed()
        with patch.object(Store,"examples"), patch("pulselab.ios.subprocess.Popen") as launch:
            lab=Lab(self.base,self.base,discover=False)
            try:
                self.assertFalse(lab.handle("state",{})["ios"]["enabled"])
                with self.assertRaisesRegex(ValueError,"离线"):
                    lab.handle("ios-scan",{})
            finally:
                lab.close()
            launch.assert_not_called()

    def test_stale_live_display_clears_instead_of_reusing_readings(self):
        self.ios.received_at=time.monotonic()-4
        self.ios.fps,self.ios.power=120,4
        self.assertIsNone(self.ios.state()["fps"])
        self.assertIsNone(self.ios.state()["power_w"])

    def test_stop_validates_run_and_prevents_double_start(self):
        self.installed()
        self.ios.devices[DEVICE["id"]]=DEVICE
        reached=threading.Event()
        def wire(python,script,stop,device,transport):
            yield dict(kind="connected",**DEVICE)
            yield tick(1,123)
            reached.set()
            stop.wait(3)
        with patch("pulselab.ios._events",wire):
            rid=self.ios.handle("ios-start",dict(device=DEVICE["id"]))
            self.assertTrue(reached.wait(2))
            self.assertEqual(self.ios.state()["fps"],60)
            for op,d in (("ios-scan",{}),("ios-start",dict(device=DEVICE["id"])),
                         ("ios-stop",{"id":rid+1}),("ios-stop",{"id":True})):
                with self.assertRaises(ValueError):
                    self.ios.handle(op,d)
            self.assertTrue(self.ios.handle("ios-stop",{"id":rid}))
            self.wait_idle()
            self.assertIsNone(self.ios.state()["id"])
            self.assertFalse(self.store.meta(rid)["open"])

    def test_no_device_or_identity_switch(self):
        self.installed()
        self.ios.devices[DEVICE["id"]]=DEVICE
        def empty(*args):
            yield from ()
        with patch("pulselab.ios._events",empty):
            self.ios.handle("ios-scan",{})
            self.wait_idle()
            self.assertEqual(self.ios.state()["error"],ERRORS["offline"])
            self.assertEqual(self.ios.state()["devices"],[])
        self.ios.devices[DEVICE["id"]]=DEVICE
        def changed(*args):
            yield dict(DEVICE,kind="connected",version="17.0")
        with patch("pulselab.ios._events",changed):
            rid=self.ios.handle("ios-start",dict(device=DEVICE["id"]))
            self.wait_idle()
            self.assertIn("设备信息",self.ios.state()["error"])
            self.assertEqual(self.store.points(rid),[])

    def test_invalid_names_rejected_before_storage(self):
        self.installed()
        self.ios.devices[DEVICE["id"]]=DEVICE
        for name in ("X"*71, "<script>", "bad\u0000name", "http://a.example", None):
            with self.assertRaises(ValueError):
                self.ios.handle("ios-start",dict(device=DEVICE["id"],name=name))
        self.assertEqual(self.store.runs(),[])
