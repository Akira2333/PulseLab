"""Simulated device profiles and capture streams. No ADB or real device access."""
import base64
import struct
import threading
import unittest
import zlib
from unittest.mock import Mock, patch

from pulselab.adb import AdbError
from pulselab.hardware import capture, describe


PROFILE = """ro.product.marketname=
ro.product.vendor.marketname=Test Phone
ro.product.model=Example 01
ro.product.brand=Example
ro.build.version.release=16
ro.build.version.sdk=36
ro.mi.os.version.incremental=OS3.example
ro.build.version.incremental=obsolete
ro.soc.model=Sample Chipset
ro.product.cpu.abi=arm64-v8a
present=0-1,4
configured=12
cpu0=1800000
cpu1=1800000
cpu4=2350000
MemTotal:  12582912 kB
SwapTotal:        0 kB
Physical size: 1440x3200
Override size: 1080x2400
Physical density: 480
Override density: 365
   GLES: Example, Model 123, OpenGL ES 3.2 rev. vendor
    versionName=1.12.4-beta
"""
FOCUS = "mCurrentFocus=Window{a123 u0 org.demo/.Home}"


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(w=1, h=1):
    header = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) +
            png_chunk(b"IDAT", zlib.compress(b"\0\0")) + png_chunk(b"IEND", b""))


class ProfileTests(unittest.TestCase):
    def test_single_command_profile(self):
        adb = Mock()
        adb.shell.return_value = PROFILE
        self.assertEqual(describe(adb, "ABC", "org.demo"), {
            "market_name": "Test Phone", "model": "Example 01", "brand": "Example",
            "android": "16", "api": 36, "rom": "OS3.example", "soc": "Sample Chipset",
            "abi": "arm64-v8a", "cores": 3, "clusters": "2 × 1.80 GHz + 1 × 2.35 GHz",
            "ram_gb": 12.0, "swap_gb": 0.0, "density": 365, "resolution": "1080×2400",
            "gpu": "Model 123", "opengl": "OpenGL ES 3.2", "app_version": "1.12.4-beta"
        })
        adb.shell.assert_called_once()
        script = adb.shell.call_args[0][1]
        self.assertIn("dumpsys -t 2 package org.demo", script)
        for token in ["serialno", "android_id", "getprop |", "screencap"]:
            self.assertNotIn(token, script)

    def test_unknown_and_partial(self):
        adb = Mock()
        adb.shell.return_value = "Permission denied\nro.product.marketname=unknown\n"
        self.assertTrue(all(v is None for v in describe(adb, "ABC").values()))
        self.assertNotIn("dumpsys -t 2 package", adb.shell.call_args[0][1])
        adb.shell.return_value = ("present=3-0\nconfigured=8\ncpu0=1300000\n"
                                  "ro.board.platform=board\nro.opengles.version=196610\n")
        p = describe(adb, "ABC")
        self.assertEqual((p["cores"], p["soc"], p["opengl"]), (8, "board", "OpenGL ES 3.2"))
        self.assertIsNone(p["clusters"])

    def test_invalid_inputs_never_reach_adb(self):
        adb = Mock()
        for action in (capture, describe):
            self.assertRaises(ValueError, action, adb, "-a", "org.demo")
            self.assertRaises(ValueError, action, adb, "ABC", "org.demo;id")
        self.assertRaises(ValueError, capture, adb, "ABC", "")
        adb.shell.assert_not_called()


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.adb = Mock(path="mock/adb")
        self.adb.shell.return_value = FOCUS
        cm = patch("pulselab.hardware.subprocess.Popen")
        self.start = cm.start()
        self.addCleanup(cm.stop)
        self.proc = self.start.return_value.__enter__.return_value
        self.proc.stdout.read.return_value = png()
        self.proc.wait.return_value = 0

    def test_capture_bytes_unchanged(self):
        encoded = capture(self.adb, "ABC", "org.demo")
        self.assertEqual(base64.b64decode(encoded, validate=True), png())
        self.assertEqual(self.start.call_args[0][0],
                         ["mock/adb", "-s", "ABC", "exec-out", "screencap", "-p"])
        self.assertEqual(self.adb.shell.call_count, 2)
        self.proc.stdout.read.assert_called_once_with(20 * 1024 * 1024 + 1)
        self.proc.kill.assert_not_called()

    def test_focus_guard_before_and_after(self):
        self.adb.shell.return_value = "mCurrentFocus=null"
        self.assertRaisesRegex(AdbError, "未在前台", capture, self.adb, "ABC", "org.demo")
        self.start.assert_not_called()
        self.adb.shell.side_effect = [FOCUS, FOCUS.replace("org.demo", "org.demo.other")]
        self.assertRaisesRegex(AdbError, "已丢弃", capture, self.adb, "ABC", "org.demo")
        self.start.assert_called_once()

    def test_corrupt_or_oversized(self):
        for blob in (b"", png()[:-1], png() + b"\n", png(65535, 65535),
                     png().replace(b"IDAT", b"IDBT"), b"error: failure"):
            self.proc.stdout.read.return_value = blob
            self.assertRaisesRegex(AdbError, "PNG", capture, self.adb, "ABC", "org.demo")
        with patch("pulselab.hardware._CAPTURE_LIMIT", 32):
            self.proc.stdout.read.return_value = b"x" * 33
            self.assertRaisesRegex(AdbError, "超过", capture, self.adb, "ABC", "org.demo")
            self.proc.kill.assert_called_once()

    def test_timeout_kills_stream(self):
        released = threading.Event()
        self.proc.kill.side_effect = released.set
        self.proc.stdout.read.side_effect = lambda limit: released.wait(2) and b""
        with patch("pulselab.hardware._CAPTURE_TIMEOUT", .025):
            self.assertRaisesRegex(AdbError, "超时", capture, self.adb, "ABC", "org.demo")
        self.proc.kill.assert_called_once()

    def test_command_failure(self):
        self.proc.wait.return_value = 1
        self.assertRaisesRegex(AdbError, "截屏", capture, self.adb, "ABC", "org.demo")
        self.start.side_effect = OSError("missing")
        self.assertRaisesRegex(AdbError, "ADB", capture, self.adb, "ABC", "org.demo")
