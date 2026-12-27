"""Host-specific paths, offline process lifetime and agent-facing commands."""
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import cli
import desktop
from pulselab import host, ocr


class HostTests(unittest.TestCase):
    def test_native_bundle_and_adb_search(self):
        with tempfile.TemporaryDirectory() as temporary:
            # Hosted Windows runners may return DOS short paths and macOS uses /var symlinks.
            user = Path(temporary).resolve()
            app = user / "Test Space" / "PulseLab.app"
            cli_path = app / "Contents/MacOS/PulseLab-CLI"
            expected = user / "Library/Application Support/PulseLab"
            with patch.object(sys, "platform", "darwin"), patch.object(sys, "executable", str(cli_path)), \
                 patch.object(sys, "frozen", True, create=True), patch.object(Path, "home", return_value=user), \
                 patch.dict("os.environ", {}, clear=True), patch("shutil.which", return_value=None):
                self.assertEqual(host.platform_name(), "macos")
                self.assertEqual(host.base_dir(user), app.parent)
                self.assertEqual(host.default_home(), expected)
                expected.mkdir(parents=True)
                adb = user / "Library/Android/sdk/platform-tools/adb"
                adb.parent.mkdir(parents=True)
                adb.touch(mode=0o700)
                # Finder does not search for programs next to a downloaded app.
                app.parent.mkdir(parents=True)
                (app.parent / "adb").touch(mode=0o700)
                self.assertEqual(host.adb_path(app.parent), str(adb))
                other = user / "Custom SDK/adb"
                other.parent.mkdir()
                other.touch(mode=0o700)
                (expected / "adb-path.txt").write_text(str(other), encoding="utf-8")
                self.assertEqual(host.adb_path(app.parent), str(other))

    def test_windows_configured_adb(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with (patch.object(sys, "platform", "win32"),
                  patch.dict("os.environ", {"LOCALAPPDATA":temporary}, clear=True),
                  patch("pulselab.host.shutil.which", return_value=None)):
                self.assertEqual(host.default_home(), root / "PulseLab")
                app = root / "SDK/adb.exe"
                app.parent.mkdir()
                app.touch()
                (root / "adb-path.txt").write_text(str(app), encoding="utf-8-sig")
                self.assertEqual(host.adb_path(root), str(app))

    def test_window_pipe_closed(self):
        for failure in (None, OSError("closed")):
            finished = threading.Event()
            with patch("desktop.os.read", return_value=b"", side_effect=failure):
                desktop.watch_parent(finished)
            self.assertTrue(finished.is_set())

    def test_machine_readable_apple_workflow(self):
        with patch("cli.LocalAPI") as client:
            api = client.return_value
            api.return_value = {"ios": {"busy": False}}
            def call(*args):
                return cli.execute(cli.parser().parse_args(args))
            call("ios-scan", "--transport", "usb")
            api.assert_called_with("ios-scan", transport="usb")
            self.assertEqual(call("ios-status"), {"busy": False})
            call("ios-start", "--device", "ios-0123456789abcdef", "--transport", "usb", "--name", "采集")
            api.assert_called_with("ios-start", name="采集", transport="usb", device="ios-0123456789abcdef")
            call("ios-stop", "--id", "9")
            api.assert_called_with("ios-stop", id=9)
            call("compare", "1", "9", "--start", "10", "--end", "20")
            api.assert_called_with("compare", ids=[1,9], start=10., end=20.)

    def test_mac_ocr_only_uses_bundle_helper_and_stdin(self):
        with patch.object(sys, "platform", "darwin"), patch.object(sys, "frozen", True, create=True), \
             patch.object(ocr, "_valid_png", return_value=True), patch.object(ocr.subprocess, "run") as run:
            import base64
            png = b"0" * 16 + b"\0\0\0\1"*2
            run.return_value.returncode = 0
            run.return_value.stdout = b'["MAX 35.7 C"]'
            values = ocr.read_temperatures({"png": base64.b64encode(png).decode()})
            self.assertEqual(values[0]["value"], 35.7)
            self.assertEqual(Path(run.call_args.args[0][0]), Path(sys.executable).parent / "PulseLab-OCR")
            self.assertEqual(run.call_args.kwargs["input"], png)
