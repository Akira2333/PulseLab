"""Exact affine, discontinuous, sparse and high-rate meter fixtures."""
import json
from pathlib import Path
import tempfile
import unittest

from pulselab.calibration import calibrate
from pulselab.lab import Lab


def phone(t, watts=2):
    return dict(t=t, is_foreground=True, foreground="org.lab", charging=False,
                voltage_mv=4000, current_ma=-250 * watts)


def trace(samples):
    return "\ufefft,power_w\n" + "".join(f"{t},{v}\n" for t, v in samples)


class CalibrationTests(unittest.TestCase):
    def test_api_checks_run_state_and_keeps_measurements(self):
        with tempfile.TemporaryDirectory() as folder:
            lab = Lab(Path(folder), Path(folder), discover=False)
            try:
                for demo in (False, True):
                    rid = lab.store.start("calibration", "test", "unit", "org.lab", 1, demo=demo)
                    for seq in range(12):
                        lab.store.append(rid, seq, dict(phone(seq), seq=seq))
                    args = dict(id=rid, text=trace((t, 2) for t in range(12)))
                    with self.assertRaises(ValueError):
                        lab.handle("calibrate", args)
                    lab.store.finish(rid)
                    if demo:
                        with self.assertRaises(ValueError):
                            lab.handle("calibrate", args)
                        continue
                    original = lab.store.points(rid)
                    result = lab.handle("calibrate", args)
                    self.assertEqual((result["id"], result["revision"], result["bias_w"]), (rid, 0, 0))
                    self.assertEqual(original, lab.store.points(rid))
                    lab.handle("edit", dict(id=rid, revision=0, action="exclude", start=2, end=3, mode="splice"))
                    with self.assertRaises(ValueError):
                        lab.handle("calibrate", args)
            finally:
                lab.close()

    def test_affine_fit_offset_and_input_immutability(self):
        points = [phone(t + 2, t + 1) for t in range(12)]
        original = json.dumps(points)
        data = trace((t, (t + 1) * 1.1 + .2) for t in range(12))
        result = calibrate(iter(points), data, offset=2)
        json.dumps(result, allow_nan=False)
        self.assertEqual(json.dumps(points), original)
        self.assertEqual(result["fit"], dict(slope=1.1, intercept_w=.2, r2=1., range_w=[1.5, 11.5]))
        self.assertEqual((result["matched_intervals"], result["duration_s"]), (11, 11))
        self.assertEqual((result["device_mean_w"], result["meter_mean_w"]), (6.5, 7.35))
        self.assertEqual((result["bias_w"], result["mae_w"]), (-.85, .85))
        self.assertIn("独立复测", result["recommendation"])
        partial = calibrate(points, data)
        self.assertEqual((partial["matched_intervals"], partial["rejected_intervals"]), (9, 2))

    def test_integrates_subsecond_knots_instead_of_sampling_only_endpoints(self):
        points = [phone(t) for t in range(5)]
        data = trace((t/2, 1 if t % 2 == 0 else 3) for t in range(9))
        result = calibrate(points, data)
        self.assertEqual((result["bias_w"], result["mae_w"], result["rmse_w"]), (0, 0, 0))
        self.assertIsNone(result["fit"])
        shifted = calibrate(points, data, offset=-.25)
        self.assertEqual((shifted["duration_s"], shifted["meter_mean_w"]), (3, 2))

    def test_excludes_invalid_supply_foreground_and_missing_meter_windows(self):
        points = [phone(t) for t in range(14)]
        points[2]["plugged"] = True
        points[5]["is_foreground"] = False
        data = trace((t, 2) for t in range(14) if t not in (9, 10))
        result = calibrate(points, data)
        self.assertEqual((result["duration_s"], result["rejected_intervals"]), (6, 7))
        self.assertEqual(result["time_coverage_pct"], 46.15)
        sparse = [phone(t) for t in (0, 1, 2, 3, 8, 9, 10)]
        self.assertEqual(calibrate(sparse, trace((t, 2) for t in range(11)))["duration_s"], 5)

    def test_input_failures(self):
        points = [phone(t) for t in range(6)]
        data = trace((t, 2) for t in range(6))
        for bad in (data.replace("power_w", "mW"), data + "7,2000\n", data + "7,nan\n",
                    data + "7,-4\n", data + "4,2\n", data + "a,b\n", data + "6,2,7\n",
                    trace((t, .002) for t in range(6)), data[:12]):
            with self.subTest(data=bad), self.assertRaises(ValueError):
                calibrate(points, bad)
        for offset in (float("nan"), True, 2000):
            with self.assertRaises(ValueError):
                calibrate(points, data, offset)
        for key in ("simulated", "splice_before", "break_before", "ios_sample"):
            bad = [dict(row) for row in points]
            bad[1][key] = True
            with self.subTest(key=key), self.assertRaises(ValueError):
                calibrate(bad, data)
        with self.assertRaises(ValueError):
            calibrate(points[:3], data)
        with self.assertRaises(ValueError):
            calibrate(points[::-1], data)

    def test_weights_error_by_elapsed_time(self):
        points = [phone(t) for t in (0, 1, 2, 4)]
        data = trace(((0, 1), (1, 1), (2, 1), (4, 3)))
        result = calibrate(points, data)
        self.assertEqual(result["meter_mean_w"], 1.5)
        self.assertEqual((result["bias_w"], result["mae_w"], result["rmse_w"]), (.5, .5, .707107))
