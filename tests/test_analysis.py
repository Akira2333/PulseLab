"""Independent numerical and optical fixtures. All signals are synthetic."""

import base64
import unittest
from unittest.mock import patch

from pulselab.analysis import battery_power, CrossCheck, forecast, Optical, summarize
from pulselab.extensions import extend, FrameEfficiency


def point(t, ma=-1000, **overrides):
    data = dict(t=t, current_ma=ma, voltage_mv=4000, charging=False,
                is_foreground=True, foreground="org.example", fps=60)
    return dict(data, **overrides)


def scene(watts, **overrides):
    data = dict(id=1, name="测试", unit="phone-A", demo=False, power_w=watts,
                seconds=30, capacity_mah=5000)
    return dict(data, **overrides)


class PowerTests(unittest.TestCase):
    def test_metric_units_and_exclusions(self):
        self.assertEqual(battery_power(point(0, -1250, voltage_mv=3850)), 4.8125)
        cases = [
            dict(charging=True), dict(charging=None), dict(battery_status=2),
            dict(plugged=True), dict(battery_simulated=True), dict(current_ma=500),
            dict(current_ma=0), dict(current_ma=None), dict(current_ma=float("-inf")),
            dict(voltage_mv=3850000), dict(voltage_mv=float("nan")),
        ]
        for invalid in cases:
            with self.subTest(invalid=invalid):
                self.assertIsNone(battery_power(point(0, **invalid)))

    def test_irregular_intervals_use_trapezoids_and_exclude_invalid_edges(self):
        points = [
            point(0), point(1, -1500), point(3, -1500),
            point(4, charging=True), point(5), point(6, is_foreground=False, fps=500),
            point(7), point(18), point(19, battery_simulated=True),
            point(20), point(21, foreground="org.other"),
        ]
        stats = summarize(points)
        # 4 W to 6 W over 1 second, then a further 2 seconds at 6 W.
        self.assertEqual(stats["seconds"], 3)
        self.assertEqual(stats["foreground_s"], 5)
        self.assertAlmostEqual(stats["wh"], 17 / 3600, places=6)
        self.assertAlmostEqual(stats["power_w"], 17 / 3, places=4)
        self.assertEqual(stats["fps"], 60)

    def test_no_valid_discharging_interval_has_no_average(self):
        for samples in ([], [point(0)], [point(0), point(1, charging=True)],
                        [point(0), point(30)], [point(0), point(0)]):
            with self.subTest(samples=samples):
                result = summarize(samples)
                self.assertEqual(result["seconds"], 0)
                self.assertIsNone(result["power_w"])

    def test_normalized_forecast_and_manual_capacity(self):
        mix = [(scene(2), 3), (scene(6, id=2), 1)]
        result = forecast(mix, None, 3.85, 90)
        self.assertEqual(result["watts"], 3)
        self.assertEqual(result["wh"], 17.325)
        self.assertEqual(result["hours"], 5.775)
        self.assertEqual([s["percent"] for s in result["scenes"]], [75, 25])
        manual = forecast(mix, 4000, 3.85, 90)
        self.assertEqual(manual["hours"], 4.62)
        self.assertNotEqual(manual["source"], result["source"])

    def test_reject_mixed_sources_short_foreground_or_invalid_weights(self):
        for mix in ([], [(scene(2), 1), (scene(1, unit="phone-B"), 1)],
                    [(scene(2), 1), (scene(1, demo=True), 1)],
                    [(scene(2, seconds=29.99), 1)], [(scene(None), 1)],
                    [(scene(1, capacity_mah=None, charge_mah=3000, design_mah=5000), 1)],
                    [(scene(2), 0)], [(scene(2), True)], [(scene(2), float("nan"))]):
            with self.subTest(mix=mix):
                self.assertRaises(ValueError, forecast, mix, None, 3.85, 95)

    def test_extension_failures_do_not_clobber_samples(self):
        class Conflicting:
            def update(self, sample):
                return {"fps": 12345, "extra": 7}

        data = point(0, power_w=4)
        extend([Conflicting(), FrameEfficiency()], data)
        self.assertEqual(data["fps"], 60)
        self.assertNotIn("extra", data)
        self.assertEqual(data["frames_per_j"], 15)
        self.assertEqual(len(data["processor_errors"]), 1)


def batch(patterns, count=111, start=0, dropped=0):
    tiles = [base64.b64encode(tile).decode("ascii") for tile in patterns]
    return dict(width=64, height=36, dropped=dropped, frames=[
        dict(t=start + i * 10, y=tiles[i % len(tiles)]) for i in range(count)
    ])


class OpticalTests(unittest.TestCase):
    def test_alternating_one_pixel_stripes_and_loss_recovery(self):
        # Sampling only even columns would misclassify this as a global exposure shift.
        camera = Optical()
        stripes = (bytes([0, 255]) * 1152, bytes([255, 0]) * 1152)
        camera.feed(batch(stripes))
        result = camera.read()
        self.assertEqual(result["camera_fps"], 100)
        self.assertEqual(result["optical_fps"], 100)
        self.assertTrue(result["camera_stable"])
        camera.feed(batch(stripes, count=3, start=1110, dropped=2))
        self.assertEqual(camera.read(), {})
        camera.feed(batch(stripes, start=1140))
        self.assertTrue(camera.read()["camera_stable"])

    def test_brightness_offset_duplicate_stamps_and_stale_images(self):
        camera = Optical()
        source = batch((bytes(2304), bytes([120]) * 2304))
        camera.feed(source)
        camera.feed(source)
        self.assertEqual(camera.read()["optical_fps"], 0)
        with patch("pulselab.analysis.time.monotonic", return_value=camera.updated + 3):
            self.assertEqual(camera.read(), {})

    def test_bad_frame_geometry_or_timestamp(self):
        for data in (dict(batch([bytes(2304)]), width=12), batch([bytes(64)]),
                     batch([bytes(2304)], start=float("nan"))):
            self.assertRaises(ValueError, Optical().feed, data)

    def test_camera_differences_require_repeated_stable_evidence(self):
        for fps, optical in ((30, 60), (60, 30)):
            with self.subTest(fps=fps, optical=optical):
                check = CrossCheck()
                data = point(0, fps=fps, optical_fps=optical, camera_fps=120,
                             camera_stable=True)
                self.assertEqual(check.calculate(data)["alerts"], [])
                self.assertEqual(check.calculate(data)["alerts"], [])
                self.assertTrue(check.calculate(data)["alerts"])
                for override in (dict(camera_fps=30), dict(camera_stable=False),
                                 dict(optical_fps=0), dict(is_foreground=False)):
                    for _ in range(4):
                        self.assertEqual(check.calculate(dict(data, **override))["alerts"], [])
                self.assertEqual(check.calculate(data)["alerts"], [])

    def test_surfaceflinger_evidence_survives_without_camera(self):
        check = CrossCheck()
        data = point(0, fps=120, refresh_hz=60, gfx_fps=60, sf_suspect=True)
        for _ in range(2):
            self.assertEqual(check.calculate(data)["alerts"], [])
        self.assertEqual(len(check.calculate(data)["alerts"]), 3)
        self.assertEqual(check.calculate(point(1, fps=None))["alerts"], [])
        self.assertEqual(check.calculate(data)["alerts"], [])


if __name__ == "__main__":
    unittest.main()
