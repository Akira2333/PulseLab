"""Synthetic gauge polarity, source conflict and discharge integration regressions."""
import unittest
from unittest.mock import Mock, patch

from pulselab.analysis import battery_power, forecast, summarize
from pulselab.bridge import Bridge
from pulselab.metrics import parse_battery


def gauge(**values):
    snapshot = dict(elapsed_ms=100, current_ma=1250, voltage_mv=4000,
                    charging=False, battery_status=3)
    snapshot.update(values)
    return snapshot


def merge(snapshot, **device):
    bridge = Bridge(None, "SIMULATED")
    bridge.usb = 1
    bridge.request = Mock(return_value=snapshot)
    bridge.enrich(device)
    return device


class DischargePolarityTests(unittest.TestCase):
    def test_explicit_discharge_preserves_the_positive_raw_gauge_value(self):
        # Old phone agent: only current_ma is present, with OEM-specific polarity.
        p = merge(gauge(), current_ma=-400, current_raw_ma=400, charging=False,
                  battery_status=3)
        self.assertEqual(p["current_source"], "BatteryManager")
        self.assertEqual((p["current_raw_ma"], p["current_ma"]), (1250, -1250))
        self.assertIs(p["current_inverted"], True)
        self.assertEqual(battery_power(p), 5)

    def test_new_agent_preserves_raw_and_does_not_invert_twice(self):
        p = merge(gauge(current_ma=-1250, current_raw_ma=1250, current_inverted=True))
        self.assertEqual((p["current_raw_ma"], p["current_ma"]), (1250, -1250))
        self.assertIs(p["current_inverted"], True)
        self.assertEqual(battery_power(p), 5)

    def test_conventional_negative_discharge_is_unchanged(self):
        for snapshot in (gauge(current_ma=-1250),
                         gauge(current_ma=-1250, current_raw_ma=-1250, current_inverted=False)):
            with self.subTest(snapshot=snapshot):
                p = merge(snapshot)
                self.assertEqual((p["current_raw_ma"], p["current_ma"]), (-1250, -1250))
                self.assertIs(p["current_inverted"], False)
                self.assertEqual(battery_power(p), 5)

    def test_remote_positive_current_requires_both_explicit_fields(self):
        # Do not let a local status supply the missing half of a remote measurement.
        for key, values in (("battery_status", (None, 1, 2, 4, 5, "3")),
                            ("charging", (None, True, 0, "false"))):
            for v in values:
                with self.subTest(key=key, value=v):
                    snapshot = gauge(**{key: v})
                    if v is None:
                        del snapshot[key]
                    p = merge(snapshot, battery_status=3, charging=False)
                    self.assertFalse(p.get("current_inverted"))
                    self.assertIsNone(battery_power(p))

    def test_desktop_conflicts_override_both_generations_of_agent(self):
        for local in (dict(charging=True), dict(plugged=True),
                      dict(battery_simulated=True), dict(battery_status=1),
                      dict(battery_status=2), dict(battery_status=4),
                      dict(battery_status=5)):
            for snapshot in (gauge(), gauge(current_ma=-1250, current_raw_ma=1250,
                                            current_inverted=True)):
                with self.subTest(local=local, snapshot=snapshot):
                    p = merge(snapshot, **local)
                    self.assertFalse(p.get("current_inverted"))
                    self.assertIsNone(battery_power(p))

    def test_ordinary_negative_gauge_cannot_bypass_charging_or_simulated_state(self):
        snapshot = gauge(current_ma=-1250)
        for local in (dict(charging=True), dict(plugged=True),
                      dict(battery_simulated=True), dict(battery_status=2)):
            with self.subTest(local=local):
                self.assertIsNone(battery_power(merge(snapshot, **local)))
        self.assertIsNone(battery_power(merge(gauge(current_ma=-1250, charging=True))))

    def test_phone_side_power_conflict_disallows_even_pre_normalized_values(self):
        for conflict in (dict(plugged=True), dict(battery_simulated=True),
                         dict(charging=True), dict(battery_status=2)):
            for raw in (-1250, 1250):
                with self.subTest(conflict=conflict, raw=raw):
                    snapshot = gauge(current_ma=-1250, current_raw_ma=raw,
                                     current_inverted=raw > 0, **conflict)
                    p = merge(snapshot, charging=False, battery_status=3)
                    self.assertFalse(p.get("current_inverted"))
                    self.assertIsNone(battery_power(p))

    def test_power_function_does_not_accept_raw_positive_or_invalid_values(self):
        # Changing signs belongs in normalization, never in the power formula.
        self.assertIsNone(battery_power(gauge(current_inverted=True)))
        for raw in (None, 0, 0.001, 30001, False, "1250", float("nan"), float("inf")):
            with self.subTest(raw=raw):
                p = merge(gauge(current_ma=raw))
                self.assertFalse(p.get("current_inverted"))
                self.assertIsNone(battery_power(p))
        for raw, volts, expected in ((.01, 2000, .00002), (30000, 10000, 300),
                                     (1250, 1999, None), (1250, 10001, None)):
            with self.subTest(raw=raw, volts=volts):
                p = merge(gauge(current_ma=raw, voltage_mv=volts))
                self.assertIs(p["current_inverted"], True)
                self.assertEqual(battery_power(p), expected)
        self.assertEqual(battery_power(gauge(current_ma=-1250)), 5)

    def test_stale_positive_gauge_is_rejected_or_replaced_with_fresh_sysfs(self):
        bridge = Bridge(None, "SIMULATED")
        bridge.usb = 1
        bridge.request = Mock(return_value=gauge())
        with patch("pulselab.bridge.time.monotonic", side_effect=[0, 2, 3, 4]):
            first, stale, fresh = {}, {}, {}
            bridge.enrich(first)
            bridge.enrich(stale)
            fallback = parse_battery(
                "AC powered: false\nUSB powered: false\nWireless powered: false\n"
                "status: 3\nvoltage: 3900", "current_now=-1000000")
            bridge.enrich(fallback)
            bridge.request.return_value = gauge(elapsed_ms=4100, current_ma=900)
            bridge.enrich(fresh)
        self.assertEqual(battery_power(first), 5)
        self.assertTrue(stale["sensor_stale"])
        self.assertFalse(stale.get("current_inverted"))
        self.assertIsNone(battery_power(stale))
        self.assertTrue(fallback["sensor_stale"])
        self.assertEqual(fallback["current_source"], "sysfs")
        self.assertEqual(fallback["current_raw_ma"], -1000)
        self.assertEqual(battery_power(fallback), 3.9)
        self.assertFalse(fresh["sensor_stale"])
        self.assertEqual(battery_power(fresh), 3.6)

    def test_plug_transition_breaks_energy_integration_and_forecast(self):
        # Synthetic 5 W discharge, 31 seconds. One charging sample removes two edges.
        points = [merge(gauge(elapsed_ms=i*1000), t=i, foreground="org.example",
                        is_foreground=True, charging=False) for i in range(32)]
        stats = summarize(points)
        self.assertEqual((stats["seconds"], stats["power_w"]), (31, 5))
        self.assertAlmostEqual(stats["wh"], 155 / 3600, places=6)
        run = dict(stats, id=1, unit="fixture", demo=False, name="synthetic")
        self.assertEqual(forecast([(run, 1)], 5000, 4, 100)["hours"], 4)
        points[15] = merge(gauge(elapsed_ms=15000), t=15, foreground="org.example",
                           is_foreground=True, charging=True)
        run.update(summarize(points))
        self.assertEqual((run["seconds"], run["power_w"]), (29, 5))
        self.assertRaises(ValueError, forecast, [(run, 1)], 5000, 4, 100)


if __name__ == "__main__":
    unittest.main()
