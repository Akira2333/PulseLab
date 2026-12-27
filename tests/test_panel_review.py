"""Offline acceptance checks. No ADB, network, meter, or real phone access."""
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import base64
import csv
import io
import json
import tempfile
import zipfile
import unittest

from pulselab import panel, panel_export
from pulselab.bridge import Bridge
from pulselab.metrics import Frames, select_layer


def latency(stamps, period=8_333_333):
    """Synthetic actual-present timestamps, independent of the first-line period."""
    return str(period)+"\n"+"\n".join(f"0 {n} 0" for n in stamps)


class RefreshReview(unittest.TestCase):
    def test_main_buffer_wins_over_later_plain_windows(self):
        vri = "VRI-com.example.screen/.Activity#816"
        plain = ["8725cde com.example.screen/.Hidden#545",
                 "59be6d3 com.example.screen/.Hidden#554",
                 "f4c038b com.example.screen/.Activity#815"]
        layers = "\n".join([vri,*plain])
        self.assertEqual(select_layer(layers,"com.example.screen"),vri)
        self.assertIn(select_layer(layers,"com.example.screen",{vri}),plain)

    def test_preview_is_opt_in_and_yields_to_real_work(self):
        from pulselab.lab import Lab
        for mode in ["visible","hidden","no_handshake","recording","display","active","race"]:
            with self.subTest(mode=mode):
                serial = "OFFLINE"
                wire = Mock(serial=serial,role="monitor",usb=None if mode=="no_handshake" else 12345)
                wire.request.return_value = dict(wants_preview=mode!="hidden",preview_ms=500)
                screen = SimpleNamespace(serial=serial if mode=="display" else None)
                lab = SimpleNamespace(bridges={serial:wire},adb=Mock(),camera=None,store=Mock(),
                    sessions={serial:object()} if mode=="active" else {},screen=screen,
                    playing="",recording=serial if mode=="recording" else "",exit=Mock())
                lab.exit.is_set.side_effect = [False,True]
                def sample(preview):
                    if mode=="race":
                        lab.sessions[serial] = object()
                    return dict(fps=60,is_foreground=True)
                sampler = Mock()
                sampler.sample.side_effect = sample
                with patch("pulselab.lab.metrics.Sampler",return_value=sampler):
                    Lab.preview(lab,wire)
                if mode in ("visible","race"):
                    sampler.sample.assert_called_once_with(preview=True)
                else:
                    sampler.sample.assert_not_called()
                if mode=="visible":
                    wire.send_metrics.assert_called_once_with(dict(fps=60,is_foreground=True))
                else:
                    wire.send_metrics.assert_not_called()
                self.assertEqual(lab.store.mock_calls,[])

    def test_sf_period_is_distinct_from_actual_present_intervals(self):
        frames = Frames()
        t = 1_000_000_000
        stamps = [t+i*16_666_667 for i in range(61)]
        baseline = frames.sample(latency(stamps[:1]))
        self.assertIsNone(baseline["fps"])
        sample = frames.sample(latency(stamps))
        self.assertAlmostEqual(sample["fps"],60,places=1)
        self.assertAlmostEqual(sample["sf_refresh_hz"],120,places=1)
        self.assertFalse(sample["sf_suspect"])
        quiet = frames.sample(latency(stamps))
        self.assertIn(quiet["fps"],(0,None))
        self.assertFalse(quiet["frame_intervals_ms"])
        missing = frames.sample(latency([0,2**63-1]))
        self.assertIsNone(missing["fps"])
        self.assertFalse(missing["frame_intervals_ms"])

    def test_bridge_does_not_feed_phone_overlay_back_into_app_fps(self):
        # The phone can report the previous outgoing sample in its response.
        # Neither that echo nor the default display rate measures the target app.
        bridge = Bridge(Mock(), "OFFLINE")
        bridge.usb = 12345
        bridge.request = Mock(return_value=dict(elapsed_ms=9000,refresh_hz=90,fps=48))
        for fps in (60,0,None):
            row = dict(is_foreground=True, fps=fps, sf_refresh_hz=120, cpu_pct=30)
            bridge.enrich(row)
            query = parse_qs(urlsplit(bridge.request.call_args.args[0]).query)
            self.assertEqual(row["fps"],fps)
            self.assertEqual(row["sf_refresh_hz"],120)
            if fps is None:
                self.assertNotIn("fps",query)
            else:
                self.assertEqual(float(query["fps"][0]),fps)
        bridge.request.reset_mock()
        bridge.usb = None
        row = dict(fps=None)
        bridge.enrich(row)
        self.assertIsNone(row["fps"])
        bridge.request.assert_not_called()

    def test_game_surface_and_package_boundaries(self):
        package = "com.example.screen"
        vri = "VRI-com.example.screen/.Activity#816"
        game = "SurfaceView[com.example.screen/.Activity](BLAST)#820"
        rows = [vri, game, "Background for "+game,
                "SurfaceView[com.example.screen.extra/.Activity](BLAST)#822"]
        layers = "\n".join("RequestedLayerState{"+s+" parentId=810}" for s in rows)
        self.assertEqual(select_layer(layers,package),game)
        self.assertEqual(select_layer(layers,package,{game}),vri)
        self.assertIsNone(select_layer(layers,package,{game,vri}))


def synthetic_archive():
    """Two brightness requests. Each group has a 90 mW linear idle drift.

    Stored summaries deliberately disagree with the current and voltage so
    import must recompute the stages. APL 25 and APL 100 have different nits.
    """
    data = dict(schema=panel.SCHEMA,pattern=panel.PATTERN,level=70,active=False,
                model="离线样机",started=1800000000,levels=[20,75],apls=[25,100],
                warm=8,count=10,meter="manual",samples=[],stages=[])
    for group,(level,base,readings,increments) in enumerate([
        (20,1.00,[None,100,70,None],[0,.4,.9,0]),
        (75,1.20,[None,300,260,None],[0,.8,1.9,0]),
    ]):
        for order,apl in enumerate((0,25,100,0)):
            watts = base + .03*order + increments[order]
            data["stages"].append(dict(level=level,apl=apl,nits=readings[order],
                                       source="manual" if apl else "none",value=99,delta=98))
            for j in range(10):
                t = 8+j
                data["samples"].append(dict(t=t,clock=(group*4+order)*20+t,
                    level=level,apl=apl,active=True,battery_status=3,charging=False,
                    plugged=False,voltage_mv=4000,current_raw_ma=-250*watts,power_w=89))
    return data


class PanelArchiveReview(unittest.TestCase):
    def test_drift_threshold_is_inclusive_for_all_baselines(self):
        for first, last, passed in ((.44, .56, True), (.40, .52, True), (.44, .56001, False),
                                    (1, 1.15, True), (1.15001, 1, False)):
            with self.subTest(first=first, last=last):
                rows = [dict(value=n, apl=apl, mid=t)
                        for t, (n, apl) in enumerate(((first, 0), (2, 100), (last, 0)))]
                result = panel.calculate(rows, 3)[1]
                self.assertEqual(result["delta"] is not None, passed)

    def test_automatic_brightness_endpoints_are_recomputed_and_screened(self):
        data = synthetic_archive()
        data.update(meter="mk550t", meter_id="mk-0123456789abcdef")
        light = data["stages"][1]
        light.update(source="mk550t", nits=900, nits_start=100, nits_end=95, nits_drift_pct=0)
        accepted = panel.review(data)
        row = accepted["stages"][1]
        self.assertEqual((row["nits"], row["nits_drift_pct"], row["delta"]), (97.5, -5, .4))
        self.assertEqual(panel.review(accepted), accepted)
        light["nits_end"] = 94
        rejected = panel.review(data)
        self.assertIsNone(rejected["stages"][1]["delta"])
        self.assertEqual(panel.match(rejected["stages"], 25, 97)["kind"], "missing")
        for bad in (None, False, 0, 5001):
            light["nits_end"] = bad
            with self.subTest(value=bad), self.assertRaises(ValueError):
                panel.review(data)

    def test_manual_and_meter_provenance_survive_import(self):
        data = synthetic_archive()
        data["stages"][1]["source"] = "mk550t"
        with self.assertRaises(ValueError):
            panel.review(data)
        data.update(meter="mk550t")
        with self.assertRaises(ValueError):
            panel.review(data)
        data.update(meter_id="mk-0123456789abcdef")
        copy = panel.review(data)
        self.assertEqual(copy["meter_id"],data["meter_id"])
        self.assertEqual(copy["stages"][1]["source"],"mk550t")
        self.assertEqual(copy["stages"][2]["source"],"manual")
        for invalid in [None,False,0,1e-9,.0001,5000.01,-20,float("inf"),float("nan")]:
            data["stages"][1]["nits"] = invalid
            with self.subTest(nits=invalid),self.assertRaises(ValueError):
                panel.review(data)

    def test_request_sequence_and_input_immutability(self):
        data = synthetic_archive()
        original = deepcopy(data)
        self.assertEqual(panel.plan(panel.config(data)),
                         [(20,0),(20,25),(20,100),(20,0),(75,0),(75,25),(75,100),(75,0)])
        out = panel.review(data)
        self.assertEqual(data,original)
        self.assertEqual(panel.review(out),out)
        stages = out["stages"]
        self.assertEqual([s["delta"] for s in stages],[None,.4,.9,None,None,.8,1.9,None])
        self.assertEqual([s["base"] for s in stages],[None,1.03,1.06,None,None,1.23,1.26,None])
        self.assertEqual([s["nits"] for s in stages],[None,100,70,None,None,300,260,None])
        self.assertEqual(out["samples"][0]["power_w"],1)

    def test_drift_compensation_uses_elapsed_time_not_step_number(self):
        data = synthetic_archive()
        # A delayed second black reference pushes its midpoint to t+90.
        for p in data["samples"][30:]:
            p["clock"] += 30
        stages = panel.review(data)["stages"]
        self.assertEqual([s["base"] for s in stages[1:3]],[1.02,1.04])
        self.assertEqual([s["delta"] for s in stages[1:3]],[.41,.92])
        self.assertEqual(stages[5]["delta"],.8)

    def test_truncated_or_drifting_black_blocks_differential(self):
        for cut in [20,29,30,39]:
            data = synthetic_archive()
            data["samples"] = data["samples"][:cut]
            entries = panel.review(data)["stages"]
            self.assertEqual(len(entries),cut//10)
            self.assertTrue(all(s["delta"] is None for s in entries))
        for fault in [None,-500]:
            data = synthetic_archive()
            for p in data["samples"][30:40]:
                p["current_raw_ma"] = fault
            stages = panel.review(data)["stages"]
            self.assertIsNone(stages[1]["delta"])
            self.assertIsNone(stages[2]["delta"])
            self.assertEqual(stages[5]["delta"],.8)

    def test_archive_rejects_clock_pattern_and_supply_conflicts(self):
        for fields in [dict(charging=True),dict(plugged=None),dict(active=False),
                       dict(is_foreground=False),dict(simulated=True),dict(level=75),
                       dict(apl=100),dict(apl=25.0),dict(clock=1),dict(clock=29.04),
                       dict(t=7.99),dict(t=None)]:
            data = synthetic_archive()
            data["samples"][11].update(fields)
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                panel.review(data)
        for fields in [dict(pattern="other"),dict(apls=[25]),dict(apls=[0,25,100]),
                       dict(apls=[100,25]),dict(levels=[20,20]),dict(levels=[True,75])]:
            data = dict(synthetic_archive(),**fields)
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                panel.review(data)

    def test_old_apk_does_not_answer_a_new_apl_request(self):
        fake = Mock()
        sweep = panel.PanelSweep(fake,Path("."))
        battery = ("AC powered: false\nUSB powered: false\nWireless powered: false\n"
                   "status: 3\nvoltage: 4000\nlevel: 60\n")
        old = battery+"PULSEWHITE level=20 current=-500000 active=1"
        for text in (old,old+" apl=100",old.replace("active=1","active=0")+" apl=25"):
            fake.shell.return_value = text
            with self.assertRaises(ValueError):
                sweep.point(20,25)
        fake.shell.return_value = old+" apl=25"
        self.assertEqual(sweep.point(20,25)["power_w"],2)


class CrossDeviceReview(unittest.TestCase):
    @staticmethod
    def pair():
        first = synthetic_archive()
        second = synthetic_archive()
        second["model"] = "离线样机 B"
        # A different phone uses different slider settings to reach 200 nit.
        second["levels"] = [15,90]
        for row in second["samples"]+second["stages"]:
            row["level"] = {20:15,75:90}[row["level"]]
        for p in second["samples"]:
            if p["apl"]==25:
                p["current_raw_ma"] -= 50  # 200 mW higher at 4 V
        second["stages"][1]["nits"] = 140
        second["stages"][5]["nits"] = 260
        return dict(runs=[first,second],apl=25,target=200)

    def test_matching_is_by_measured_nit_and_same_apl_not_slider(self):
        job = self.pair()
        a,b = panel.comparison(job)
        self.assertEqual([a["kind"],b["kind"]],["linear","linear"])
        self.assertEqual([a["levels"],b["levels"]],[[20,75],[15,90]])
        self.assertEqual([a["span"],b["span"]],[[100,300],[140,260]])
        self.assertEqual([a["value"],b["value"]],[.6,.8])
        self.assertAlmostEqual(a["system"]-a["base"],.6)
        self.assertAlmostEqual(b["system"]-b["base"],.8)
        self.assertEqual(panel.comparison(dict(job,apl=100,target=165))[0]["value"],1.4)
        exact,outside = panel.comparison(dict(job,target=100))
        self.assertEqual((exact["kind"],exact["value"]),("exact",.4))
        self.assertEqual((outside["kind"],outside["value"]),("missing",None))

    def test_match_refuses_extrapolation_duplicates_holes_and_bad_brackets(self):
        good = panel.review(synthetic_archive())["stages"]
        rows = [r for r in good if r["apl"]==25]
        for key in ("nits","value","delta","base"):
            failed = dict(rows[0],level=50,nits=180)
            failed[key] = None
            with self.subTest(gap=key):
                result = panel.match([rows[0],failed,rows[1]],25,200)
                self.assertEqual((result["kind"],result["value"]),("missing",None))
        for fields in (dict(nits=100),dict(nits=90),dict(delta=-.1)):
            with self.subTest(invalid=fields):
                self.assertEqual(panel.match([rows[0],dict(rows[1],**fields)],25,200)["kind"],"missing")
        for apl,target in [(0,200),(10,200),(25,99),(25,301),(25,None),(25,True),(25,float("nan"))]:
            with self.subTest(apl=apl,target=target):
                self.assertEqual(panel.match(good,apl,target)["kind"],"missing")
        for runs in [[],[synthetic_archive()]*5]:
            with self.assertRaises(ValueError):
                panel.comparison(dict(runs=runs,apl=25,target=200))

    def test_export_recomputes_archives_and_keeps_missing_cells_empty(self):
        image = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                 "+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        job = dict(self.pair(),target=100,comparison=image,curves=image)
        job["runs"][0]["model"] = "=42"
        job["runs"][1]["model"] = "=42"
        job["runs"][1]["started"] += 1
        broken = base64.b64encode(base64.b64decode(image)[:8]).decode("ascii")
        with self.assertRaises(ValueError):
            panel_export.export(dict(job,comparison=broken))
        data = base64.b64decode(panel_export.export(job),validate=True)
        with zipfile.ZipFile(io.BytesIO(data)) as root:
            def read_csv(name):
                return list(csv.DictReader(io.StringIO(root.read(name).decode("utf-8-sig"))))
            self.assertIsNone(root.testzip())
            self.assertEqual(root.read("comparison.png"),base64.b64decode(image))
            a,b = read_csv("comparison.csv")
            self.assertFalse(a["model"].startswith("="))
            self.assertEqual((a["run_index"],b["run_index"]),("1","2"))
            self.assertNotEqual(a["started"],b["started"])
            self.assertEqual(a["origin"],"manual")
            self.assertEqual(a["window_pct"],"20")
            self.assertEqual((a["kind"],float(a["delta_W"])),("exact",.4))
            self.assertEqual((b["kind"],b["delta_W"],b["system_W"]),("missing","",""))
            self.assertEqual(len(read_csv("stages.csv")),16)
            for i in (1,2):
                record = json.loads(root.read(f"run-{i}.json"))
                self.assertEqual(panel.review(record),record)
                rows = read_csv(f"raw-{i}.csv")
                self.assertEqual(len(rows),80)
                self.assertEqual(float(rows[0]["W"]),1)


class MeterReview(unittest.TestCase):
    serial = "mk-0123456789abcdef"
    other = "mk-ffff0123456789ab"

    def fake(self, listing=None, responses=()):
        from pulselab.meter import Meter
        readings = iter(responses)
        def invoke(op, serial):
            if op == "list":
                self.assertEqual(serial,"")
                return listing if listing is not None else f"PORT\t{self.serial}\n"
            self.assertEqual((op,serial),("read",self.serial))
            return next(readings)
        with patch.dict("os.environ", PULSELAB_MK550T_ID=""):
            return Meter(invoke=invoke)

    def test_device_identity_change_does_not_repeat_old_measurement(self):
        meter = self.fake(responses=[
            f"XYZ\t{self.serial}\tMK550T\t1.2\t350.0\t3.0\n",
            f"XYZ\t{self.other}\tMK550T\t1.2\t888.0\t3.0\n"])
        self.addCleanup(meter.close)
        status = meter.status()
        self.assertTrue(status["available"])
        self.assertEqual(status["serial"],self.serial)
        self.assertEqual(meter.measure(),350)
        with self.assertRaises(RuntimeError):
            meter.measure()

    def test_incomplete_nonfinite_and_wrong_unit_reports(self):
        for text in [f"XYZ\t{self.serial}\tMK550T\t1\t{bad}\t2\n"
                     for bad in ("nan","inf","-1","0","300 nit","5000.01","0.0009")]+["","XYZ\t0\n"]:
            meter = self.fake(responses=[text])
            self.addCleanup(meter.close)
            with self.subTest(reading=text),self.assertRaises(RuntimeError):
                meter.measure()

    def test_no_guessed_instrument_if_missing_or_ambiguous(self):
        for listing in ("",f"PORT\t{self.serial}\nPORT\t{self.other}\n"):
            meter = self.fake(listing)
            self.addCleanup(meter.close)
            self.assertFalse(meter.status()["available"])
            with self.assertRaises(RuntimeError):
                meter.measure()

    def test_luminance_is_bracketed_by_focus_checks_and_black_is_skipped(self):
        sweep = panel.PanelSweep(Mock(),Path("."))
        sweep.info.update(meter="mk550t")
        meter = Mock()
        meter.measure.return_value = 350
        sweep.point = Mock(return_value={})
        self.assertIsNone(sweep.illuminate(meter,75,0,1))
        meter.measure.assert_not_called()
        light = sweep.illuminate(meter,75,25,1)
        self.assertEqual(light["source"],"mk550t")
        self.assertEqual(light["nits"],350)
        self.assertEqual(sweep.point.call_count,2)
        sweep.point.side_effect = [{},ValueError("焦点已切换")]
        with self.assertRaises(ValueError):
            sweep.illuminate(meter,75,25,1)

    def test_two_exposures_per_white_window_and_reload_after_disconnect(self):
        for end in (198, RuntimeError("已断开")):
            with self.subTest(end=end), tempfile.TemporaryDirectory() as folder:
                sweep = panel.PanelSweep(Mock(), Path(folder))
                sweep.adb.shell.return_value = ("AC powered: false\nUSB powered: false\n"
                                                "Wireless powered: false\nstatus: 3\n")
                sweep.show = Mock()
                sweep.set_level = Mock()
                sweep.point = lambda level, apl: dict(
                    level=level, apl=apl, current_raw_ma=-500 if apl else -250, voltage_mv=4000,
                    power_w=2 if apl else 1, battery_status=3, active=True, charging=False, plugged=False)
                elapsed = [0.]

                def advance(delta):
                    elapsed[0] += delta
                    return False

                sweep.cancel.wait = advance
                meter = Mock()
                meter.status.return_value = dict(available=True, serial=self.serial)
                meter.measure.side_effect = [200, end]
                with patch("pulselab.meter.Meter", return_value=meter), patch.object(panel, "time") as clock:
                    clock.monotonic.side_effect = lambda: elapsed[0]
                    clock.time.side_effect = lambda: 1800000000 + elapsed[0]
                    sweep.start("fixture", "test", dict(
                        levels=[50], apls=[100], count=10, warm=3, meter="mk550t"))
                    sweep.thread.join(3)
                    self.assertFalse(sweep.thread.is_alive())
                self.assertEqual(meter.measure.call_count, 2)
                meter.close.assert_called_once_with()
                record = json.loads(Path(sweep.info["archive"]).read_text(encoding="utf8"))
                row = panel.review(record)["stages"][1]
                if isinstance(end, Exception):
                    self.assertEqual(row["meter_error"], "已断开")
                    self.assertIsNone(row["delta"])
                else:
                    self.assertEqual((row["nits"], row["delta"]), (199, 1))


if __name__ == "__main__":
    unittest.main()
