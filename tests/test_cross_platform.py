"""Exercise the shared library with concurrent mocked Android and iOS sources."""
import csv
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from pulselab import projects
from pulselab.ios import SampleBuilder
from pulselab.lab import Lab
from pulselab.store import Store, encode


KEY = "ios-0123456789abcdef"
DEVICE = dict(id=KEY, model="iPhone17,1", version="18.4", build="TEST")


def sample(t, fps):
    # The battery erroneously reports unplugged even on USB. Never count USB watts.
    battery = dict(plugged=False, charging=False, ma=-1000, mv=4000, updated=500+t,
                   temperature=31, level=42)
    return dict(kind="sample", at=t, frame_rx=t, fps=fps, battery_rx=t, battery=battery)


def csv_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


class CrossPlatformLibrary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lab = Lab(self.root, self.root, discover=False)
        self.addCleanup(self.lab.close)
        self.store = self.lab.store

    def api(self, op, **body):
        return self.lab.handle(op, body)

    def wait_for(self, ready):
        deadline = time.monotonic() + 5
        while not ready() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(ready())

    def ios_run(self, transport="wifi"):
        rid = self.store.start("iOS 采集", DEVICE["model"], KEY, "", 1)
        builder = SampleBuilder(transport)
        for t in range(5):
            self.store.append(rid, t, builder.sample(sample(t, 60), t))
        self.store.finish(rid)
        return rid

    def archive(self, ids, fmt):
        raw = self.api("runs-export", ids=ids, format=fmt)
        with ZipFile(io.BytesIO(raw)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def test_simultaneous_android_and_ios_through_local_api(self):
        # Enable only a mocked worker, with no discovery thread, real USB or ADB.
        self.lab.ios.enabled = True
        done = threading.Event()

        def events(python, script, stop, device, transport):
            if not device:
                yield dict(DEVICE, kind="device", transport=transport)
                return
            yield dict(DEVICE, kind="connected", transport=transport)
            for t, fps in enumerate((0, None, 30, 60)):
                yield sample(t, fps)
            done.set()
            stop.wait(10)

        serial = "MOCK"
        self.lab.devices = [dict(serial=serial, model="Android 1")]
        self.lab.units[serial] = "android-test"
        self.lab.bridges[serial] = Mock(serial=serial, link="ADB", usb=False, verified=False,
                                        role="", error="")
        def read():
            return dict(is_foreground=True, foreground="org.example.game", sf_layer="Surface",
                        fps=60, sf_frames=60, sf_elapsed_s=1, frame_intervals_ms=[16.667]*60,
                        charging=False, current_ma=-750, voltage_mv=4000)

        with patch("pulselab.ios.locate", return_value=(Path(__file__), Path(__file__))), \
             patch("pulselab.ios._events", events), patch("pulselab.lab.hardware.describe", return_value={}), \
             patch("pulselab.lab.metrics.Sampler") as sampler:
            sampler.return_value.sample.side_effect = read
            self.api("ios-scan", transport="usb")
            self.wait_for(lambda: not self.lab.ios.state()["busy"])
            android = self.api("start", serial=serial, name="Android", package="org.example.game")
            apple = self.api("ios-start", device=KEY, name="USB 采集", transport="usb")
            self.assertTrue(done.wait(5), self.lab.ios.state()["error"])
            self.wait_for(lambda: len(self.store.points(android)) >= 2)
            state = self.api("state")
            self.assertEqual((state["sessions"][serial]["id"], state["ios"]["id"]), (android, apple))
            runs = {r["id"]: r for r in state["runs"]}
            self.assertEqual((runs[android]["fps_scope"], runs[apple]["fps_scope"]), ("foreground","screen"))
            self.assertEqual(runs[apple]["ios_transport"], "usb")
            self.assertTrue(all(r["open"] for r in runs.values()))
            self.api("ios-stop", id=apple)
            self.wait_for(lambda: not self.lab.ios.state()["busy"])
            self.assertIn(serial, self.api("state")["sessions"])
            self.api("stop", id=android, serial=serial)
            self.wait_for(lambda: serial not in self.api("state")["sessions"])

        ids = [android, apple]
        android_summary, apple_summary = [self.api("report", id=i)["summary"] for i in ids]
        self.assertEqual((android_summary["fps"], android_summary["power_w"]), (60, 3))
        self.assertEqual((apple_summary["fps"], apple_summary["fps_coverage"]), (30, 75))
        self.assertEqual(apple_summary["battery_c"], 31)
        for field in ("wh", "power_w", "mj_per_frame", "low_1_fps", "p99_ms", "sf_gaps", "meet_pct"):
            self.assertIsNone(apple_summary[field], field)

        rows = csv_rows(self.archive(ids, "summary")["summary.csv"])
        self.assertEqual([r["fps_scope"] for r in rows], ["foreground", "screen"])
        self.assertEqual([r["fps_method"] for r in rows], ["counted", "sampled"])
        self.assertEqual([r["power_w"] for r in rows], ["3.0", ""])
        self.assertEqual((rows[1]["ios_transport"], rows[1]["wh"], rows[1]["sf_gaps"]), ("usb", "", ""))
        values = csv_rows(self.archive(ids, "csv")[f"run-{apple}.csv"])
        self.assertEqual([v["fps"] for v in values], ["0", "", "30", "60"])
        self.assertTrue(all(v["ios_transport"] == "usb" and not v["power_w"] for v in values))
        html = self.archive(ids, "html")[f"run-{apple}.html"].decode()
        self.assertIn("iOS 整屏 / USB", html)
        self.assertIn("Core Animation", html)
        for value in ("Wi-Fi", "SurfaceFlinger", KEY):
            self.assertNotIn(value, html)
        comparison = self.api("compare", ids=ids)
        self.assertTrue(comparison["mixed_scope"])
        self.assertTrue(comparison["note"])
        self.assertEqual([r["id"] for r in comparison["runs"]], ids)
        ios = next(r for r in comparison["runs"] if r["ios_screen"])
        self.assertEqual((ios["fps_scope"], ios["ios_transport"], ios["power_w"], ios["wh"]),
                         ("screen", "usb", None, None))
        self.assertEqual(ios["fps"], 30)
        with self.assertRaises(ValueError):
            self.api("compare", ids=[apple, self.store.examples()[0]])
        archive = self.archive(ids, "project")
        for rid in ids:
            copy = self.lab.handle("project-import", archive[f"run-{rid}.pulselab"])
            self.assertEqual(self.api("report", id=rid)["summary"], self.api("report", id=copy)["summary"])
            self.assertEqual(self.api("points", id=rid), self.api("points", id=copy))

    def test_previous_wifi_cache_and_missing_range_retain_source(self):
        rid = self.ios_run()
        with self.store.open() as con:
            stats = json.loads(con.execute("SELECT stats FROM runs WHERE id=?", (rid,)).fetchone()[0])
            stats.pop("ios_transport")
            stats.pop("fps_scope")
            con.execute("UPDATE runs SET stats=? WHERE id=?", (encode(stats), rid))
        meta = Store(self.store.db).meta(rid)
        self.assertEqual((meta["fps_scope"], meta["ios_transport"], meta["power_w"]), ("screen", "wifi", 4))
        self.assertIn("iOS 整屏 / Wi-Fi", self.api("html", id=rid))
        empty = self.api("report", id=rid, start=100)["summary"]
        self.assertEqual((empty["fps_scope"], empty["ios_transport"], empty["wh"]), ("screen", "wifi", None))
        zero = self.store.start("未连接", DEVICE["model"], KEY, "", 1)
        self.assertTrue(self.store.meta(zero)["ios_screen"])
        self.store.finish(zero)
        self.assertTrue(self.store.meta(zero)["ios_screen"])

    def test_import_rejects_mixed_transport_usb_watts_and_frame_counters(self):
        rid = self.ios_run()
        export = self.api("project-export", id=rid)
        for change in ("mixed", "power", "frames"):
            obj = json.loads(export)
            del obj["sha256"]
            if change == "mixed":
                obj["samples"][0]["link"] = "iOS USB"
            elif change == "power":
                for point in obj["samples"]:
                    point["link"] = "iOS USB"
            else:
                obj["samples"][0]["sf_frames"] = 60
            obj["sha256"] = projects._digest(obj)
            with self.assertRaises(ValueError):
                self.lab.handle("project-import", encode(obj).encode())
        self.assertEqual([r["id"] for r in self.store.runs()], [rid])
