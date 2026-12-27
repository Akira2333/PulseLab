"""Desktop integration tests using ephemeral loopback servers and temporary SQLite files.

No real ADB subprocess, LAN traffic, device or browser is required.
"""
import base64
import hashlib
import hmac
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import desktop
from pulselab.analysis import battery_power
from pulselab.bridge import Bridge, private_ip, wireless
from pulselab.lab import Lab
from pulselab.store import Store


# The protocol requires an RFC 1918 address. All requests are intercepted below.
TEST_LAN_IP = "10.0.0.1"
TEST_ENDPOINT = TEST_LAN_IP + ":3333"


def serve(test, server):
    thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
    thread.start()
    test.addCleanup(server.server_close)
    test.addCleanup(thread.join, 2)
    test.addCleanup(server.shutdown)
    return server


def wait_for(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError("timed out waiting for the simulated device")


class AndroidHandler(BaseHTTPRequestHandler):
    """Independent implementation of the signed subset used by these fixtures."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        phone = self.server
        nonce = self.headers.get("X-Nonce", "")
        message = (self.path + "\n" + nonce).encode()
        mac = hmac.new(phone.token, message, hashlib.sha256).hexdigest()
        if (not re.fullmatch("[0-9a-f]{32}", nonce) or nonce in phone.nonces or
                not hmac.compare_digest(mac, self.headers.get("X-Signature", ""))):
            self.send_error(403)
            return
        phone.nonces.add(nonce)
        phone.paths.append(self.path)
        data = dict(ok=True)
        if self.path.startswith("/sample"):
            data.update(ip=phone.ip, charging=False, current_ma=-1250, voltage_mv=4000,
                        capacity_mah=4900, capacity_source="battery/charge_full",
                        battery_status=3, light_lux=50, pressure_hpa=1000)
        elif self.path == "/frame":
            tiles = [base64.b64encode(bytes(pair) * 1152).decode("ascii")
                     for pair in ((0, 255), (255, 0))]
            data.update(width=64, height=36, frames=[
                dict(t=phone.time + i * 10, y=tiles[i % 2]) for i in range(110)
            ])
            phone.time += 1100
        body = json.dumps(data).encode()
        sig = hmac.new(phone.token, nonce.encode() + body, hashlib.sha256).hexdigest()
        self.send_response(200)
        self.send_header("X-Signature", sig)
        if phone.tamper:
            body = body.replace(b"-1250", b"-9999")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class SimulatedAdb:
    path = "simulated-adb"

    def __init__(self, test, serials=("A",)):
        self.phones = {}
        self.removed = []
        self.taps = []
        self.samples = 0
        for serial in serials:
            phone = serve(test, ThreadingHTTPServer(("127.0.0.1", 0), AndroidHandler))
            phone.token, phone.ip = b"", ""
            phone.paths, phone.nonces = [], set()
            phone.time, phone.tamper = 0, False
            self.phones[serial] = phone

    def devices(self):
        return [dict(serial=s, model="Fixture", state="device") for s in self.phones]

    def shell(self, serial, command, timeout=8):
        if command == "getprop ro.serialno":
            return "physical-" + ("A" if serial == TEST_ENDPOINT else serial)
        if command.startswith("pm path "):
            return "package:/data/app/base.apk"
        if ".PairActivity" in command:
            token = re.search(r"--es token ([0-9a-f]{64})\b", command)
            self.phones[serial].token = token[1].encode()
            return "Starting: Intent"
        if command.startswith("wm size"):
            return "Physical size: 1080x1920\nSurfaceOrientation: 0"
        if command.startswith("input tap "):
            self.taps.append((serial, command))
            return ""
        if "mark battery" in command:
            self.samples += 1
            # Real Sampler parsing and SF baseline selection run against shell text.
            fields = {
                "cpu": "cpu %d 0 0 %d 0 0 0 0" % (self.samples, self.samples * 3),
                "ram": "MemTotal: 8192000 kB\nMemAvailable: 2048000 kB",
                "battery": "AC powered: false\nUSB powered: false\nWireless powered: false\nstatus: 3",
                "focus": "mCurrentFocus=Window{123 u0 org.lab/.Player}",
                "layers": "SurfaceView[org.lab/.Player](BLAST)#1",
                "sf": "16666667\n" + "\n".join(
                    "0 %d 0" % (i * 16666667) for i in range(1, 1 + self.samples * 60)),
                "done": "",
            }
            return "\n".join("@@PL:" + key + "\n" + body for key, body in fields.items())
        if "mCurrentFocus=" in command:
            return "mCurrentFocus=Window{123 u0 org.lab/.Player}"
        raise AssertionError("unexpected simulated shell command")

    def run(self, serial, *args, timeout=8):
        if args == ("forward", "tcp:0", "tcp:39861"):
            return str(self.phones[serial].server_port)
        if args[:2] == ("forward", "--remove"):
            self.removed.append(serial)
            return ""
        raise AssertionError("unexpected simulated ADB command")


class TransportTests(unittest.TestCase):
    def test_signed_handshake_lan_failure_then_tunnel_and_tamper(self):
        adb = SimulatedAdb(self)
        phone = adb.phones["A"]
        phone.ip = TEST_LAN_IP
        bridge = Bridge(adb, "A")
        self.addCleanup(bridge.close)
        calls = []

        def route(host, port, timeout):
            calls.append((host, port))
            if host == phone.ip and phone.tamper:
                raise TimeoutError("simulated Wi-Fi loss")
            # Both transports are served on a single ephemeral loopback port.
            return HTTPConnection("127.0.0.1", phone.server_port, timeout=timeout)

        with patch("pulselab.bridge.http.client.HTTPConnection", side_effect=route):
            bridge.connect()
            self.assertFalse(bridge.error)
            self.assertEqual(calls[:2], [("127.0.0.1", phone.server_port), (phone.ip, 39862)])
            self.assertEqual(bridge.link, "局域网")
            phone.tamper = True
            with self.assertRaisesRegex(ValueError, "签名"):
                bridge.request("/sample")
            self.assertEqual(calls[-1], ("127.0.0.1", phone.server_port))
            phone.tamper = False
            self.assertEqual(bridge.request("/sample")["current_ma"], -1250)
            self.assertEqual(bridge.link, "ADB 隧道")
            self.assertEqual(len(phone.nonces), len(phone.paths))
            bridge.close()
            self.assertIn("A", adb.removed)

    def test_external_power_and_simulation_cannot_be_cleared_by_overlay(self):
        bridge = Bridge(Mock(), "A")
        bridge.usb = 1
        bridge.request = Mock(return_value=dict(charging=False, voltage_mv=4000,
                                                current_ma=-1000, battery_status=3))
        for point in (dict(charging=True), dict(charging=None, battery_simulated=True)):
            bridge.enrich(point)
            self.assertIsNone(battery_power(point))

    @patch("pulselab.bridge.subprocess.run")
    def test_wireless_pairing_uses_stdin_and_redacts_code(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "Successfully paired 654321")
        result = wireless(Mock(path="adb"), TEST_LAN_IP + ":12345", "654321")
        self.assertNotIn("654321", result)
        self.assertEqual(run.call_args[0][0], ["adb", "pair", TEST_LAN_IP + ":12345"])
        self.assertEqual(run.call_args[1]["input"].strip(), "654321")
        for address in ("public.example", "192.0.2.1", "127.0.0.1", "0.0.0.0", "::1"):
            self.assertRaises(ValueError, private_ip, address)
        self.assertRaises(ValueError, wireless, Mock(), TEST_LAN_IP + ":65536", "")
        self.assertEqual(run.call_count, 1)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        with patch("pulselab.lab.Adb", return_value=Mock(path="unused-adb")):
            self.lab = Lab(self.home, self.home, discover=False)
        self.api = serve(self, desktop.server(self.lab))

    def tearDown(self):
        # Stop all session and camera workers before cleanup closes any loopback port.
        self.lab.close()

    def call(self, op, data=None, status=200, **headers):
        conn = HTTPConnection("127.0.0.1", self.api.server_port, timeout=5)
        try:
            auth = {"Authorization": "Bearer " + self.api.secret}
            auth.update(headers)
            conn.request("POST", "/api/" + op, json.dumps({} if data is None else data), auth)
            response = conn.getresponse()
            body = json.loads(response.read())
            self.assertEqual(response.status, status, body)
            if status == 200:
                self.assertEqual(body["version"], desktop.VERSION)
                return body["data"]
            self.assertIn("error", body)
        finally:
            conn.close()

    def test_http_access_control_json_and_server_lifecycle(self):
        self.call("exit", status=403, Authorization="")
        self.call("exit", status=403, Origin="https://invalid.example")
        self.call("exit", status=403, Host="invalid.example")
        self.assertFalse(self.api.finished.is_set())
        self.call("state", [], status=400)
        self.assertEqual(self.call("state")["devices"], [])
        conn = HTTPConnection("127.0.0.1", self.api.server_port, timeout=5)
        try:
            conn.request("GET", "/")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
            self.assertNotIn(self.api.secret, response.read().decode("utf-8"))
            conn.request("GET", "/../VERSION")
            self.assertEqual(conn.getresponse().status, 404)
        finally:
            conn.close()
        self.call("exit")
        self.assertTrue(self.api.finished.is_set())

    def test_demo_forecast_and_script_storage(self):
        self.assertEqual(self.call("state")["runs"], [])
        self.call("examples")
        runs = self.call("state")["runs"]
        self.assertTrue(runs and all(r["demo"] for r in runs))
        same = [r for r in runs if r["unit"] == runs[0]["unit"]]
        other = next(r for r in runs if r["unit"] != runs[0]["unit"])
        self.assertGreaterEqual(len(same), 2)
        inputs = dict(voltage=3.85, usable=90,
                      scenes=[dict(id=r["id"], weight=1) for r in same])
        result = self.call("forecast", inputs)
        self.assertTrue(result["demo"])
        self.assertAlmostEqual(result["watts"], sum(r["power_w"] for r in same) / len(same), 3)
        inputs["scenes"].append(dict(id=other["id"], weight=1))
        self.call("forecast", inputs, status=400)
        script = dict(name="单指定位", actions=[dict(type="tap", x=.2, y=.8)])
        self.call("save", script)
        self.assertEqual(self.call("scripts")[script["name"]], script["actions"])
        self.call("save", dict(script, actions=[dict(type="shell")]), status=400)

    def test_recover_open_run_delete_and_single_writer(self):
        with desktop.lock_home(self.home):
            with self.assertRaises(RuntimeError):
                with desktop.lock_home(self.home):
                    self.fail("unexpected second writer")
        rid = self.lab.store.start("断线恢复", "Fixture", "A", "org.lab", 1)
        for seq in range(3):
            self.lab.store.append(rid, seq, dict(t=seq, seq=seq, charging=False,
                                                is_foreground=True, foreground="org.lab",
                                                current_ma=-1000, voltage_mv=4000))
        self.call("delete", dict(id=rid), status=400)
        self.lab.store = Store(self.home / "pulse.db")
        run = self.lab.store.meta(rid)
        self.assertFalse(run["open"])
        self.assertEqual((run["samples"], run["seconds"], run["power_w"]), (3, 2, 4))
        self.call("delete", dict(id=rid))
        self.assertEqual(self.call("points", dict(id=rid)), [])

    def test_auto_handshake_dual_camera_session_and_summary(self):
        adb = self.lab.adb = SimulatedAdb(self, ("A", "B"))
        adb.phones[TEST_ENDPOINT] = adb.phones["A"]
        with patch.object(self.lab.exit, "wait", side_effect=lambda _: self.lab.exit.set()):
            self.lab.scan()
        self.lab.exit.clear()
        self.assertEqual(set(self.lab.bridges), {"A", "B"}, self.lab.adb_error)
        wait_for(lambda: all(b.link == "ADB 隧道" for b in self.lab.bridges.values()))
        devices = self.call("state")["devices"]
        self.assertEqual(len(devices), 2)
        self.assertTrue(all(d["paired"] for d in devices))
        self.call("camera", dict(serial="A", target="A", threshold=4), status=400)
        self.call("camera", dict(serial="B", target="A", threshold=4))
        wait_for(lambda: self.call("state")["camera"].get("preview"))
        start = dict(serial="A", name="实时采集", package="org.lab", interval=1)
        self.call("start", dict(start, serial="B"), status=400)
        rid = self.call("start", start)
        self.call("start", start, status=400)
        actions = [dict(type="tap", x=0, y=1), dict(type="wait", ms=60000)]
        self.call("play", dict(serial="A", actions=actions), status=400)
        self.call("play", dict(serial="A", actions=actions, package="org.lab", count=2))
        wait_for(lambda: adb.taps)
        wait_for(lambda: len(self.call("points", dict(id=rid))) >= 3)
        self.call("stop", dict(serial="A"))
        wait_for(lambda: "A" not in self.call("state")["sessions"])
        wait_for(lambda: not self.call("state")["playing"])
        self.assertEqual(adb.taps, [("A", "input tap 0 1919")])
        self.call("camera-stop")
        self.assertIn("/camera/start", adb.phones["B"].paths)
        self.assertIn("/camera/stop", adb.phones["B"].paths)
        points = self.call("points", dict(id=rid, after=1))
        latest = points[0]
        self.assertEqual((latest["seq"], latest["fps"], latest["cpu_pct"]), (2, 60, 25))
        self.assertEqual((latest["power_w"], latest["frames_per_j"]), (5, 12))
        self.assertEqual((latest["camera_fps"], latest["optical_fps"]), (100, 100))
        self.assertEqual(latest["light_lux"], 50)
        self.assertNotIn("preview", latest)
        self.assertTrue(any("fps=60" in p for p in adb.phones["A"].paths))
        run = self.lab.store.meta(rid)
        self.assertFalse(run["open"])
        self.assertFalse(run["demo"])
        self.assertEqual(run["capacity_mah"], 4900)
        self.assertEqual(run["power_w"], 5)


if __name__ == "__main__":
    unittest.main()
