"""Offline Android white-window integration. All ADB responses and waits are local fixtures."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pulselab import display
from pulselab.lab import Lab


SERIAL = "192.0.2.42:5555"  # Documentation-only endpoint, always passed to a mock.
OPTIONS = dict(serial=SERIAL, levels=[20, 80], warm=3, count=10)
DISCHARGE = """Current Battery Service state:
  AC powered: false
  USB powered: false
  Wireless powered: false
  status: 3
  level: 61
  voltage: 4000
  temperature: 301
"""
PLUGGED = DISCHARGE.replace("USB powered: false", "USB powered: true")


def reading(level=20, current=-500000, active=1):
    return f"    PULSEWHITE level={level} current={current} active={active}\n"


class DisplayInputs(unittest.TestCase):
    def test_options(self):
        self.assertEqual(display.settings({"levels": [1, 100]}),
                         dict(levels=[1, 100], warm=14, count=32))
        previous = dict(levels=[1, 100], warm=8, count=20)
        self.assertEqual(display.settings(previous), previous)
        for levels in [[20], [50, 30], [0, 100], [10, 101], [20, 20], [1.5, 5],
                       [True, 80], list(range(1, 14)), None, "1,2"]:
            with self.subTest(levels=levels), self.assertRaises(ValueError):
                display.settings(dict(OPTIONS, levels=levels))
        for changes in [dict(warm=2), dict(warm=26), dict(count=9), dict(count=41),
                        dict(warm=4.0), dict(count=True)]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                display.settings(dict(OPTIONS, **changes))

    def test_power_and_focus(self):
        for raw in [500000, -500000]:
            sample = display.reading(DISCHARGE + reading(current=raw), 20)
            self.assertEqual(sample["current_raw_ma"], raw / 1000)
            self.assertEqual(sample["power_w"], 2)
            self.assertIs(sample["active"], True)
            self.assertIs(sample["charging"], False)
            self.assertEqual(sample["battery_status"], 3)
        for raw in [0, -2147483648, 30000001]:
            self.assertIsNone(display.reading(DISCHARGE + reading(current=raw), 20)["power_w"])
        for msg in ["", reading(80), reading(active=0), reading() + reading()]:
            with self.assertRaises(ValueError):
                display.reading(DISCHARGE + msg, 20)
        for msg in [PLUGGED, DISCHARGE + "UPDATES STOPPED",
                    DISCHARGE.replace("status: 3", "status: 2"),
                    DISCHARGE.replace("Wireless powered: false", ""),
                    DISCHARGE.replace("Wireless powered: false", "Wireless powered: true")]:
            with self.assertRaises(ValueError):
                display.reading(msg + reading(), 20)


class DisplayLab(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.elapsed = 0
        self.levels = []
        self.power = DISCHARGE
        self.read = lambda level, i: self.power + reading(level, -500000 if level == 20 else -875000)
        self.read_count = 0
        self.adb = Mock(path="offline")
        self.adb.shell.side_effect = self.shell
        with patch("pulselab.lab.Adb", return_value=self.adb):
            self.lab = Lab(self.home, self.home, discover=False)
        self.lab.bridges[SERIAL] = Mock(link="offline", error="", role="fixture", usb=False)
        self.lab.devices.append(dict(serial=SERIAL, model="fixture", state="device"))
        clock = patch("pulselab.display.time")
        timer = clock.start()
        self.addCleanup(clock.stop)
        timer.monotonic.side_effect = lambda: self.elapsed
        timer.time.side_effect = lambda: 1800000000 + self.elapsed
        self.lab.screen.cancel.wait = Mock(side_effect=self.advance)
        self.addCleanup(self.lab.close)

    def shell(self, serial, command, **options):
        self.assertEqual(serial, SERIAL)
        if command == "dumpsys battery":
            return self.power
        if command == display.READ:
            self.read_count += 1
            return self.read(self.levels[-1], self.read_count)
        prefix = "am start -W -n " + display.COMPONENT + " --ei level "
        self.assertTrue(command.startswith(prefix), command)
        self.levels.append(int(command[len(prefix):]))
        return "Status: ok"

    def advance(self, seconds):
        self.elapsed += seconds
        return self.lab.screen.cancel.is_set()

    def start(self):
        self.assertTrue(self.lab.handle("display-start", dict(OPTIONS)))

    def finish(self):
        self.lab.screen.thread.join(3)
        self.assertFalse(self.lab.screen.thread.is_alive())
        self.assertIsNone(self.lab.screen.serial)
        data = self.lab.handle("display-data", {})
        self.assertFalse(data["active"])
        return data

    def test_route_archive_and_snapshots(self):
        self.start()
        data = self.finish()
        self.assertEqual(data["phase"], "测试结束", data.get("error"))
        self.assertEqual(self.levels, [20, 80, -1])
        self.assertEqual(len(data["samples"]), 20)
        self.assertEqual([s["t"] for s in data["samples"]], list(range(3, 13)) * 2)
        self.assertEqual([s["value"] for s in data["stages"]], [2, 3.5])
        self.assertEqual([s["delta"] for s in data["stages"]], [0, 1.5])
        self.assertNotIn("samples", self.lab.state()["screen"])
        path = Path(data["archive"])
        self.assertEqual(path.parent, self.home / "display")
        self.assertEqual(json.loads(path.read_text(encoding="utf8")), data)
        data["samples"].clear()
        self.assertEqual(len(self.lab.handle("display-data", {})["samples"]), 20)

    def test_no_valid_baseline(self):
        self.read = lambda level, i: DISCHARGE + reading(level, -(500000 + 320000 * (i % 2))
                                                        if level == 20 else -750000)
        self.start()
        data = self.finish()
        self.assertEqual([s["value"] for s in data["stages"]], [None, 3])
        self.assertEqual([s["delta"] for s in data["stages"]], [None, None])

    def test_refuse_before_launch(self):
        self.power = PLUGGED
        self.start()
        data = self.finish()
        self.assertEqual(data["phase"], "测试中断")
        self.assertEqual(self.levels, [])
        self.assertNotIn("archive", data)

    def test_lost_focus_or_power_during_stage(self):
        for msg in [PLUGGED + reading(), DISCHARGE + reading(active=0), DISCHARGE + reading(80)]:
            self.levels.clear()
            self.read_count = 0
            self.read = lambda level, i: DISCHARGE + reading(level) if i < 4 else msg
            self.start()
            data = self.finish()
            self.assertEqual(data["phase"], "测试中断")
            self.assertEqual(self.levels, [20, -1])
            self.assertEqual(data["stages"], [])
            self.assertEqual(len(data["samples"]), 3)
            self.assertTrue(Path(data["archive"]).is_file())

    def test_missing_sensor(self):
        self.read = lambda level, i: DISCHARGE + reading(level, -2147483648)
        self.start()
        data = self.finish()
        self.assertEqual(data["phase"], "测试中断")
        self.assertEqual(self.levels, [20, -1])
        self.assertEqual(len(data["samples"]), 4)
        self.assertTrue(all(p["power_w"] is None for p in data["samples"]))

    def test_disconnect_and_recovery(self):
        def offline(serial, command, **options):
            if command == display.READ or command.endswith("level -1"):
                raise TimeoutError("device offline")
            return self.shell(serial, command, **options)
        self.adb.shell.side_effect = offline
        self.start()
        data = self.finish()
        self.assertIn("offline", data["error"])
        self.assertIn("90", data["recovery"])
        self.assertEqual(data["stages"], [])

    def test_reject_busy_and_unauthorized(self):
        for key in ["camera", "playing", "recording", "sessions"]:
            with patch.object(self.lab, key, {SERIAL: True}), self.assertRaises(ValueError):
                self.lab.handle("display-start", OPTIONS)
        with self.assertRaises(ValueError):
            self.lab.handle("display-start", dict(OPTIONS, serial="OTHER"))
        self.adb.shell.assert_not_called()

    def test_user_stop_during_warmup(self):
        entered = threading.Event()
        unblock = threading.Event()

        def paused(seconds):
            entered.set()
            unblock.wait(3)
            return self.lab.screen.cancel.is_set()

        self.lab.screen.cancel.wait.side_effect = paused
        self.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(ValueError):
                self.lab.handle("display-start", OPTIONS)
            with self.assertRaises(ValueError):
                self.lab.handle("start", OPTIONS)
            self.assertTrue(self.lab.handle("display-stop", {}))
        finally:
            unblock.set()
        data = self.finish()
        self.assertEqual(data["phase"], "已停止")
        self.assertEqual(data["samples"], [])
        self.assertEqual(self.levels, [20, -1])


if __name__ == "__main__":
    unittest.main()
