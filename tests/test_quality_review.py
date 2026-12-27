"""Independent checks for UI assets and the legacy record boundary.

The database stays in memory. No phone, live session or external tool is used.
"""
from collections import Counter
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
import base64
import hashlib
import json
import sqlite3
import struct
import unittest
from unittest.mock import patch
import zlib

import desktop
from pulselab import projects, quality
from pulselab.store import Store


ROOT = Path(__file__).resolve().parents[1]


def image_bytes():
    def chunk(tag, data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",64,64,8,2,0,0,0))
            +chunk(b"IDAT",zlib.compress((b"\0"+b"\x53\xaa\xe4"*64)*64))+chunk(b"IEND",b""))


def legacy_thermal_project():
    """Build a v1 fixture independently of the current project exporter."""
    def encode(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")

    image = "data:image/png;base64," + base64.b64encode(image_bytes()).decode("ascii")
    matrix = base64.b64encode(struct.pack("<4f", 30, 34, 32, 32)).decode("ascii")
    front = dict(mode="matrix", image=image, estimated=False, calibration=None,
                 matrix=dict(width=2, height=2, data=matrix),
                 method="辐射温度矩阵", max=34, avg=32, hotspot=dict(x=.75, y=.25),
                 roi=dict(x=0, y=0, w=1, h=1), manualMax=None, manualAvg=None, points=[],
                 analysis=dict(valid=4, total=4, coverage=100, gridCount=4, gridAvg=32, warning=""))
    run = dict(demo=1, interval=1.0, model="Test fixture", name="合成温度矩阵",
               package="org.example.demo", started=1700000000.0, unit="demo-thermal")
    samples = [dict(t=i, seq=i, foreground=run["package"], is_foreground=True,
                    fps=60 - i % 3, battery_c=30 + i / 100) for i in range(45)]
    project = dict(format="PulseLabProject", version=1, run=run, profile={}, hardware={},
                   marks=[], samples=samples, history=[], cursor=0, design=dict(front=front))
    project["sha256"] = hashlib.sha256(encode(project)).hexdigest()
    return encode(project)


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            self.ids.append(values["id"])
        if tag in ("script", "link"):
            source = values.get("src") if tag == "script" else values.get("href")
            if source:
                self.links.append(source)


class MemoryStore(Store):
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        with patch.object(Store, "examples"):
            super().__init__(":memory:")

    @contextmanager
    def open(self):
        with self.connection as db:
            yield db


class QualityReview(unittest.TestCase):
    def test_random_probe_success_error_cancel_and_project_roundtrip(self):
        store = MemoryStore()
        self.addCleanup(store.connection.close)
        package = "com.example.synthetic"
        rid = store.start("独立取样回归", "样机", "internal", package, 1)
        run = SimpleNamespace(lab=SimpleNamespace(adb=None,store=store), rid=rid,
                              bridge=SimpleNamespace(serial="unit"), package=package,
                              signal=SimpleNamespace(is_set=lambda:False), sample_start=100)
        probe = quality.Probe("样机")
        encoded = base64.b64encode(image_bytes()).decode("ascii")
        clock = SimpleNamespace(monotonic=lambda:next(moments), time=lambda:1800000000)
        points = []
        # Generated screenshots only. Stub out capture before invoking Probe.
        with patch("pulselab.hardware.capture") as capture, patch.object(quality,"time",clock):
            for i in range(45):
                p = dict(seq=i,t=i,foreground=package,is_foreground=True,fps=60)
                moments = iter((100+i,100+i+.4,100+i+.5))
                probe.due = 1000 if i not in (3,4,14,24,34) else i
                if i == 3:
                    p["foreground"] = "com.example.other"
                capture.side_effect = ValueError("合成取样失败") if i == 14 else None
                capture.return_value = encoded
                run.signal.is_set = lambda: i==34
                probe.tick(run,p)
                points.append(p)
                store.append(rid,i,p)
            self.assertEqual(capture.call_count,4)
        store.finish(rid)
        self.assertEqual(points[4]["quality_stamp_s"],4.2)
        self.assertEqual(points[4]["quality_uncertainty_s"],.2)
        self.assertIn("合成取样失败",points[14]["quality_error"])
        self.assertNotIn("quality_stamp_s",points[34])
        rows = quality.handle(store,"quality-list",{})
        self.assertEqual([(p["source"], p["stamp"]) for p in rows],[("probe",24.2),("probe",4.2)])
        self.assertEqual([p["uncertainty_s"] for p in rows], [.2, .2])
        exported = projects.export_project(store,rid)
        copy = projects.import_project(store,exported)
        self.assertEqual(projects.export_project(store,copy),exported)
        self.assertEqual(len(quality.handle(store,"quality-list",{})),2)
        projects.edit(store,copy,dict(action="exclude",mode="simulate",start=20,end=28,revision=0))
        simulated = [r for r in store.points(copy) if r.get("simulated")]
        self.assertTrue(simulated)
        self.assertTrue(all(not k.startswith("quality_") for r in simulated for k in r))

    def test_legacy_capture_migration_keeps_images_and_unknown_uncertainty(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE quality_images(id INTEGER PRIMARY KEY, stamp REAL, image BLOB)")
        db.execute("INSERT INTO quality_images VALUES(1, 2.5, ?)", (b"original",))
        quality.migrate(db)
        quality.migrate(db)
        self.assertEqual(db.execute("SELECT stamp, image, uncertainty_s FROM quality_images").fetchone(),
                         (2.5, b"original", None))

    def test_local_ui_modules_are_registered_and_ids_unique(self):
        page = Assets()
        page.feed((ROOT/"web"/"index.html").read_text(encoding="utf8"))
        page.close()
        self.assertEqual([i for i,n in Counter(page.ids).items() if n > 1], [])
        self.assertIn("/app.js", page.links)
        self.assertTrue({"qualityEntry","fidelity","quality"}.issubset(page.ids))
        self.assertEqual(len(page.links), len(set(page.links)))
        for url in page.links+["/quality-worker.js","/quality-metrics.js"]:
            with self.subTest(url=url):
                self.assertIn(url, desktop.FILES)
                name, mime = desktop.FILES[url]
                file = ROOT/"web"/name
                self.assertTrue(file.is_file() and file.stat().st_size > 0)
                if file.suffix == ".js":
                    self.assertIn("javascript", mime)

    def test_prior_record_keeps_raw_data_and_replays_edit(self):
        raw = legacy_thermal_project()
        store = MemoryStore()
        self.addCleanup(store.connection.close)
        original_id = projects.import_project(store,raw)
        self.assertEqual(projects.export_project(store,original_id),raw)
        self.assertEqual(projects.project(store,original_id)["design"], json.loads(raw)["design"])
        original = store.points(original_id)
        projects.edit(store,original_id,dict(action="exclude",mode="simulate",
                                             start=12,end=18,revision=0))
        edited = projects.export_project(store,original_id)
        copied_id = projects.import_project(store,edited)
        self.assertEqual(projects.export_project(store,copied_id),edited)
        self.assertEqual(projects.project(store,copied_id)["design"], json.loads(raw)["design"])
        self.assertEqual(store.points(original_id),store.points(copied_id))
        self.assertTrue(store.meta(copied_id)["has_simulated"])
        projects.edit(store,copied_id,dict(action="restore",revision=0))
        self.assertEqual(store.points(copied_id),original)
        self.assertFalse(store.meta(copied_id)["has_simulated"])

    def test_attachments_have_separate_lifetime_and_digest(self):
        store = MemoryStore()
        self.addCleanup(store.connection.close)
        original = legacy_thermal_project()
        rid = projects.import_project(store,original)
        raw = image_bytes()
        encoded = base64.b64encode(raw).decode("ascii")
        attached = quality.save(store,rid,"sample","scene",encoded,"android",stamp=8.5)
        unlinked = quality.handle(store,"quality-add",dict(name="copy",png=encoded))
        self.assertEqual(projects.export_project(store,rid),original)
        self.assertTrue(quality.handle(store,"quality-rename",dict(id=attached,name="edited",scene="other")))
        catalog = {row["id"]:row for row in quality.handle(store,"quality-list",{})}
        self.assertEqual(catalog[attached]["source"],"android")
        self.assertEqual(catalog[attached]["digest"],hashlib.sha256(raw).hexdigest())
        self.assertEqual(catalog[attached]["stamp"],8.5)
        self.assertEqual(catalog[unlinked]["source"],"manual")
        store.delete(rid)
        self.assertEqual([row["id"] for row in quality.handle(store,"quality-list",{})],[unlinked])
        self.assertEqual(quality.handle(store,"quality-get",dict(id=unlinked)),encoded)
        with store.open() as db:
            db.execute("UPDATE quality_images SET image=? WHERE id=?",(b"truncated",unlinked))
        with self.assertRaises(ValueError):
            quality.handle(store,"quality-get",dict(id=unlinked))

    def test_manual_import_cannot_claim_direct_capture_or_unknown_run(self):
        store = MemoryStore()
        self.addCleanup(store.connection.close)
        encoded = base64.b64encode(image_bytes()).decode("ascii")
        for attributes in [dict(source="android"),dict(source="probe"),dict(run=17),
                           dict(run=True),dict(png=encoded[:-4])]:
            with self.subTest(**attributes), self.assertRaises(ValueError):
                quality.handle(store,"quality-add",dict({"name":"manual","png":encoded},**attributes))
        self.assertEqual(quality.handle(store,"quality-list",{}),[])


class DisplayReview(unittest.TestCase):
    # PULSEWHITE lines are fabricated test values, not on-device output.
    battery = ("AC powered: false\nUSB powered: false\nWireless powered: false\n"
               "status: 3\nvoltage: 4000\nlevel: 58\n")
    marker = "PULSEWHITE level=40 current=-1000000 active=1"

    def test_white_stage_requires_discharging_and_focused_window(self):
        from pulselab.display import reading
        base = self.battery + self.marker
        self.assertEqual(reading(base,40)["power_w"],4)
        for text in (self.battery, base+"\n"+self.marker,
                     base.replace("active=1","active=0"),
                     base.replace("level=40","level=50"),
                     base.replace("USB powered: false","USB powered: true"),
                     base.replace("Wireless powered: false","Wireless powered: true"),
                     base.replace("AC powered: false",""),
                     base.replace("status: 3","status: 2"),
                     "Updates stopped\n"+base):
            with self.subTest(text=text), self.assertRaises(ValueError):
                reading(text,40)
        missing = reading(base.replace("-1000000","-2147483648"),40)
        self.assertIsNone(missing["power_w"])

    def test_white_curve_rejects_drift_and_real_interruptions(self):
        from pulselab.display import reading
        from pulselab.display_curve import summarize_stage
        rows = [dict(reading(self.battery+self.marker,40),t=i) for i in range(14)]
        self.assertEqual(summarize_stage(rows)["value"],4)
        spike = [dict(p,power_w=8) if i==6 else p for i,p in enumerate(rows)]
        out = summarize_stage(spike)
        self.assertEqual(out["value"],4)
        self.assertEqual(out["discarded"],[6])
        for invalid in ([dict(p,power_w=4+i*.05) for i,p in enumerate(rows)],
                        [dict(p,t=i//2+.01*(i%2)) for i,p in enumerate(rows[:-1])],
                        [dict(p,active=None,plugged=None,charging=None) for p in rows],
                        rows[:5]+rows[10:], rows[:7], rows[::-1],
                        rows[:5]+[dict(rows[5],active=False)]+rows[6:]):
            self.assertIsNone(summarize_stage(invalid)["value"])

    def test_display_review_recomputes_and_skips_unfinished_stages(self):
        from pulselab.display import reading, review
        samples = []
        for level,current in [(40,-1000000),(80,-1500000)]:
            text = self.battery + f"PULSEWHITE level={level} current={current} active=1"
            for j in range(10):
                point = dict(reading(text, level),t=8+j,level=level)
                point["power_w"] = 80
                samples.append(point)
        report = dict(schema="pulselab.white/1",model="样机",active=False,started=1800000000,
                      levels=[40,80],count=10,warm=8,samples=samples,stages=[dict(value=999)])
        data = review(report)
        self.assertEqual([(s["value"],s["delta"]) for s in data["stages"]],[(4,0),(6,2)])
        self.assertEqual(review(data)["stages"],data["stages"])
        self.assertEqual(len(review(dict(report,samples=samples[:-1]))["stages"]),1)
        bad_points = [dict(plugged=True),dict(battery_simulated=True),dict(simulated=True),
                      dict(charging=True),dict(is_foreground=False),dict(plugged=None),
                      dict(external_connected=None),dict(charging=None),dict(active=None),
                      dict(t=7.999),dict(t=None)]
        for fields in bad_points:
            invalid = [dict(samples[0],**fields),*samples[1:]]
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                review(dict(report,samples=invalid))


class WirelessReview(unittest.TestCase):
    """Exercise the desktop path for a controlled mock stream, without a phone."""

    @staticmethod
    def trace(*, powered=False, period=20):
        from pulselab.ios import SampleBuilder
        builder = SampleBuilder()
        result = []
        for i in range(81):
            # Fresh updates alternate between 2 W and 6 W at 4 V. The first
            # reading only establishes the timestamp. Every intact interval
            # then averages exactly 4 W, including the short-window case.
            n = i // period
            battery = dict(plugged=powered and i == 45, charging=False,
                           ma=-500 if n % 2 else -1500, mv=4000,
                           updated=1800000000 + n * period)
            t = i + 1
            tick = dict(at=t, fps=90, frame_rx=t, battery_rx=t, battery=battery)
            result.append(builder.sample(tick, i))
        return result

    def test_sparse_power_is_consistent_in_project_and_interval(self):
        from pulselab.analysis import forecast
        from pulselab.insights import interval_report, profile
        store = MemoryStore()
        self.addCleanup(store.connection.close)
        rid = store.start("[iOS 整屏] 无线测试", "TestPhone1,1", "ios-0123456789abcdef", "", 1)
        store.hardware(rid, dict(brand="Apple", model="TestPhone1,1", rom="iOS 18.1"))
        samples = self.trace()
        self.assertEqual([(p["t"], p["power_w"]) for p in samples if p["power_w"] is not None],
                         [(21, 2), (41, 6), (61, 2), (81, 6)])
        for i, p in enumerate(samples):
            store.append(rid, i, p)
        store.finish(rid)
        archive = projects.export_project(store, rid)
        other = projects.import_project(store, archive)
        self.assertEqual(projects.export_project(store, other), archive)
        for key in (rid, other):
            s = store.meta(key)
            self.assertTrue(s["ios_screen"])
            with self.assertRaises(ValueError):
                forecast([(s,1)], 4000, 3.85, 100)
            self.assertEqual(s["seconds"], 60)
            self.assertAlmostEqual(s["wh"], 4*60/3600, places=6)
            self.assertEqual(s["power_w"], 4)
            self.assertEqual(s["fps"], 90)
            points = store.points(key)
            for start, end, expected in [(21, 61, 40), (22, 61, 20), (22, 60, 0)]:
                summary = interval_report(points, profile(), 1, start, end)["summary"]
                self.assertEqual(summary["seconds"], expected)
                self.assertEqual(summary["power_w"], 4 if expected else None)
        with self.assertRaises(ValueError):
            projects.edit(store, other, dict(action="exclude", mode="simulate",
                                              start=44, end=48, revision=0))
        self.assertEqual(projects.export_project(store, other), archive)
        projects.edit(store, other, dict(action="exclude", mode="splice",
                                          start=44, end=48, revision=0))
        self.assertEqual(store.meta(other)["seconds"], 40)
        self.assertEqual(store.meta(rid)["seconds"], 60)

    def test_sparse_power_never_crosses_supply_and_sampling_gaps(self):
        from pulselab.analysis import summarize
        from pulselab.insights import interval_report, profile
        self.assertEqual(summarize(self.trace(powered=True))["seconds"], 40)
        for flag in ("error", "splice_before", "simulated"):
            samples = self.trace()
            samples[45][flag] = True
            with self.subTest(flag=flag):
                self.assertEqual(summarize(samples)["seconds"], 40)
        # Even contiguous iOS samples provide no presentation timestamps.
        dense = interval_report(self.trace(period=1), profile())["summary"]
        self.assertEqual(dense["fps"], 90)
        self.assertEqual(dense["power_w"], 4)
        for key in ("low_1_fps", "frame_ms", "frame_mean_ms", "p99_ms", "mj_per_frame"):
            self.assertIsNone(dense.get(key), key)

    def test_wireless_report_names_its_measurement_scope(self):
        from pulselab.insights import interval_report, profile
        from tools.session_report import render
        samples = self.trace()
        run = dict(id=1,model="TestPhone1,1",demo=False,started=1800000000,name="模拟",
                   live=False,interval=1,package="",unit="private_identifier")
        data = interval_report(samples,profile())
        data.update(run=run, points=samples, marks=[],
                    hardware=dict(rom="iOS 18.1", model="TestPhone1,1", brand="Apple"))
        html = render(data)
        for token in ("Core Animation", "整屏", "电池", "iOS 18.1"):
            self.assertIn(token,html)
        for token in ("Android", "跟随前台", "平均呈现帧率", "private_identifier"):
            self.assertNotIn(token,html)
        self.assertGreaterEqual(html.count("<circle "),4)


if __name__ == "__main__":
    unittest.main()
