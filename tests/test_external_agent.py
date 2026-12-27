"""Offline contract tests for --android-agent. No ADB, network, files or workers."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch
from urllib.parse import parse_qs, urlsplit

from pulselab.bridge import Bridge, check_peer_sample, digest, peer_package
from pulselab.lab import Lab
from pulselab.local_monitor import PACKAGE


PACKAGE_ID = "org.example.Lab_2"
SERIAL = "offline-01"
SAMPLE = dict(ok=True, protocol=1, role="monitor", elapsed_ms=1234)


class ExternalAgent(unittest.TestCase):
    def setUp(self):
        with patch("pulselab.lab.Adb"), patch("pulselab.lab.adb_path"), \
                patch("pulselab.lab.Store"), patch("pulselab.lab.IOSMonitor"):
            self.lab = Lab(Path("."), Path("."), discover=False, android_agent=PACKAGE_ID)
        self.adb = self.lab.adb
        self.adb.shell.side_effect = self.shell
        self.adb.run.return_value = "24444"
        self.service = ""
        self.installed = True
        self.wire = Bridge(self.adb, SERIAL, PACKAGE_ID)
        self.lab.bridges[SERIAL] = self.wire
        self.payload = SAMPLE.copy()
        self.http = self.replace("pulselab.bridge.http.client.HTTPConnection").return_value
        self.http.getresponse.side_effect = self.response
        self.replace("pulselab.bridge.time.sleep")
        self.replace("pulselab.lab.worker")

    def replace(self, target):
        p = patch(target)
        self.addCleanup(p.stop)
        return p.start()

    def shell(self, serial, command, **kwargs):
        if command.startswith("pm path "):
            return "package:/data/app/test/base.apk" if self.installed else ""
        if command.startswith("dumpsys activity service "):
            return self.service
        return ""

    def response(self):
        # Simulate a signed response so the real _get envelope checks are exercised.
        nonce = self.http.request.call_args.kwargs["headers"]["X-Nonce"]
        body = json.dumps(self.payload).encode("utf-8")
        reply = Mock(status=200)
        reply.read.return_value = body
        reply.getheader.return_value = digest(self.wire.token, nonce.encode() + body)
        return reply

    def one_tick(self, fn, *args):
        self.lab.exit.clear()
        with patch.object(self.lab.exit, "wait", side_effect=lambda _: self.lab.exit.set()):
            fn(*args)
        self.lab.exit.clear()

    def test_invalid_package_rejected_before_adb(self):
        for value in ("", "agent", "org..app", ".org", "org.1app", "org.app ",
                      "org.app/.PairActivity", "org.app;id", "org.app\n", "org.app-test",
                      "org." + "a" * 252, False, 42):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Bridge(self.adb, SERIAL, value)
            with self.subTest(value=value), self.assertRaises(ValueError), \
                    patch("pulselab.lab.Adb", side_effect=AssertionError("invalid package")):
                Lab(Path("."), Path("."), discover=False, android_agent=value)
        self.assertEqual(self.adb.method_calls, [])
        self.assertEqual(peer_package(), PACKAGE)
        self.assertFalse(Bridge(self.adb, SERIAL).external)
        self.assertTrue(Bridge(self.adb, SERIAL, PACKAGE).external)

    def test_scan_and_every_handshake_use_selected_package(self):
        self.lab.bridges.clear()
        self.adb.devices.return_value = [dict(serial=SERIAL, state="device", model="fixture")]
        self.one_tick(self.lab.scan)
        self.assertFalse(self.lab.adb_error)
        self.wire = self.lab.bridges[SERIAL]
        self.assertTrue(self.wire.external)
        self.adb.shell.reset_mock()
        for role, requested in (("monitor", False), ("camera", False), ("monitor", True)):
            self.payload["role"] = role
            if requested:
                self.lab.handle("pair", dict(serial=SERIAL))
            else:
                self.wire.connect(role)
            self.assertTrue(self.wire.verified, self.wire.error)
            command = "am start -n %s/.PairActivity --es token %s --es role %s" % (
                PACKAGE_ID, self.wire.token, role)
            if requested:
                command += " --ez requested true"
            self.assertEqual(self.adb.shell.call_args_list, [
                call(SERIAL, "pm path " + PACKAGE_ID), call(SERIAL, command)])
            self.adb.shell.reset_mock()
            self.adb.run.assert_called_with(SERIAL, "forward", "tcp:0", "tcp:39861")

    def test_missing_custom_app_never_falls_back_or_installs(self):
        self.installed = False
        self.lab.apk = Mock()
        self.lab.apk.exists.return_value = True
        self.wire.connect()
        self.assertFalse(self.wire.verified)
        self.assertIn(PACKAGE_ID, self.wire.error)
        self.assertFalse(self.lab.state()["apk"])
        self.assertEqual(self.lab.state()["android_agent"], PACKAGE_ID)
        with self.assertRaises(ValueError):
            self.lab.handle("install", dict(serial=SERIAL))
        self.adb.shell.assert_called_once_with(SERIAL, "pm path " + PACKAGE_ID)
        self.adb.run.assert_not_called()
        self.http.request.assert_not_called()

    def test_custom_preview_ignores_local_features_and_never_activates(self):
        self.wire.connect()
        self.assertTrue(self.wire.verified, self.wire.error)
        self.http.request.reset_mock()
        with self.assertRaises(RuntimeError):
            self.wire.local_ticket()
        self.http.request.assert_not_called()
        sampler = self.replace("pulselab.lab.metrics.Sampler").return_value
        sampler.sample.return_value = dict(fps=60, cpu_pct=32.5, foreground="org.example.app")
        observe = self.replace("pulselab.local_monitor.Activation.observe")
        activate = self.replace("pulselab.local_monitor.start_collector")
        self.payload.update(local_capable=True, local_connected=True, preview_ms=500)
        for wants in (False, 1, True):
            self.payload["wants_preview"] = wants
            self.http.request.reset_mock()
            self.one_tick(self.lab.preview, self.wire)
            paths = [r.args[1] for r in self.http.request.call_args_list]
            self.assertEqual(paths[0], "/sample")
            if wants is True:
                self.assertEqual(len(paths), 2)
                self.assertEqual(urlsplit(paths[1]).path, "/sample")
                self.assertEqual(parse_qs(urlsplit(paths[1]).query),
                                 dict(fps=["60.00"], cpu=["32.50"], pkg=["org.example.app"]))
            else:
                self.assertEqual(paths, ["/sample"])
                sampler.sample.assert_not_called()
        sampler.sample.assert_called_once_with(preview=True)
        observe.assert_not_called()
        activate.assert_not_called()
        self.adb.shell_input.assert_not_called()

    def test_restart_requires_inactive_wire_and_matching_service(self):
        ready = "PULSESTATS wants_preview=1 wire=0 online=0"
        for line in ("", ready.replace("preview=1", "preview=0"), ready.replace("wire=0", "wire=1"),
                     ready.replace("online=0", "online=1"), ready + "\n" + ready, ready):
            self.service = line
            self.adb.shell.reset_mock()
            self.one_tick(self.lab.preview, self.wire)
            commands = [r.args[1] for r in self.adb.shell.call_args_list]
            self.assertIn("dumpsys activity service " + PACKAGE_ID + "/.AgentService", commands[0])
            self.assertEqual(self.wire.verified, line == ready)
            if line == ready:
                self.assertEqual(commands[1], "pm path " + PACKAGE_ID)
                self.assertIn(PACKAGE_ID + "/.PairActivity", commands[2])
                self.assertNotIn("requested", commands[2])
            else:
                self.assertEqual(len(commands), 1)

    def test_white_apl_commands_and_readback_use_external_package(self):
        screen = self.lab.screen
        screen.serial = SERIAL
        self.adb.shell.side_effect = None
        self.adb.shell.return_value = (
            "AC powered: false\nUSB powered: false\nWireless powered: false\n"
            "status: 3\nlevel: 70\nscale: 100\nvoltage: 3970\ntemperature: 320\n"
            "PULSEWHITE level=40 current=-500000 active=1 apl=50")
        screen.set_level(40)
        screen.show(40, 50)
        self.assertEqual(screen.point(40, 50)["apl"], 50)
        with self.assertRaises(ValueError):
            screen.point(40, 100)
        screen.set_level(-1)
        commands = [r.args[1] for r in self.adb.shell.call_args_list]
        component = PACKAGE_ID + "/.WhiteActivity"
        self.assertEqual(len(commands), 5)
        for c in commands:
            self.assertIn(component, c)
        self.assertIn("--ei level 40 --ei apl 50", commands[1])
        self.assertIn("dumpsys activity " + component, commands[2])
        self.assertIn("--ei level -1", commands[-1])

    def test_strict_sample_envelope(self):
        self.assertEqual(check_peer_sample(SAMPLE, "monitor"), SAMPLE)
        camera = dict(SAMPLE, role="camera", elapsed_ms=0)
        self.assertEqual(check_peer_sample(camera, "camera"), camera)
        invalid = [None, [], "ok", {}]
        for key in SAMPLE:
            invalid.append({k: v for k, v in SAMPLE.items() if k != key})
        for key, values in (("ok", (1, "true", False)), ("role", ("camera", None, "Monitor")),
                            ("protocol", (True, 1.0, 2, "1")),
                            ("elapsed_ms", (True, 1.0, "1", -1, 2**63, None))):
            invalid.extend(dict(SAMPLE, **{key: v}) for v in values)
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                check_peer_sample(data, "monitor")

    def test_bad_signed_sample_blocks_pairing_and_invalidates_existing_session(self):
        self.payload.pop("protocol")
        self.wire.connect()
        self.assertFalse(self.wire.verified)
        self.assertIsNone(self.wire.usb)
        self.assertIn("/sample", self.wire.error)
        self.payload = SAMPLE.copy()
        self.wire.connect()
        self.assertTrue(self.wire.verified, self.wire.error)
        self.payload["role"] = "camera"
        with self.assertRaises(ValueError):
            self.wire.send_metrics(dict(fps=60))
        self.assertFalse(self.wire.verified)
        self.assertEqual(self.wire.link, "ADB")


if __name__ == "__main__":
    unittest.main()
