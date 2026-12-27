"""Offline checks for the external Android agent probe. All transports are mocks."""
import json
import unittest
from unittest.mock import Mock, patch

from pulselab import peer_check


class PeerCheckTests(unittest.TestCase):
    def setUp(self):
        self.adb = Mock()
        self.wait = Mock()
        bridge = patch.object(peer_check, "Bridge", autospec=True)
        self.addCleanup(bridge.stop)
        self.factory = bridge.start()
        self.wire = self.factory.return_value
        self.wire.package = "org.example.monitor"
        self.wire.verified = True
        self.wire.link = "ADB"
        self.wire.request.return_value = dict(elapsed_ms=1000)

    def probe(self):
        result = peer_check.probe(self.adb, "OFFLINE", self.wire.package, wait=self.wait)
        self.factory.assert_called_once_with(self.adb, "OFFLINE", self.wire.package)
        self.wire.connect.assert_called_once_with(requested=True)
        self.wire.close.assert_called_once_with()
        self.wire.local_ticket.assert_not_called()
        self.assertEqual(self.adb.mock_calls, [])
        return result

    def test_empty_query_checks_freshness_without_an_invented_fps(self):
        self.wire.send_metrics.return_value = dict(
            elapsed_ms=2000, current_raw_ma=-500, voltage_mv=4000, charging=False,
            battery_status=3, wants_preview=True, extra="private-fixture")
        result = self.probe()
        self.wire.request.assert_called_once_with("/sample")
        self.wire.send_metrics.assert_called_once_with({})
        self.wait.assert_not_called()
        for key in ("ok", "signed", "query_supported", "clock_advanced", "requests_preview"):
            self.assertIs(result[key], True)
        self.assertEqual(result["power_inputs"], dict(
            current_ma=True, voltage_mv=True, charging=True, battery_status=True))
        self.assertNotIn("private-fixture", json.dumps(result))

    def test_stale_clock_retries_are_bounded_and_missing_fields_remain_missing(self):
        self.wire.send_metrics.return_value = dict(elapsed_ms=1000)
        result = self.probe()
        self.assertEqual(self.wait.call_count, 3)
        self.assertFalse(result["ok"])
        self.assertFalse(result["clock_advanced"])
        self.assertFalse(any(result["power_inputs"].values()))

    def test_unverified_connection_does_not_leak_transport_details(self):
        self.wire.verified = False
        self.wire.error = "private-fixture"
        result = self.probe()
        self.assertFalse(result["signed"])
        self.assertFalse(result["ok"])
        self.assertNotIn("private-fixture", json.dumps(result))
        self.wire.request.assert_not_called()

    def test_failed_query_closes_the_forward_and_hides_the_exception(self):
        self.wire.send_metrics.side_effect = ValueError("private-fixture")
        result = self.probe()
        self.assertTrue(result["signed"])
        self.assertFalse(result["query_supported"])
        self.assertFalse(result["ok"])
        self.assertNotIn("private-fixture", json.dumps(result))
