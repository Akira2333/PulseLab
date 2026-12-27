"""End-to-end acceptance checks for edited timelines, independent of replay helpers."""
import json
import statistics
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pulselab.lab import Lab
from pulselab.store import Store
from tools.session_report import read_session


class TimelineReview(unittest.TestCase):
    def open_library(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        with patch.object(Store, "examples"):
            lab = Lab(path, path, discover=False)
        self.addCleanup(lab.close)
        return lab

    def record(self, times=range(13), interval=1, anomalous=()):
        store = self.lab.store
        rid = store.start("离线复核", "测试机", "review-unit", "org.offline", interval)
        for seq, t in enumerate(times):
            fps = 58+seq % 5
            watts = 3+seq % 3
            point = dict(seq=seq, t=t, is_foreground=True,
                         foreground="org.offline", sf_layer="Surface", fps=fps,
                         frame_ms=round(1000/fps, 3), cpu_pct=20+seq % 6,
                         gpu_pct=40+seq % 4, battery_c=30+seq/10,
                         charging=False, battery_status=3, voltage_mv=4000,
                         current_ma=-250*watts, power_w=watts, capacity_mah=5000,
                         frame_intervals_ms=[1000/fps]*20, alerts=[])
            if seq in anomalous:
                point.update(fps=2, cpu_pct=95, frame_ms=500, jank=4,
                             optical_fps=144, camera_stable=True,
                             current_ma=-3000, power_w=12, frame_intervals_ms=[500, 500])
            store.append(rid, seq, point)
        store.finish(rid)
        return rid

    def setUp(self):
        self.lab = self.open_library()
        self.rid = self.record()

    def api(self, op, **fields):
        return self.lab.handle(op, dict(id=self.rid, **fields))

    def edit(self, action, **fields):
        fields.setdefault("revision", self.api("project")["revision"])
        return self.api("edit", action=action, **fields)

    def cut(self, mode, start, end):
        return self.edit("exclude", mode=mode, start=start, end=end)

    def check_view(self):
        """Compare independent public read paths, including the read-only HTML command."""
        project, report = self.api("project"), self.api("report")
        run = next(r for r in self.api("state")["runs"] if r["id"] == self.rid)
        points = self.api("points")
        self.assertTrue(points)
        self.assertEqual(report["summary"]["samples"], len(points))
        self.assertEqual(run["samples"], len(points))
        for entry in (project, report, run):
            self.assertEqual(entry["display_end"], points[-1]["t"])
            self.assertEqual(entry["simulated_samples"], sum(bool(p.get("simulated")) for p in points))
        local = read_session(self.lab.store.db, self.rid)
        self.assertEqual(local["summary"], report["summary"])
        self.assertEqual([p["t"] for p in local["points"]], [p["t"] for p in points])
        html = self.api("html")
        self.assertIn("<svg", html)
        return html

    def test_middle_splice_maps_marks_both_ways_and_supports_exporting_same_range(self):
        self.api("mark", t=4, label="原区间标记")
        self.api("mark", t=8.5, label="后段标记")
        before = self.api("points")
        result = self.cut("splice", 3, 5)
        self.assertEqual((result["raw_samples"], result["raw_end"]), (13, 12))
        pts = self.api("points")
        self.assertEqual([p["seq"] for p in pts], [0, 1, 2, *range(6, 13)])
        self.assertEqual([p["t"] for p in pts], list(range(10)))
        self.assertTrue(pts[3]["splice_before"])
        self.assertFalse(pts[3].get("break_before"))
        self.assertEqual([m["t"] for m in self.api("context")["marks"]], [5.5])
        self.assertEqual(self.api("report", start=3, end=5)["summary"]["samples"], 3)
        self.assertIn("<svg", self.api("html", start=3, end=5))
        self.api("mark", t=6.25, label="拼接后添加")
        html = self.check_view()
        self.assertNotIn("原区间标记", html)
        self.assertIn("拼接后添加", html)
        self.edit("undo")
        self.assertEqual(self.api("points"), before)
        self.assertEqual([m["t"] for m in self.api("context")["marks"]], [4, 8.5, 9.25])
        self.edit("redo")
        self.assertEqual(self.api("points"), pts)
        self.assertEqual([m["t"] for m in self.api("context")["marks"]], [5.5, 6.25])

    def test_nested_edits_use_displayed_time_and_incremental_reads_keep_original_sequences(self):
        self.cut("splice", 2, 3)
        self.cut("splice", 4, 5)
        points = self.api("points")
        self.assertEqual([p["t"] for p in points], list(range(9)))
        self.assertEqual([p["seq"] for p in points], [0, 1, 4, 5, 8, 9, 10, 11, 12])
        for after in (0, 1, 3, 5, 6, 8, 12):
            self.assertEqual(self.api("points", after=after), [p for p in points if p["seq"] > after])
        self.check_view()

    def test_uneven_two_second_sampling_joins_at_nominal_period(self):
        self.rid = self.record([.75, 2.9, 5.05, 6.9, 9.8, 11.9], interval=2)
        self.cut("splice", 4.8, 7)
        points = self.api("points")
        self.assertEqual(len(points), 4)
        for p, t in zip(points, (.75, 2.9, 4.9, 7.0)):
            self.assertAlmostEqual(p["t"], t)
        self.assertEqual(self.api("project")["raw_end"], 11.9)
        self.check_view()

    def test_prefix_suffix_then_singleton_and_restore(self):
        self.rid = self.record([.8, 2.8, 4.8, 6.8, 8.8], interval=2)
        original = self.api("points")
        self.cut("splice", 0, 3)
        self.assertEqual([p["t"] for p in self.api("points")], [.8, 2.8, 4.8])
        self.cut("splice", 2, 4.8)
        self.assertEqual([(p["seq"], p["t"]) for p in self.api("points")], [(2, .8)])
        self.check_view()
        self.edit("restore")
        self.assertEqual(self.api("points"), original)
        self.edit("undo")
        self.assertEqual(len(self.api("points")), 1)

    def test_final_sample_can_be_marked_without_inverse_roundoff_past_raw_end(self):
        self.rid = self.record([.1, .2, 1.2, 3.4])
        edited = self.cut("splice", .2, .2)
        self.api("mark", t=edited["display_end"], revision=edited["revision"], label="终点")
        displayed = self.api("context")["marks"][0]
        self.assertAlmostEqual(displayed["t"], 3.3)
        self.edit("undo")
        self.assertAlmostEqual(self.api("context")["marks"][0]["t"], 3.4)

    def test_simulation_keeps_marks_and_times_and_cannot_be_used_as_measured_battery_life(self):
        self.rid = self.record(range(45))
        self.api("mark", t=8.25, label="补点段标记")
        params = dict(scenes=[dict(id=self.rid, weight=1)], voltage=3.85, usable=90)
        first = self.api("forecast", **params)
        original = self.api("points")
        self.cut("simulate", 7, 12)
        filled = self.api("points")
        self.assertEqual([p["t"] for p in filled], [p["t"] for p in original])
        self.assertEqual([p["seq"] for p in filled if p.get("simulated")], list(range(7, 13)))
        self.assertEqual([m["t"] for m in self.api("report")["marks"]], [8.25])
        self.assertIn("模拟", self.check_view())
        with self.assertRaises(ValueError):
            self.api("forecast", **params)
        self.edit("undo")
        self.assertEqual(self.api("forecast", **params), first)
        self.edit("redo")
        self.assertEqual(self.api("points"), filled)

    def test_combined_edits_round_trip_raw_data_and_redo_seed_in_new_library(self):
        original = json.loads(self.api("project-export"))
        self.cut("splice", 1, 2)
        self.cut("simulate", 4, 6)
        filled = self.api("points")
        self.assertEqual([p["seq"] for p in filled if p.get("simulated")], [6, 7, 8])
        self.check_view()
        self.edit("undo")
        blob = self.api("project-export")
        self.assertEqual(json.loads(blob)["samples"], original["samples"])
        other = self.open_library()
        rid = other.handle("project-import", blob)
        self.assertTrue(other.handle("project", {"id": rid})["can_redo"])
        other.handle("edit", {"id": rid, "action": "redo"})
        self.assertEqual(other.handle("points", {"id": rid}), filled)
        self.assertEqual(len(self.api("points")), 11)
        self.assertFalse(self.api("project")["has_simulated"])

    def test_fill_matches_remaining_distribution_without_copying_deleted_evidence(self):
        excluded = range(50, 150)
        self.rid = self.record(range(201), anomalous=excluded)
        original = self.api("points")
        donors = [p for p in original if p["seq"] not in excluded]
        self.cut("simulate", 50, 149)
        pts = self.api("points")
        self.assertEqual([p["t"] for p in pts], list(range(201)))
        simulated = [p for p in pts if p.get("simulated")]
        self.assertEqual(len(simulated), 100)
        for key in ("fps", "cpu_pct", "power_w"):
            with self.subTest(key=key):
                ref = [p[key] for p in donors]
                generated = [p[key] for p in simulated]
                self.assertGreaterEqual(min(generated), min(ref)-1e-5)
                self.assertLessEqual(max(generated), max(ref)+1e-5)
                self.assertAlmostEqual(statistics.mean(generated), statistics.mean(ref), delta=.001)
                self.assertAlmostEqual(statistics.pvariance(generated), statistics.pvariance(ref), delta=.005)
        for point in simulated:
            self.assertFalse(point.get("frame_intervals_ms"))
            self.assertIsNone(point.get("optical_fps"))
            self.assertIsNone(point.get("jank"))
        self.assertEqual(self.api("report")["summary"]["intervals"], 20*len(donors))
        self.check_view()
        self.edit("restore")
        self.assertEqual(self.api("points"), original)

    def test_invalid_and_stale_actions_preserve_redo_and_original_blob(self):
        self.cut("splice", 3, 5)
        stale = self.api("project")["revision"]
        self.edit("undo")
        before = self.api("project-export")
        for bad in (dict(mode="none", start=2, end=3), dict(mode="splice", start=0, end=12),
                    dict(mode="simulate", start=0, end=12), dict(mode="simulate", start=4, end=2),
                    dict(mode="splice", start=1, end=2, revision=stale)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.edit("exclude", **bad)
                self.assertEqual(self.api("project-export"), before)
        self.assertTrue(self.api("project")["can_redo"])

    def test_legacy_gap_survives_upgrade_with_new_commands_and_can_be_restored(self):
        original = self.api("points")
        self.edit("exclude", start=3, end=4)
        legacy = self.api("project-export")
        self.assertEqual(json.loads(legacy)["version"], 1)
        self.rid = self.lab.handle("project-import", legacy)
        self.assertEqual(self.api("project-export"), legacy)
        previous = self.api("points")
        self.assertTrue(next(p for p in previous if p["seq"] == 5)["break_before"])
        self.cut("splice", 7, 8)
        self.assertEqual(json.loads(self.api("project-export"))["version"], 2)
        self.check_view()
        self.edit("undo")
        self.assertEqual(self.api("points"), previous)
        self.edit("restore")
        self.assertEqual(self.api("points"), original)


if __name__ == "__main__":
    unittest.main()
