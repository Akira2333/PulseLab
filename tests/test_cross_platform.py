"""Exercise the shared library with concurrent mocked Android and iOS sources."""
import csv
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from pulselab import projects
from pulselab.ios import SampleBuilder
from pulselab.lab import Lab
from pulselab.store import Store, encode


KEY = "ios-0123456789abcdef"
DEVICE = dict(id=KEY, model="iPhone17,1", version="18.4", build="TEST")


def sample(t, fps):
    # The battery erroneously reports unplugged even on USB. Never count USB watts.
    battery = dict(plugged=False, charging=False, ma=-1000, mv=4000, updated=500+t,
                   temperature=31, level=42)
    return dict(kind="sample", at=t, frame_rx=t, fps=fps, battery_rx=t, battery=battery)


def csv_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


class CrossPlatformLibrary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lab = Lab(self.root, self.root, discover=False)
        self.addCleanup(self.lab.close)
        self.store = self.lab.store

    def api(self, op, **body):
        return self.lab.handle(op, body)

    def wait_for(self, ready):
        deadline = time.monotonic() + 5
        while not ready() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(ready())

    def ios_run(self, transport="wifi"):
        rid = self.store.start("iOS 采集", DEVICE["model"], KEY, "", 1)
        builder = SampleBuilder(transport)
        for t in range(5):
            self.store.append(rid, t, builder.sample(sample(t, 60), t))
        self.store.finish(rid)
        return rid

    def archive(self, ids, fmt):
        raw = self.api("runs-export", ids=ids, format=fmt)
        with ZipFile(io.BytesIO(raw)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def test_simultaneous_android_and_ios_through_local_api(self):
        # Enable only a mocked worker, with no discovery thread, real USB or ADB.
        self.lab.ios.enabled = True
        done = threading.Event()

        def events(python, script, stop, device, transport, bundle_id=""):
            if not device:
                yield dict(DEVICE, kind="device", transport=transport)
                return
            yield dict(DEVICE, kind="connected", transport=transport)
            for t, fps in enumerate((0, None, 30, 60)):
                yield dict(sample(t, fps), resources={"app_cpu_pct":[128, t], "gpu_pct":[0, t]}
                           if bundle_id else {})
            done.set()
            stop.wait(10)

        serial = "MOCK"
        self.lab.devices = [dict(serial=serial, model="Android 1")]
        self.lab.units[serial] = "android-test"
        self.lab.bridges[serial] = Mock(serial=serial, link="ADB", usb=False, verified=False,
                                        role="", error="")
        def read():
            return dict(is_foreground=True, foreground="org.example.game", sf_layer="Surface",
                        fps=60, sf_frames=60, sf_elapsed_s=1, frame_intervals_ms=[16.667]*60,
                        charging=False, current_ma=-750, voltage_mv=4000)

        with patch("pulselab.ios.locate", return_value=(Path(__file__), Path(__file__))), \
             patch("pulselab.ios._events", events), patch("pulselab.lab.hardware.describe", return_value={}), \
             patch("pulselab.lab.metrics.Sampler") as sampler:
            sampler.return_value.sample.side_effect = read
            self.api("ios-scan", transport="usb")
            self.wait_for(lambda: not self.lab.ios.state()["busy"])
            android = self.api("start", serial=serial, name="Android", package="org.example.game")
            apple = self.api("ios-start", device=KEY, name="USB 采集", transport="usb",
                             bundle_id="com.example.test-1", profile={"target_fps": 30})
            self.assertTrue(done.wait(5), self.lab.ios.state()["error"])
            self.wait_for(lambda: len(self.store.points(android)) >= 2)
            state = self.api("state")
            self.assertEqual((state["sessions"][serial]["id"], state["ios"]["id"]), (android, apple))
            runs = {r["id"]: r for r in state["runs"]}
            self.assertEqual((runs[android]["fps_scope"], runs[apple]["fps_scope"]), ("foreground","screen"))
            self.assertEqual(runs[apple]["ios_transport"], "usb")
            self.assertTrue(all(r["open"] for r in runs.values()))
            self.api("ios-stop", id=apple)
            self.wait_for(lambda: not self.lab.ios.state()["busy"])
            self.assertIn(serial, self.api("state")["sessions"])
            self.api("stop", id=android, serial=serial)
            self.wait_for(lambda: serial not in self.api("state")["sessions"])

        ids = [android, apple]
        android_summary, apple_summary = [self.api("report", id=i)["summary"] for i in ids]
        self.assertEqual((android_summary["fps"], android_summary["power_w"]), (60, 3))
        self.assertEqual((apple_summary["fps"], apple_summary["fps_coverage"]), (30, 75))
        self.assertEqual(apple_summary["battery_c"], 31)
        self.assertEqual((apple_summary["app_cpu_pct"], apple_summary["gpu_pct"]), (128, 0))
        self.assertEqual((apple_summary["target_fps"], apple_summary["sample_meet_pct"]), (30, 66.67))
        for field in ("wh", "power_w", "mj_per_frame", "low_1_fps", "p99_ms", "sf_gaps", "meet_pct"):
            self.assertIsNone(apple_summary[field], field)

        rows = csv_rows(self.archive(ids, "summary")["summary.csv"])
        self.assertEqual([r["fps_scope"] for r in rows], ["foreground", "screen"])
        self.assertEqual([r["fps_method"] for r in rows], ["counted", "sampled"])
        self.assertEqual([r["power_w"] for r in rows], ["3.0", ""])
        self.assertEqual((rows[1]["ios_transport"], rows[1]["wh"], rows[1]["sf_gaps"]), ("usb", "", ""))
        values = csv_rows(self.archive(ids, "csv")[f"run-{apple}.csv"])
        self.assertEqual([v["fps"] for v in values], ["0", "", "30", "60"])
        self.assertTrue(all(v["ios_transport"] == "usb" and not v["power_w"] for v in values))
        html = self.archive(ids, "html")[f"run-{apple}.html"].decode()
        self.assertIn("iOS 整屏 / USB", html)
        self.assertIn("Core Animation", html)
        for value in ("Wi-Fi", "SurfaceFlinger", KEY):
            self.assertNotIn(value, html)
        comparison = self.api("compare", ids=ids)
        self.assertTrue(comparison["mixed_scope"])
        self.assertTrue(comparison["note"])
        self.assertEqual([r["id"] for r in comparison["runs"]], ids)
        ios = next(r for r in comparison["runs"] if r["ios_screen"])
        self.assertEqual((ios["fps_scope"], ios["ios_transport"], ios["power_w"], ios["wh"]),
                         ("screen", "usb", None, None))
        self.assertEqual(ios["fps"], 30)
        with self.assertRaises(ValueError):
            self.api("compare", ids=[apple, self.store.examples()[0]])
        archive = self.archive(ids, "project")
        for rid in ids:
            copy = self.lab.handle("project-import", archive[f"run-{rid}.pulselab"])
            self.assertEqual(self.api("report", id=rid)["summary"], self.api("report", id=copy)["summary"])
            self.assertEqual(self.api("points", id=rid), self.api("points", id=copy))

    def test_previous_wifi_cache_and_missing_range_retain_source(self):
        rid = self.ios_run()
        with self.store.open() as con:
            stats = json.loads(con.execute("SELECT stats FROM runs WHERE id=?", (rid,)).fetchone()[0])
            stats.pop("ios_transport")
            stats.pop("fps_scope")
            con.execute("UPDATE runs SET stats=? WHERE id=?", (encode(stats), rid))
        meta = Store(self.store.db).meta(rid)
        self.assertEqual((meta["fps_scope"], meta["ios_transport"], meta["power_w"]), ("screen", "wifi", 4))
        self.assertIn("iOS 整屏 / Wi-Fi", self.api("html", id=rid))
        empty = self.api("report", id=rid, start=100)["summary"]
        self.assertEqual((empty["fps_scope"], empty["ios_transport"], empty["wh"]), ("screen", "wifi", None))
        zero = self.store.start("未连接", DEVICE["model"], KEY, "", 1)
        self.assertTrue(self.store.meta(zero)["ios_screen"])
        self.store.finish(zero)
        self.assertTrue(self.store.meta(zero)["ios_screen"])

    def test_import_rejects_mixed_transport_usb_watts_and_frame_counters(self):
        rid = self.ios_run()
        export = self.api("project-export", id=rid)
        for change in ("mixed", "power", "frames"):
            obj = json.loads(export)
            del obj["sha256"]
            if change == "mixed":
                obj["samples"][0]["link"] = "iOS USB"
            elif change == "power":
                for point in obj["samples"]:
                    point["link"] = "iOS USB"
            else:
                obj["samples"][0]["sf_frames"] = 60
            obj["sha256"] = projects._digest(obj)
            with self.assertRaises(ValueError):
                self.lab.handle("project-import", encode(obj).encode())
        self.assertEqual([r["id"] for r in self.store.runs()], [rid])

    def test_attached_intervals_are_distinct_from_samples_in_all_views(self):
        rid = self.ios_run("usb")
        text = "frame_ms\n" + "2\n"*998 + "20\n80\n"
        self.api("ios-frames-import", id=rid, revision=0, text=text, offset=1)
        clone = self.lab.handle("project-import", self.api("project-export", id=rid))
        ids = [rid, clone]
        for row in [self.store.meta(rid), self.api("report", id=rid)["summary"],
                    *self.api("compare", ids=ids)["runs"]]:
            self.assertEqual((row["fps"], row["sample_low_1_fps"]), (60, None))
            self.assertEqual((row["intervals"], row["frame_source"]), (1000, "external"))
            self.assertEqual((row["p95_ms"], row["low_01_fps"], row["frame_budget_miss_pct"]),
                             (2, 12.5, .2))
        html = self.api("html", id=clone)
        self.assertIn("外部导入的逐帧记录", html)
        self.assertIn("逐帧 0.1% Low", html)
        for row in csv_rows(self.archive(ids, "summary")["summary.csv"]):
            self.assertEqual((row["frame_source"], row["sample_low_1_fps"]), ("external", ""))
            self.assertEqual(float(row["low_01_fps"]), 12.5)
        for row in self.api("compare", ids=ids, start=0, end=.5)["runs"]:
            self.assertEqual((row["frame_source"], row["intervals"], row["low_1_fps"]),
                             ("external", 0, None))

    def test_target_and_resource_stats_survive_edits_compare_and_export(self):
        from pulselab.insights import profile
        prior = profile({"target_fps": 120})
        android = self.store.start("Android", "Android", "android-test", "org.demo", 1, profile=prior)
        self.store.append(android, 0, dict(t=0, seq=0, is_foreground=True, fps=50, app_cpu_pct=14,
                                         frame_intervals_ms=[10]*1000))
        self.store.finish(android)
        bundle = "com.example.demo-2026"
        settings = profile({"target_fps": 90, "fps_floor": 80})
        rid = self.store.start("目标应用", DEVICE["model"], KEY, bundle, 1, profile=settings)
        self.assertEqual(self.store.last_profile(), prior)
        builder = SampleBuilder("usb", bundle)
        for t in range(101):
            event = sample(t, 0 if t == 0 else 30 if t == 1 else 90)
            resources = dict(cpu_pct=23, gpu_pct=0, app_cpu_pct=178, rx_kbs=120, tx_kbs=30,
                             ios_free_mb=620-t, ios_footprint_mb=140+t, mem_mb=5000, mem_total_mb=6000,
                             app_rss_mb=315+t, ios_app_rx_kbs=68, ios_app_tx_kbs=22,
                             gpu_renderer_pct=51, gpu_tiler_pct=17, ios_read_kbs=t, ios_write_kbs=0,
                             ios_app_rx_pps=2, ios_app_tx_pps=3)
            event["resources"] = {k:[v, t] for k,v in resources.items()}
            point = builder.sample(event, t)
            self.store.append(rid, t, point)
        self.store.finish(rid)
        ids = [android, rid]
        comparison = self.api("compare", ids=ids)["runs"]
        self.assertEqual((comparison[0]["frame_source"], comparison[0]["low_01_fps"]), ("sf", 100))
        self.assertEqual(comparison[0]["frame_budget_miss_pct"], 100)
        self.assertEqual([r["app_cpu_basis"] for r in comparison], ["all_cores", "single_core"])
        expected = dict(sample_low_1_fps=15, sample_fps_count=101, sample_low_count=2,
                        sample_meet_pct=98.02, fps_stability_pct=98.02, fps_median=90,
                        low_streak_s=1, low_total_s=1, fps_floor=80, target_fps=90,
                        ios_footprint_max=240, app_cpu_pct=178, rx_kbs=120, gpu_pct=0,
                        app_rss_max=415, ios_free_min=520, cpu_pct=23, frame_source=None,
                        gpu_renderer_pct=51, gpu_tiler_pct=17, ios_read_kbs=50, ios_write_kbs=0,
                        ios_app_rx_pps=2, ios_app_tx_pps=3,
                        low_1_fps=None, p99_ms=None, intervals=0)
        for summary in (self.store.meta(rid), comparison[1], self.api("report", id=rid)["summary"]):
            self.assertEqual({k: summary[k] for k in expected}, expected)
        csv_row = csv_rows(self.archive(ids, "summary")["summary.csv"])[1]
        self.assertEqual((float(csv_row["sample_low_1_fps"]), csv_row["low_1_fps"]), (15, ""))
        self.assertEqual(csv_row["package"], bundle)
        html = self.api("html", id=rid)
        self.assertIn(bundle, html)
        self.assertIn("平均应用磁盘读", html)
        self.assertEqual(float(csv_row["ios_app_rx_pps"]), 2)
        self.assertIn("采样窗低 1%", html)
        self.assertNotIn("逐帧 1% Low", html)
        self.assertIn("单核为 100%", html)
        self.api("edit", id=rid, revision=0, action="exclude", start=0, end=0)
        edited = self.store.meta(rid)
        self.assertEqual((edited["sample_low_1_fps"], edited["fps_floor"]), (30, 80))
        archive = self.api("project-export", id=rid)
        new = self.lab.handle("project-import", archive)
        self.assertEqual(self.store.meta(new)["package"], bundle)
        self.assertEqual(self.api("report", id=rid)["summary"], self.api("report", id=new)["summary"])
        self.assertIsNone(self.api("compare", ids=[new, rid], start=2)["runs"][0]["sample_low_1_fps"])
        for change in ("invalid_bundle", "resource"):
            obj = json.loads(archive)
            del obj["sha256"]
            if change == "invalid_bundle":
                obj["run"]["package"] = "com.ignored/other"
            else:
                obj["samples"][0]["gpu_pct"] = 120
            obj["sha256"] = projects._digest(obj)
            with self.assertRaises(ValueError):
                self.lab.handle("project-import", encode(obj).encode())


class FrameWindowMetrics(unittest.TestCase):
    def test_ios_dropout_coverage_and_unknown_power_source(self):
        from pulselab.insights import measures, profile
        from pulselab.sampling import battery_power
        builder = SampleBuilder("wifi")
        points = [builder.sample(sample(t,60) if t<5 else {"at":t},i)
                  for i,t in enumerate([0,1,2,3,4,5,6,8,9])]
        stats = measures(points,profile({}),1)
        self.assertEqual((stats["sample_coverage"],stats["fps_coverage"],stats["sample_expected"]),(50,50,10))
        for point in points:
            point["link"]="bogus"
            self.assertIsNone(battery_power(point))
            with self.assertRaises(ValueError):
                projects._validate_point(point,point["seq"],-1)
        self.assertIsNone(measures(points,profile({}),1)["power_w"])

    def stats(self, values, changes=None):
        from pulselab.analysis import summarize
        changes = changes or {}
        rows = [dict(dict(t=i, seq=i, fps=v, is_foreground=True), **changes.get(i, {}))
                for i,v in enumerate(values)]
        return summarize(iter(rows))

    def test_sample_tail_is_a_mean_of_rates_not_frame_intervals(self):
        self.assertIsNone(self.stats([60] * 99)["sample_low_1_fps"])
        self.assertEqual(self.stats([60]*99+[0])["sample_low_1_fps"], 0)
        self.assertEqual(self.stats([60]*99+[0, 20])["sample_low_1_fps"], 10)
        self.assertIsNone(self.stats([60]*99+[None, -1, False, float("inf")])["sample_low_1_fps"])
        zero = self.stats([0]*101)
        self.assertEqual((zero["fps_stability_pct"], zero["fps_median"]), (100, 0))
        self.assertIsNone(zero["fps_cv_pct"])
        rates = self.stats([47.9, 48, 60, 72, 72.1])
        self.assertEqual((rates["fps_median"], rates["fps_stability_pct"]), (60, 60))
        self.assertEqual(rates["sample_meet_pct"], 60)
        self.assertIsNone(self.stats([None])["low_streak_s"])

    def test_low_streak_respects_missing_measurements_and_edits(self):
        self.assertEqual(self.stats([20, 20, 0, 50, 20, 20])["low_total_s"], 3)
        for gap in (dict(simulated=True), dict(error="断开"), dict(is_foreground=False), dict(fps=None),
                    dict(sf_suspect=True), dict(sf_note="环形记录缺失")):
            with self.subTest(gap=gap):
                result = self.stats([20]*5, {2:gap})
                self.assertEqual((result["low_streak_s"], result["low_total_s"]), (1, 2))
                self.assertEqual(result["sample_fps_count"], 4)
        for seam in (dict(splice_before=True), dict(break_before=True), dict(t=3.8)):
            result = self.stats([20]*4, {3:seam})
            self.assertEqual((result["low_streak_s"], result["low_total_s"]), (2, 2))

    def test_real_frame_tail_boundaries_nearest_rank_and_slowest_fraction(self):
        from pulselab.insights import frame_stats
        self.assertIsNone(frame_stats([10]*999)["low_01_fps"])
        row = frame_stats([10]*950 + [20]*49 + [100])
        self.assertEqual((row["p95_ms"], row["p99_ms"], row["low_01_fps"]), (10, 20, 10))
        self.assertEqual(row["low_1_fps"], round(1000/28, 2))
        self.assertEqual(frame_stats([10]*999+[20, 80])["low_01_fps"], 20)
