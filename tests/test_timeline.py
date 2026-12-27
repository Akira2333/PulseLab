"""Offline replay fixtures. No device, database, clock or external RNG needed."""
import copy
import json
import math
import statistics
import unittest

from pulselab.analysis import battery_power, summarize
from pulselab.timeline import raw_time, replay


def splice(a, b):
    return dict(action="exclude", mode="splice", start=a, end=b)


def simulate(a, b, seed=41):
    return dict(action="exclude", mode="simulate", start=a, end=b, seed=seed)


def samples(stamps):
    result = []
    for i, t in enumerate(stamps):
        p = dict(t=t, seq=i, fps=50 + i % 11, cpu_pct=33 + i % 17, gpu_pct=50,
                 app_cpu_pct=5 + i % 7, battery_c=31 + (i % 10) / 10,
                 voltage_mv=3800 + i % 53, current_ma=-825 - i % 120,
                 charging=False, battery_status=3, foreground="org.fixture", is_foreground=True,
                 cpu_cores_pct=[15 + i % 7, None, 25], cpu_cores_mhz=[1200, 1800],
                 custom_metric=(i % 5) - 2, missing=None, frame_intervals_ms=[16, 33, 100],
                 low_1_fps=12, camera_fps=30, jank=1, optical_fps=24, alerts=["原始告警"])
        p["power_w"] = battery_power(p)
        result.append(p)
    return result


class SpliceTests(unittest.TestCase):
    def test_internal_closed_cut_preserves_identity_and_real_offsets(self):
        points = samples([.2, .22, 2, 3.1, 4, 8, 11.75])
        marks = [dict(t=t, label=str(t)) for t in (.2, 2, 3.1, 4, 8, 11.75)]
        history = [splice(3.1, 4)]
        before = copy.deepcopy((points, marks, history))
        view = replay(points, marks, history, 1, interval=2)
        self.assertEqual([p["t"] for p in view["points"]], [.2, .22, 2, 4, 7.75])
        self.assertEqual([p["seq"] for p in view["points"]], [0, 1, 2, 5, 6])
        self.assertTrue(view["points"][3]["splice_before"])
        self.assertFalse(any(p.get("break_before") for p in view["points"]))
        self.assertEqual(view["display_end"], 7.75)
        self.assertEqual([m["t"] for m in view["marks"]], [.2, 2, 4, 7.75])
        self.assertEqual((points, marks, history), before)

    def test_fine_timestamps_stay_strictly_monotonic(self):
        raw = samples([0, 1, 2, 2 + 1e-10, 2 + 2e-10])
        view = replay(raw, [], [splice(1, 1)], 1)
        times = [p["t"] for p in view["points"]]
        self.assertTrue(all(x < y for x, y in zip(times, times[1:])))
        self.assertEqual(raw_time(times[-1], [splice(1, 1)], 1, raw), raw[-1]["t"])

    def test_short_burst_still_shortens(self):
        view = replay(samples([0, .25, .5, 4]), [], [splice(.25, .25)], 1)
        self.assertEqual([p["t"] for p in view["points"]], [0, .25, 3.75])

    def test_start_end_repeated_and_restore(self):
        points = samples([.5, 1.5, 2.5, 3.5, 4.5])
        history = [splice(0, 1.5), splice(2, 2.5), splice(.5, .5), {"action":"restore"}]
        first = replay(points, [], history, 1)
        self.assertEqual([p["t"] for p in first["points"]], [.5, 1.5, 2.5])
        final = replay(points, [], history, 3)
        self.assertEqual([p["seq"] for p in final["points"]], [3])
        self.assertEqual(final["display_end"], .5)
        self.assertEqual(final["splice_count"], 3)
        restored = replay(points, [], history, 4)
        self.assertEqual(restored["points"], points)
        self.assertEqual(restored["splice_count"], 0)
        self.assertEqual(restored["display_end"], 4.5)

    def test_repeated_mark_inverse_and_head_zero(self):
        points = samples(range(16))
        history = [splice(0, 1), splice(2, 4), simulate(1, 3), splice(6, 7)]
        for t in [0, .5, 1, 1.25, 1.5, 1.7, 2, 4, 5.5, 6, 7.25, 8]:
            with self.subTest(display=t):
                raw = raw_time(t, history, len(history), points)
                view = replay(points, [dict(t=raw, label="新增")], history, len(history))
                self.assertAlmostEqual(view["marks"][0]["t"], t)
        self.assertRaises(ValueError, raw_time, 9, history, len(history), points)

    def test_legacy_gap_blocks_integration_but_splice_connects(self):
        points = samples(range(8))
        history = [dict(action="exclude", start=1.3, end=1.7), splice(3, 5)]
        view = replay(points, [dict(t=1.5, label="旧剪辑")], history, 2)
        self.assertEqual(view["marks"], [])
        self.assertEqual(view["exclusions"], [dict(start=1.3, end=1.7)])
        self.assertTrue(view["points"][2]["break_before"])
        self.assertTrue(view["points"][3]["splice_before"])
        self.assertEqual(summarize(view["points"])["seconds"], 3)

    def test_interleaved_splice_and_legacy_cuts_shift_gaps(self):
        points = samples(range(12))
        history = [dict(action="exclude", start=8, end=9), splice(2, 4),
                   dict(action="exclude", start=4, end=5)]
        view = replay(points, [], history, 3)
        self.assertEqual(view["exclusions"], [dict(start=4, end=6)])
        self.assertEqual([p["t"] for p in view["points"] if p.get("break_before")], [7])


class SimulationTests(unittest.TestCase):
    def test_primary_moments_and_physical_consistency(self):
        points = samples(range(201))
        history = [simulate(50, 149)]
        view = replay(points, [dict(t=100, label="原时间")], history, 1)
        self.assertEqual(view["marks"], [dict(t=100, label="原时间")])
        self.assertEqual([p["t"] for p in view["points"]], list(range(201)))
        self.assertEqual([p["seq"] for p in view["points"]], list(range(201)))
        self.assertEqual((view["display_end"], view["simulated_samples"]), (200, 100))
        self.assertTrue(view["has_simulated"])
        kept = points[:50] + points[150:]
        synthetic = view["points"][50:150]
        for field in ("fps", "cpu_pct", "battery_c", "power_w", "voltage_mv", "custom_metric"):
            ref, generated = [p[field] for p in kept], [p[field] for p in synthetic]
            with self.subTest(field=field):
                self.assertAlmostEqual(statistics.mean(ref), statistics.mean(generated), places=5)
                self.assertAlmostEqual(statistics.pvariance(ref), statistics.pvariance(generated), places=5)
                self.assertGreaterEqual(min(generated), min(ref))
                self.assertLessEqual(max(generated), max(ref))
        for p in synthetic:
            self.assertTrue(p["simulated"])
            self.assertEqual(p["power_w"], battery_power(p))
            self.assertAlmostEqual(p["frame_ms"], 1000 / p["fps"], places=3)
            self.assertAlmostEqual(p["frames_per_j"], p["fps"] / p["power_w"], places=3)
            self.assertAlmostEqual(p["mj_per_frame"], 1000 * p["power_w"] / p["fps"], places=3)
            self.assertEqual(p["cpu_cores_pct"][1:], [None, 25])
            self.assertEqual(p["cpu_cores_mhz"], [1200, 1800])
            for field in ("frame_intervals_ms", "camera_fps", "optical_fps", "low_1_fps", "jank"):
                self.assertIsNone(p.get(field))
            self.assertIsNone(p["missing"])
            self.assertEqual(p["alerts"], [])

    def test_selected_measurements_are_never_donors_or_templates(self):
        points = samples(range(18))
        other = copy.deepcopy(points)
        for p in other[3:15]:
            p.clear()
        other[3:15] = [dict(t=i, seq=i, private_label="secret", cpu_pct=1e9,
                            cpu_cores_pct=[99]*100, fps=0, alerts=["不得复用"]) for i in range(3,15)]
        history = [simulate(3, 14)]
        view = replay(points, [], history, 1)
        self.assertEqual(view, replay(other, [], history, 1))
        self.assertEqual(view, replay(json.loads(json.dumps(points)), [], history, 1))
        self.assertNotEqual(view, replay(points, [], [simulate(3, 14, seed=21)], 1))

    def test_one_replacement_constants_missing_and_no_phantom_power(self):
        points = samples(range(3))
        for p in points:
            p.update(charging=True, power_w=None, voltage_mv=None, fps=0, gpu_pct=None)
        points[1]["gpu_pct"] = 99
        p = replay(points, [], [simulate(1, 1)], 1)["points"][1]
        self.assertEqual(p["cpu_pct"], 34)
        self.assertIsNone(p["gpu_pct"])
        self.assertIsNone(p["frame_ms"])
        self.assertIsNone(p["power_w"])
        self.assertIsNone(p["mj_per_frame"])

    def test_repeated_simulations_do_not_bootstrap_from_previous_fills(self):
        points = samples(range(8))
        history = [simulate(1, 5), simulate(0, 6)]
        view = replay(points, [], history, 2)
        self.assertEqual(view["simulate_count"], 2)
        self.assertEqual(view["simulated_samples"], 7)
        for point in view["points"][:-1]:
            self.assertEqual(point["fps"], points[-1]["fps"])
        self.assertRaises(ValueError, replay, points, [], history+[simulate(7, 7)], 3)

    def test_bounds_and_sensor_timestamps(self):
        points = samples(range(50))
        for i,p in enumerate(points):
            p.update(cpu_pct=i, app_cpu_pct=i, mem_mb=i+1, mem_total_mb=i+1,
                     sensor_elapsed_ms=i*1000, sensor_age_s=0.5, thermal_status=1,
                     cpu_limits_mhz=[900+i, 1800], cpu_cores_mhz=[900+i, 1800])
            if i % 2:
                p.update(voltage_mv=2000, current_ma=-.01)
            else:
                p.update(voltage_mv=10000, current_ma=-30000)
            p["power_w"] = battery_power(p)
        for row in replay(points, [], [simulate(10, 39)], 1)["points"][10:40]:
            self.assertLessEqual(row["app_cpu_pct"], row["cpu_pct"])
            self.assertLessEqual(row["mem_mb"], row["mem_total_mb"])
            self.assertLessEqual(row["cpu_cores_mhz"][0], row["cpu_limits_mhz"][0])
            self.assertIsNotNone(row["power_w"])
            self.assertEqual(row["power_w"], battery_power(row))
            for key in ("sensor_elapsed_ms", "sensor_age_s", "thermal_status"):
                self.assertNotIn(key, row)

    def test_infeasible_variance_uses_maximum_within_donor_range(self):
        points = samples(range(5))
        points[0]["cpu_pct"] = 0
        points[4]["cpu_pct"] = 100
        rows = replay(points, [], [simulate(1, 3)], 1)["points"][1:4]
        for a, b in zip(sorted(p["cpu_pct"] for p in rows), (0, 50, 100)):
            self.assertAlmostEqual(a, b)

    def test_nested_arrays_are_drawn_per_core_without_filling_missing_columns(self):
        points = samples(range(5))
        points[0]["cpu_cores_pct"] = [10, None, 20]
        points[-1]["cpu_cores_pct"] = [40, None]
        rows = replay(points, [], [simulate(1, 3)], 1)["points"][1:4]
        self.assertAlmostEqual(statistics.mean(p["cpu_cores_pct"][0] for p in rows), 25)
        self.assertTrue(all(p["cpu_cores_pct"][1:] == [None, 20] for p in rows))

    def test_simulation_splice_undo_and_source_integrity(self):
        points = samples(range(9))
        snapshot = copy.deepcopy(points)
        history = [splice(1, 2), simulate(1, 4), splice(1, 4), {"action":"restore"}]
        second = replay(points, [], history, 2)
        self.assertTrue(second["points"][1]["splice_before"])
        self.assertEqual(second["simulated_samples"], 4)
        self.assertFalse(replay(points, [], history, 3)["has_simulated"])
        self.assertEqual(replay(points, [], history, 4)["points"], points)
        self.assertEqual(points, snapshot)


class InvalidEdits(unittest.TestCase):
    def test_cursor_replays_prefix_and_full_validation_detects_bad_redo(self):
        points = samples(range(3))
        for action in (splice(0, 2), simulate(0, 2), splice(.2, .8), simulate(.2, .8),
                       splice(-1, 1), splice(1, 3), splice(True, 1), splice(1, math.inf),
                       simulate(1, 1, True), simulate(1, 1, -1), {"action": "restore"},
                       dict(splice(1, 1), mode="unknown"), dict(splice(1, 1), extra=True)):
            self.assertEqual(replay(points, [], [action], 0)["points"], points)
            self.assertRaises(ValueError, replay, points, [], [action], 1)
        self.assertRaises(ValueError, replay, [], [], [splice(0, 0)], 1)
        self.assertRaises(ValueError, replay, points, [], [], True)
        self.assertRaises(ValueError, replay, points, [], [], 1)
