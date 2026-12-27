"""Independent offline acceptance tests for the workbench's public Lab API."""
import base64
import hashlib
import json
import sqlite3
import struct
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import desktop
from pulselab import extensions, ocr
from pulselab.insights import profile
from pulselab.lab import Lab
from pulselab.store import Store, encode

TINY_PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADEl"
            "EQVR42mP4//8/AAX+Av4zEpUUAAAAAElFTkSuQmCC")


class ProjectReview(unittest.TestCase):
    def setUp(self):
        self.lab = self.open_lab()
        self.rid = self.record(self.lab)

    def open_lab(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        with patch.object(Store, "examples"):
            lab = Lab(base, base, discover=False)
        self.addCleanup(lab.close)
        return lab

    @staticmethod
    def record(lab):
        store = lab.store
        rid = store.start("手工对照组", "原始机型", "demo-review", "org.fixture", 1,
                          demo=True, profile=profile({"cpu_ceiling": 70}))
        store.hardware(rid, {"soc": "Test chip", "android": "15"})
        for t, (watts, fps) in enumerate(((4, 60), (8, 60), (12, 75), (2, 30), (4, 30))):
            store.append(rid, t, dict(seq=t, t=t, fps=fps, foreground="org.fixture",
                                     is_foreground=True, sf_layer="Surface", cpu_pct=75,
                                     charging=False, current_ma=-250*watts, voltage_mv=4000,
                                     battery_status=3, power_w=watts, review_metric=t+0.25,
                                     frame_intervals_ms=[1000/fps]*50, alerts=[]))
        store.finish(rid)
        lab.handle("mark", {"id": rid, "t": 1, "label": "场景 A"})
        lab.handle("mark", {"id": rid, "t": 2, "label": "场景 B"})
        return rid

    def api(self, operation, **params):
        return self.lab.handle(operation, dict(id=self.rid, **params))

    def cut_middle(self):
        return self.api("edit", action="exclude", start=1.9, end=2.1,
                        revision=self.api("project")["revision"])

    def test_single_short_cut_breaks_all_time_based_statistics(self):
        before = self.api("report")
        self.assertEqual(before["summary"]["intervals"], 250)
        self.cut_middle()
        points = self.api("points")
        self.assertEqual([p["seq"] for p in points], [0, 1, 3, 4])
        self.assertEqual([p["t"] for p in points], [0, 1, 3, 4])
        self.assertTrue(points[2]["break_before"])
        report = self.api("report")
        stats = report["summary"]
        # 0..1 yields 6 J, 3..4 yields 3 J. The missing 1..3 edge would add 10 J.
        self.assertEqual((stats["seconds"], stats["foreground_s"]), (2, 2))
        self.assertEqual((stats["wh"], stats["power_w"]), (0.0025, 4.5))
        self.assertEqual(stats["mj_per_frame"], 100)
        self.assertEqual((stats["drops"], stats["intervals"]), (0, 200))
        events = [(e["start"], e["end"]) for e in report["events"] if "CPU" in e["name"]]
        self.assertEqual(events, [(0, 1), (3, 4)])
        current = next(run for run in self.api("state")["runs"] if run["id"] == self.rid)
        for field in ("seconds", "wh", "power_w", "foreground_s", "samples"):
            self.assertEqual(current[field], stats[field])

    def test_closed_subrange_straddling_cut_has_no_contiguous_duration(self):
        self.cut_middle()
        summary = self.api("report", start=1, end=3)["summary"]
        self.assertEqual((summary["samples"], summary["seconds"], summary["wh"]), (2, 0, 0))
        self.assertIsNone(summary["power_w"])
        self.assertIsNone(summary["mj_per_frame"])
        self.assertFalse(summary["drops"])

    def test_stale_editor_cannot_overwrite_or_undo_another_edit(self):
        old = self.api("project")
        saved = self.cut_middle()
        self.assertNotEqual(old["revision"], saved["revision"])
        for action in ("undo", "restore", "design"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.api("edit", action=action, revision=old["revision"],
                         design={"model": "stale"})
        self.assertEqual(self.api("project"), saved)
        self.assertEqual(len(self.api("points")), 4)

    def test_two_editors_cannot_both_commit_the_same_revision(self):
        old = self.api("project")["revision"]
        barrier = threading.Barrier(2, timeout=10)

        def edit(t):
            barrier.wait()
            try:
                self.api("edit", action="exclude", start=t-.1, end=t+.1, revision=old)
                return t
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            accepted = [t for t in workers.map(edit, (1, 3)) if t is not None]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(self.api("project")["revision"], old+1)
        self.assertEqual([p["t"] for p in self.api("points")],
                         [t for t in range(5) if t != accepted[0]])

    def test_between_sample_cut_is_visible_in_incremental_reads(self):
        self.api("edit", action="exclude", start=1.3, end=1.7)
        points = self.api("points")
        self.assertEqual(len(points), 5)
        self.assertEqual([p["t"] for p in points if p.get("break_before")], [2])
        self.assertEqual(self.api("report")["summary"]["seconds"], 3)
        for seq in (0, 1, 2, 3, 4):
            self.assertEqual(self.api("points", after=seq), points[seq+1:])

    def test_export_to_another_library_recreates_editable_record(self):
        source = self.api("points")
        original = self.api("context")
        self.api("edit", action="design", design={"model": "海报机型", "game": "示意游戏"})
        self.cut_middle()
        saved = self.api("project")
        data = self.api("project-export")
        self.assertIsInstance(data, bytes)
        self.assertEqual(len(json.loads(data)["samples"]), len(source))
        destination = self.open_lab()
        rid = destination.handle("project-import", data)
        self.assertIs(type(rid), int)
        imported = destination.handle("project", {"id": rid})
        self.assertTrue(imported["imported"])
        for field in ("design", "raw_samples", "raw_end", "exclusions"):
            self.assertEqual(imported[field], saved[field])
        self.assertEqual(destination.handle("points", {"id": rid}), self.api("points"))
        self.assertEqual(destination.handle("report", {"id": rid})["summary"],
                         self.api("report")["summary"])
        meta = destination.store.meta(rid)
        self.assertTrue(meta["demo"])
        self.assertEqual((meta["package"], meta["model"]), ("org.fixture", "原始机型"))
        destination.handle("edit", {"id": rid, "action": "restore"})
        restored = destination.handle("points", {"id": rid})
        self.assertEqual(restored, source)
        ctx = destination.handle("context", {"id": rid})
        for field in ("profile", "hardware"):
            self.assertEqual(ctx[field], original[field])
        self.assertEqual([(m["t"], m["label"]) for m in ctx["marks"]],
                         [(1, "场景 A"), (2, "场景 B")])
        self.assertEqual(self.api("project"), saved)

    def test_same_library_import_is_independent_of_source_and_other_sessions(self):
        rid2 = self.record(self.lab)
        untouched = self.lab.handle("report", {"id": rid2})
        self.cut_middle()
        imported = self.lab.handle("project-import", self.api("project-export"))
        self.assertNotIn(imported, (self.rid, rid2))
        self.lab.handle("delete", {"id": imported})
        self.assertEqual(len(self.api("points")), 4)
        self.assertEqual(self.lab.handle("report", {"id": rid2}), untouched)
        self.assertEqual(len(self.api("state")["runs"]), 2)

    def test_broken_import_never_partially_writes_or_changes_local_settings(self):
        self.cut_middle()
        project = self.api("project-export")
        malformed = json.loads(project)
        malformed["samples"][-1]["t"] = -1
        # Compare all application tables, including marks, history and settings.
        def dump():
            with self.lab.store.open() as db:
                return list(db.iterdump())
        initial = dump()
        for bad in (project[:-9], b"[]", b"\xff", json.dumps(malformed).encode()):
            with self.subTest(size=len(bad)):
                with self.assertRaises(ValueError):
                    self.lab.handle("project-import", bad)
                self.assertEqual(dump(), initial)

    def test_write_failure_halfway_through_import_rolls_back_every_table(self):
        self.cut_middle()
        project = self.api("project-export")
        with self.lab.store.open() as db:
            db.execute("""CREATE TRIGGER simulate_import_error BEFORE INSERT ON samples
                          WHEN NEW.seq = 3 BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
            before = list(db.iterdump())
        with self.assertRaises((sqlite3.DatabaseError, ValueError)):
            self.lab.handle("project-import", project)
        with self.lab.store.open() as db:
            self.assertEqual(list(db.iterdump()), before)

    def test_loopback_api_round_trip_larger_than_standard_json_request_limit(self):
        store = self.lab.store
        rid = store.start("长会话", "测试机", "demo-long", "org.fixture", 1, demo=True)
        sample = self.api("points")[0]
        sample["sf_note"] = "x"*1950
        with store.open() as db:
            db.executemany("INSERT INTO samples VALUES(?,?,?)",
                           ((rid, i, encode(dict(sample, seq=i, t=i))) for i in range(1100)))
        store.finish(rid)
        server = desktop.server(self.lab)
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        def post(op, payload):
            client = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            try:
                client.request("POST", "/api/"+op, payload,
                               {"Authorization": "Bearer "+server.secret})
                response = client.getresponse()
                return response.status, response.getheader("Content-Type"), response.read()
            finally:
                client.close()

        status, mime, body = post("project-export", json.dumps({"id": rid}).encode())
        self.assertEqual((status, mime), (200, "application/octet-stream"))
        self.assertGreater(len(body), 2*1024*1024)
        status, _, raw = post("project-import", body)
        self.assertEqual(status, 200)
        new = json.loads(raw)["data"]
        self.assertNotEqual(new, rid)
        self.assertEqual(store.points(new), store.points(rid))

    def test_extension_keys_cannot_create_cuts_or_block_export(self):
        class Reserved:
            metrics = {"break_before": ("插件字段", "", 0)}

            def update(self, p):
                return {"break_before": 1}

        class Custom:
            metrics = {"review_energy": ("每轮能量", "J", 2)}

            def update(self, p):
                return {"review_energy": p["power_w"] * 1.0}

        store = self.lab.store
        rid = store.start("扩展隔离", "测试机", "demo-review", "org.fixture", 1, demo=True)
        with patch.object(extensions, "PROCESSORS", [Reserved, Custom]):
            definitions = self.api("schema")["metrics"]
            self.assertNotIn("break_before", definitions)
            self.assertIn("review_energy", definitions)
            processors, errors = extensions.initialize()
            self.assertFalse(errors)
            for p in self.api("points"):
                extensions.extend(processors, p)
                self.assertNotIn("break_before", p)
                self.assertEqual(p["review_energy"], p["power_w"])
                self.assertTrue(p["processor_errors"])
                store.append(rid, p["seq"], p)
        store.finish(rid)
        body = self.lab.handle("project-export", {"id": rid})
        # The second installation is missing the processor and must not run it on import.
        other = self.open_lab()
        copy_id = other.handle("project-import", body)
        self.assertEqual(other.store.points(copy_id), store.points(rid))
        self.assertEqual(other.store.meta(copy_id)["seconds"], 4)

    def test_partial_thermal_matrix_survives_edit_cycle_and_misreported_values_fail(self):
        # Five valid cells with mean 20, two equally hot cells, first peak on the top row.
        blob = struct.pack("<6f", 8, float("nan"), 30, 30, 11, 21)
        side = dict(mode="matrix", estimated=False, method="CSV",
                    image="data:image/png;base64,"+TINY_PNG, roi=dict(x=0, y=0, w=1, h=1),
                    max=30, avg=20, hotspot=dict(x=5/6, y=.25),
                    matrix=dict(width=3, height=2, data=base64.b64encode(blob).decode("ascii")),
                    analysis=dict(valid=5, total=6, coverage=500/6, gridCount=5, gridAvg=20,
                                  warning=""))
        self.api("edit", action="design", design={"back": side})
        self.cut_middle()
        original = self.api("project-export")
        dest = self.open_lab()
        rid = dest.handle("project-import", original)
        for action in ("undo", "redo"):
            saved = dest.handle("edit", {"id": rid, "action": action})
            self.assertEqual(saved["design"]["back"], side)
        self.assertEqual(dest.handle("project-export", {"id": rid}), original)
        for field, altered in (("avg", 19), ("max", 31), ("estimated", True),
                               ("hotspot", {"x": 1/6, "y": .75}),
                               ("analysis", dict(side["analysis"], coverage=100)),
                               ("analysis", dict(side["analysis"], gridAvg=18)),
                               ("analysis", dict(side["analysis"], gridCount=4)),
                               ("matrix", dict(side["matrix"], width=2))):
            with self.subTest(field=field, altered=altered):
                f = json.loads(original)
                del f["sha256"]
                f["design"]["back"][field] = altered
                f["sha256"] = hashlib.sha256(encode(f).encode()).hexdigest()
                with self.assertRaises(ValueError):
                    dest.handle("project-import", encode(f).encode())
                self.assertEqual(len(dest.store.runs()), 1)


class OCRRecovery(unittest.TestCase):
    def test_timeout_and_unavailable_language_pack_allow_next_manual_retry(self):
        # Small valid PNG. The OCR service is a stand-in and never starts PowerShell.
        image = TINY_PNG
        answers = [subprocess.TimeoutExpired("offline", 18),
                   subprocess.CompletedProcess([], 2),
                   subprocess.CompletedProcess([], 0, stdout=b'["38.4 C"]')]
        with patch.object(ocr.subprocess, "run", side_effect=answers) as run:
            for _ in range(2):
                with self.assertRaises(ValueError):
                    ocr.read_temperatures({"png": image})
            out = ocr.read_temperatures({"png": image})
            self.assertEqual([item["value"] for item in out], [38.4])
            self.assertEqual(run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
