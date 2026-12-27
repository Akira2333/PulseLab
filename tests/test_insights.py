"""Offline regression cases for measurement settings, reports, plugins and session APIs."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pulselab import extensions, insights
from pulselab.analysis import CrossCheck, battery_power, summarize
from pulselab.bridge import Bridge
from pulselab.lab import Lab, Session
from pulselab.store import Store, encode


def point(t=0, **values):
    p = dict(t=t, is_foreground=True, foreground="org.fixture", sf_layer="Surface A",
             fps=60, charging=False, current_ma=-1000, voltage_mv=4000)
    p.update(values)
    p["power_w"] = battery_power(p)
    return p


class ProfileAndFrames(unittest.TestCase):
    def test_profile_defaults_boundaries_and_independent_sessions(self):
        base = insights.profile()
        self.assertEqual(base, {k: rule[0] for k, rule in insights.RULES.items()})
        custom = insights.profile({"target_fps": 120, "fps_floor": 105, "duration": 86400})
        self.assertEqual(custom["fps_floor"], 105)
        self.assertEqual(custom["duration"], 86400)
        custom["consecutive"] = 2
        self.assertEqual(insights.profile(), base)
        for data in (False, [], {"other": 1}, {"fps_floor": 51, "target_fps": 50},
                     {"duration": -1}, {"duration": 86401}, {"consecutive": True},
                     {"pss_interval": 0}, {"pss_interval": 1.5}, {"cpu_ceiling": 101}):
            with self.subTest(data=data):
                self.assertRaises(ValueError, insights.profile, data)

    def test_thresholds_are_inclusive_except_fps_and_ignore_missing_data(self):
        settings = insights.profile({"fps_floor": 45, "cpu_ceiling": 84,
                                     "temp_ceiling": 41, "slow_frame_ms": 80})
        p = point(fps=45, frame_max_ms=80, cpu_pct=84, battery_c=41)
        self.assertEqual(len(insights.violations(p, settings)), 3)
        self.assertEqual(len(insights.violations(dict(p, fps=44.9), settings)), 4)
        self.assertEqual(insights.violations(dict(p, is_foreground=False), settings), [])
        self.assertEqual(insights.violations(point(fps=None, cpu_pct=float("nan")), settings), [])

    def test_nearest_rank_and_slowest_percent_use_different_statistics(self):
        self.assertIsNone(insights.frame_stats([])["p99_ms"])
        self.assertIsNone(insights.frame_stats([10] * 99)["low_1_fps"])
        result = insights.frame_stats([10] * 198 + [20, 80])
        self.assertEqual(result["intervals"], 200)
        self.assertEqual(result["p99_ms"], 10)
        # 1% low uses the inverse mean of the slowest two intervals, not the P99.
        self.assertEqual(result["low_1_fps"], 20)
        self.assertEqual(insights.intervals({"frame_intervals_ms": [
            None, True, 0, -2, float("inf"), 10, 16.667]}), [10, 16.667])

    def test_rolling_window_evicts_old_frames_and_resets_across_gaps(self):
        rolling = insights.RollingFrames()

        def update(ms, **extra):
            p = point(frame_intervals_ms=ms, **extra)
            rolling.update(p)
            return p["low_1_fps"]

        self.assertIsNone(update([10] * 99))
        self.assertEqual(update([10]), 100)
        self.assertEqual(update([20] * 300), 50)
        self.assertEqual(update([10] * 300), 100)
        for change in (dict(sf_layer="Surface B"), dict(foreground="org.other"),
                       dict(sf_note="环形记录缺失"), dict(is_foreground=False)):
            self.assertEqual(update([10] * 100), 100)
            self.assertIsNone(update([10], **change))
        self.assertIsNone(update([]))
        self.assertIsNone(update([10]))

    def test_sf_evidence_without_fps_and_resets_on_layer_or_focus_change(self):
        check = CrossCheck(2)
        suspect = point(sf_suspect=True, fps=None)
        self.assertFalse(check.calculate(suspect)["alerts"])
        self.assertTrue(check.calculate(suspect)["alerts"])
        self.assertFalse(check.calculate(dict(suspect, sf_layer="Surface B"))["alerts"])
        self.assertFalse(check.calculate(dict(suspect, is_foreground=False))["alerts"])
        self.assertFalse(check.calculate(suspect)["alerts"])
        self.assertFalse(check.calculate(dict(suspect, foreground="org.other"))["alerts"])
        self.assertFalse(check.calculate(point(fps=None))["alerts"])


class IntervalReports(unittest.TestCase):
    def test_inclusive_range_foreground_coverage_and_aligned_energy(self):
        rows = [point(0, fps=999), point(1, frame_intervals_ms=[10] * 98 + [20, 100],
                                       app_mem_mb=1024, jank=1),
                point(2, fps=35, current_ma=-1500, app_mem_mb=1024,
                      app_mem_cached=True, sf_note="环形记录缺失", jank=0),
                point(3, is_foreground=False, fps=999, frame_intervals_ms=[500]),
                point(4, fps=None, current_ma=None), point(5, fps=999)]
        s = insights.interval_report(rows, insights.profile(), start=1, end=4)["summary"]
        self.assertEqual((s["start"], s["end"], s["active"], s["samples"]), (1, 4, 3, 4))
        self.assertEqual((s["fps_count"], s["fps_coverage"], s["meet_pct"]), (2, 66.67, 50))
        self.assertEqual((s["fps_min"], s["fps_max"], s["drops"]), (35, 60, None))
        self.assertEqual((s["intervals"], s["slow_count"], s["jank_total"]), (100, 1, 1))
        self.assertEqual((s["frame_max_ms"], s["p99_ms"], s["low_1_fps"]), (100, 20, 10))
        self.assertEqual((s["sf_gaps"], s["cached_pss"], s["app_mem_max"]), (1, 1, 1024))
        self.assertEqual((s["power_samples"], s["seconds"], s["power_w"]), (2, 1, 5))
        self.assertIsNone(s["mj_per_frame"])  # A truncated ring cannot represent the whole second.

    def test_efficiency_counts_only_the_frames_in_the_selected_interval(self):
        for first, second, expected in ((120, 30, 100), (30, 120, 25), (60, 60, 50)):
            rows = [point(t, fps=n, sf_frames=n, current_ma=-750, frame_intervals_ms=[1000/n]*n)
                    for t, n in enumerate((first, second), 1)]
            with self.subTest(first=first, second=second):
                s = insights.interval_report(rows, insights.profile(), start=1, end=2)["summary"]
                self.assertEqual((s["fps"], s["energy_frames"], s["intervals"]), (second, second, second))
                self.assertEqual((s["energy_method"], s["mj_per_frame"]), ("counted", expected))
                self.assertEqual(rows[0]["fps"], first)  # Selection never mutates the original.

    def test_real_counts_cover_static_periods_and_use_the_device_window(self):
        rows = [point(0, fps=None, sf_frames=None), point(1, fps=0, sf_frames=0),
                point(2, fps=60, sf_frames=60)]
        result = summarize(iter(rows))
        self.assertEqual((result["fps"], result["energy_frames"], result["energy_seconds"]), (30, 60, 2))
        self.assertEqual(result["mj_per_frame"], 133.333)
        rows[2].update(t=2.5, sf_elapsed_s=2)
        timed = summarize(rows)
        self.assertEqual((timed["fps"], timed["energy_seconds"], timed["mj_per_frame"]), (20, 3, 200))

    def test_legacy_rate_estimates_are_labelled_and_mixed_support_is_explicit(self):
        rows = [point(0, fps=120), point(1, fps=40)]
        stats = summarize(rows)
        self.assertEqual((stats["energy_method"], stats["mj_per_frame"]), ("estimated", 100))
        rows.append(point(2, sf_frames=60))
        stats = summarize(rows)
        self.assertEqual((stats["energy_method"], stats["mj_per_frame"]), ("mixed", 80))
        rows.append(point(3, sf_frames=30, sf_note="环形记录缺失"))
        self.assertEqual(summarize(rows)["energy_frames"], 100)

    def test_latency_quality_excludes_edit_holes_and_detects_failures(self):
        rows = [point(0, sample_latency_ms=100), point(3.2, sample_latency_ms=100),
                point(4, error="timeout", is_foreground=False, sample_latency_ms=400),
                point(12, break_before=True), point(19, splice_before=True), point(20, simulated=True)]
        stats = summarize(rows)
        self.assertEqual((stats["sample_missing"], stats["latency_p95_ms"]), (3, 400))
        self.assertEqual(stats["sample_coverage"], 57.14)
        self.assertIsNone(stats["energy_method"])

    def test_missing_or_discontinuous_frame_pairs_do_not_estimate_efficiency(self):
        cases = [point(1, sf_layer="B"), point(1, foreground="other"),
                 point(1, is_foreground=False), point(1, charging=True),
                 point(1, fps=0), point(1, fps=None), point(10), point(0)]
        for tail in cases:
            with self.subTest(tail=tail):
                r = insights.interval_report([point(), tail], insights.profile())
                self.assertIsNone(r["summary"]["mj_per_frame"])

    def test_empty_invalid_ranges_and_legacy_rows_without_raw_frames(self):
        settings = insights.profile()
        for start, end in ((False, 1), (-1, None), (3, 2), (0, float("inf"))):
            self.assertRaises(ValueError, insights.interval_report, [], settings,
                              start=start, end=end)
        empty = insights.interval_report([point()], settings, start=2)
        self.assertEqual(empty["summary"]["samples"], 0)
        self.assertIsNone(empty["summary"]["fps_coverage"])
        self.assertEqual(empty["events"], [])
        legacy = insights.interval_report([point(frame_p99_ms=18)], settings)["summary"]
        self.assertEqual(legacy["intervals"], 0)
        self.assertIsNone(legacy["p99_ms"])
        self.assertIsNone(legacy["slow_count"])

    def test_event_runs_split_on_clear_samples_time_holes_and_foreground_changes(self):
        rows = [point(0, alerts=["SF"]), point(1, alerts=["SF"]), point(2),
                point(3, alerts=["SF"]), point(15, alerts=["SF"]),
                point(16, alerts=["SF"], foreground="org.other")]
        result = insights.interval_report(rows, insights.profile())
        self.assertEqual([(e["start"], e["end"], e["count"]) for e in result["events"]],
                         [(0, 1, 2), (3, 3, 1), (15, 15, 1), (16, 16, 1)])


class ExtensionsAndBridge(unittest.TestCase):
    def test_processor_failure_isolation_and_metadata(self):
        class Broken:
            def __init__(self):
                raise RuntimeError("broken fixture")

        class Custom:
            metrics = {"my_metric": ("自定义", "ms", 2), "seq": ("保留", "", 0),
                       "bogus": ("无效", "", True)}

            def update(self, p):
                p["cpu_cores_mhz"][1] = -1
                return {"my_metric": 2.5}

        with patch.object(extensions, "PROCESSORS", [Broken, Custom, extensions.FrameEfficiency]):
            processors, errors = extensions.initialize()
            fields = extensions.definitions()
        self.assertEqual(len(errors), 1)
        self.assertEqual(fields["my_metric"], ("自定义", "ms", 2))
        self.assertNotIn("bogus", fields)
        self.assertNotIn("seq", fields)
        raw = point(cpu_cores_mhz=[2200, 3000])
        extensions.extend(processors, raw)
        self.assertEqual(raw["cpu_cores_mhz"], [2200, 3000])
        self.assertEqual(raw["my_metric"], 2.5)
        self.assertEqual(raw["frames_per_j"], 15)
        self.assertAlmostEqual(raw["mj_per_frame"], 66.67, places=2)
        self.assertIsNone(extensions.FrameEfficiency().update(point(fps=0))["mj_per_frame"])

    def test_unsafe_processor_keys_and_values_never_reach_the_store(self):
        for bad in ({("not", "json"): 1}, {"run": 10}, {"cpu_cores_mhz": 1},
                    {"processor_errors": 42}, {"a" * 65: 1}, {"bad_value": float("nan")}):
            with self.subTest(bad=bad):
                p = point(cpu_cores_mhz=[3000])
                faulty = SimpleNamespace(update=lambda sample: {"partial": 1, **bad})
                extensions.extend([faulty, extensions.FrameEfficiency()], p)
                saved = json.loads(encode(p))
                self.assertNotIn("partial", saved)
                self.assertEqual(len(saved["processor_errors"]), 1)
                self.assertEqual(saved["frames_per_j"], 15)

    def test_repeated_snapshot_cannot_manufacture_a_discharge_session(self):
        b = Bridge(None, "NO_PHONE")
        b.usb = 1
        snapshot = dict(elapsed_ms=10, current_ma=-1250, voltage_mv=4000, charging=False)
        b.request = Mock(return_value=snapshot)
        rows = []
        with patch("pulselab.bridge.time.monotonic", side_effect=range(36)):
            for i in range(35):
                p = point(i, current_ma=None, charging=None)
                b.enrich(p)
                rows.append(p)
            self.assertEqual(rows[0]["current_source"], "BatteryManager")
            self.assertEqual(rows[0]["sensor_elapsed_ms"], 10)
            self.assertTrue(rows[-1]["sensor_stale"])
            self.assertIsNone(battery_power(rows[-1]))
            self.assertLess(summarize(rows)["seconds"], 30)
            snapshot["elapsed_ms"] = 35010
            fresh = point(35)
            b.enrich(fresh)
            self.assertFalse(fresh["sensor_stale"])
            self.assertEqual(battery_power(fresh), 5)

    def test_stale_sensor_retains_independent_adb_data_and_external_power_is_excluded(self):
        b = Bridge(None, "NO_PHONE")
        b.usb = 1
        b.request = Mock(return_value=dict(elapsed_ms=222, current_ma=-1250, charging=False))
        first, stale = point(charging=True), point(3)
        with patch("pulselab.bridge.time.monotonic", side_effect=[0, 3]):
            b.enrich(first)
            b.enrich(stale)
        self.assertIsNone(battery_power(first))
        self.assertEqual(stale["current_source"], "sysfs")
        self.assertEqual(battery_power(stale), 4)


class SessionAPITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        with patch.object(Store, "examples"):
            self.lab = Lab(self.home, self.home, discover=False)
        self.addCleanup(self.lab.close)
        self.lab.adb = Mock(path="unused")
        self.lab.devices = [dict(serial="TEST", model="Fixture", state="device")]
        self.lab.units = {"TEST": "one"}
        self.bridge = self.lab.bridges["TEST"] = Bridge(self.lab.adb, "TEST")
        self.store = self.lab.store

    def create(self, **options):
        return self.store.start("合成测试", "Fixture", "one", "org.fixture", 1,
                                profile=insights.profile(options))

    def test_schema_and_invalid_settings_do_not_create_or_start_sessions(self):
        schema = self.lab.handle("schema", {})
        self.assertIn("mj_per_frame", schema["metrics"])
        self.assertEqual(set(schema["rules"]), set(insights.profile()))
        with patch("pulselab.lab.Session") as start:
            self.assertRaises(ValueError, self.lab.handle, "start",
                              dict(serial="TEST", name="bad", profile={"pss_interval": False}))
            start.assert_not_called()
        self.assertEqual(self.store.runs(), [])
        self.assertEqual(self.lab.adb.mock_calls, [])

    def test_profile_hardware_and_marks_survive_recovery_and_delete_together(self):
        rid = self.create(target_fps=120)
        self.assertRaises(ValueError, self.lab.handle, "mark", dict(id=rid, t=0, label="too soon"))
        for i in range(4):
            self.store.append(rid, i, point(i))
        info = {"market_name": "虚拟手机", "api": 34}
        self.store.hardware(rid, info)
        for t, label in ((3, "结束"), (1, " 菜单 "), (1, "选中"), (2, "加载")):
            self.lab.handle("mark", dict(id=rid, t=t, label=label))
        for t, label in ((False, "a"), (-1, "a"), (4, "a"), (float("nan"), "a"),
                         (0, " "), (0, "x" * 81)):
            self.assertRaises(ValueError, self.lab.handle, "mark", dict(id=rid, t=t, label=label))
        # A fresh process would settle pending runs before loading their context.
        self.lab.store = Store(self.home / "pulse.db")
        ctx = self.lab.handle("context", {"id": rid})
        self.assertEqual((ctx["hardware"], ctx["profile"]["target_fps"]), (info, 120))
        self.assertEqual([m["label"] for m in ctx["marks"]], ["菜单", "选中", "加载", "结束"])
        selected = self.lab.handle("report", dict(id=rid, start=1, end=2))
        self.assertEqual(selected["marks"], ctx["marks"][:3])
        self.assertEqual(selected["hardware"], info)
        self.assertEqual(selected["summary"]["meet_pct"], 0)
        self.assertNotIn("unit", selected["run"])
        self.lab.handle("delete", dict(id=rid))
        self.assertRaises(ValueError, self.lab.handle, "context", dict(id=rid))
        self.assertEqual(self.store.context(rid), dict(profile={}, hardware={}, marks=[]))
        self.assertEqual(self.store.points(rid), [])

    def test_legacy_database_without_context_tables_remains_readable(self):
        rid = self.create()
        self.store.append(rid, 0, point(seq=0))
        self.store.finish(rid)
        with self.store.open() as db:
            db.executescript("DROP TABLE config; DROP TABLE marks;")
        self.lab.store = Store(self.home / "pulse.db")
        self.assertEqual(self.lab.handle("context", {"id": rid}),
                         dict(profile=insights.profile(), hardware={}, marks=[]))
        self.lab.handle("mark", dict(id=rid, t=0, label="旧会话"))
        report = self.lab.handle("report", dict(id=rid))
        self.assertEqual(report["marks"][0]["label"], "旧会话")
        self.assertEqual(report["summary"]["fps_count"], 1)

    def test_stop_and_capture_reject_replaced_sessions(self):
        run = SimpleNamespace(rid=82, signal=threading.Event(), thread=Mock(), package="org.fixture")
        self.lab.sessions["TEST"] = run
        self.lab.playing = "TEST"
        stale, active = dict(serial="TEST", id=81), dict(serial="TEST", id=82)
        self.assertRaises(ValueError, self.lab.handle, "stop", stale)
        self.assertFalse(run.signal.is_set())
        self.assertFalse(self.lab.halt.is_set())
        with patch("pulselab.lab.hardware.capture", return_value="mock") as capture:
            self.assertRaises(ValueError, self.lab.handle, "capture", stale)
            self.assertEqual(self.lab.handle("capture", active), "mock")
            self.lab.handle("stop", active)
            self.assertRaises(ValueError, self.lab.handle, "capture", active)
            capture.assert_called_once_with(self.lab.adb, "TEST", "org.fixture")
        self.assertTrue(run.signal.is_set())
        self.assertTrue(self.lab.halt.is_set())

    def test_auto_stop_uses_session_settings_and_records_hardware(self):
        settings = insights.profile(dict(duration=2, consecutive=2, pss_interval=4))
        rid = self.create(**settings)
        run = Session(self.lab, self.bridge, rid, "org.fixture", 1, settings)
        clock = [0.]

        def wait(seconds):
            clock[0] += seconds
            if clock[0] > 3:
                raise AssertionError("timer did not stop")

        with patch("pulselab.lab.time.monotonic", side_effect=lambda: clock[0]), \
                patch("pulselab.lab.hardware.describe", return_value={"model": "fixture"}), \
                patch("pulselab.lab.metrics.Sampler") as sampler, \
                patch.object(run.signal, "wait", side_effect=wait):
            sampler.return_value.sample.side_effect = lambda: point(fps=35, sf_suspect=True)
            run.loop()
        self.assertEqual(run.error, "")
        self.assertEqual(sampler.return_value.pss_interval, 4)
        self.assertEqual(self.store.context(rid)["hardware"], {"model": "fixture"})
        self.assertFalse(self.store.meta(rid)["open"])
        rows = self.store.points(rid)
        self.assertEqual([x["t"] for x in rows], [0, 1])
        self.assertTrue(rows[0]["warnings"])
        self.assertFalse(rows[0]["alerts"])
        self.assertTrue(rows[1]["alerts"])

    def test_playback_status_is_independent_of_display_text(self):
        with patch("pulselab.lab.gestures.play") as play:
            self.lab.playback("TEST", [], 1, "org.fixture")
            self.assertEqual(self.lab.state()["playback_status"], "completed")
            play.side_effect = RuntimeError("simulated failure")
            self.lab.playback("TEST", [], 1, "org.fixture")
            self.assertEqual(self.lab.state()["playback_status"], "failed")
            self.lab.halt.set()
            self.lab.playback("TEST", [], 1, "org.fixture")
            self.assertEqual(self.lab.state()["playback_status"], "stopped")
            self.assertEqual(play.call_count, 2)


if __name__ == "__main__":
    unittest.main()
