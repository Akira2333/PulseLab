"""End-to-end local library, automation, and FrameTimeline regression tests."""
import csv
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import cli
import desktop
from pulselab.lab import Lab, Session
from pulselab.trace import inspect
from pulselab.store import Store
from pulselab.insights import profile


class RecordsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.lab = Lab(root, root, discover=False)
        self.addCleanup(self.lab.close)
        self.store = self.lab.store

    def test_no_seed_atomic_delete_and_reopen(self):
        self.assertEqual(self.store.runs(), [])
        ids = self.store.examples()
        self.assertEqual(self.store.examples(), ids)
        self.assertEqual(len(ids), 3)
        run = self.store.start("原始数据", "phone", "A", "org.lab", 1)
        for bad in ([ids[0], run], [ids[1], 999], [ids[1], ids[1]], [True], []):
            with self.assertRaises(ValueError):
                self.lab.handle("runs-delete", dict(ids=bad, demo=True))
            self.assertEqual(len(self.store.runs()), 4)
        self.store.finish(run)
        with self.assertRaises(ValueError):
            self.lab.handle("runs-delete", dict(ids=[run], demo=True))
        self.assertEqual(self.lab.handle("runs-delete", dict(ids=ids, demo=True)), 3)
        reopened = Store(self.store.db)
        self.assertEqual([r["id"] for r in reopened.runs()], [run])
        self.assertEqual(reopened.points(ids[0]), [])

    def test_archives_use_current_view_and_preserve_original_project(self):
        rid = self.store.examples()[0]
        self.lab.handle("edit", dict(id=rid, action="exclude", start=1, end=3,
                                      mode="splice", revision=0))
        for fmt in ("csv", "summary", "html", "project"):
            raw = self.lab.handle("runs-export", dict(ids=[rid], format=fmt))
            with ZipFile(io.BytesIO(raw)) as archive:
                self.assertEqual(len(archive.namelist()), 1)
                body = archive.read(archive.namelist()[0])
                if fmt == "project":
                    self.assertEqual(len(json.loads(body)["samples"]), 181)
                if fmt == "html":
                    self.assertIn("拼接", body.decode())
                if fmt == "csv":
                    self.assertEqual(len(list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))), 178)
                if fmt == "summary":
                    row = next(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
                    self.assertEqual((row["revision"], row["samples"]), ("1", "178"))

    def test_delete_requires_full_confirmation(self):
        with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit):
            cli.parser().parse_args(["delete", "5", "--c"])

    def test_cli_over_authenticated_loopback(self):
        api = desktop.server(self.lab)
        self.addCleanup(api.server_close)
        thread = threading.Thread(target=api.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(api.shutdown)
        def call(*argv):
            args = cli.parser().parse_args(["--port", str(api.server_port), *argv])
            return cli.execute(args)
        with patch.dict(os.environ, PULSELAB_TOKEN=api.secret):
            self.assertEqual(call("list"), [])
            rid = str(call("examples")[0])
            self.assertEqual(call("list"), [])
            self.assertEqual(len(call("list","--demo")), 3)
            self.assertEqual(call("report",rid)["summary"]["samples"],181)
            out = str(Path(self.store.db).with_suffix(".pulselab"))
            call("export",rid,"--format","project","--out",out)
            with self.assertRaises(FileExistsError):
                call("export",rid,"--format","project","--out",out)
            new = str(call("import",out))
            self.assertNotEqual(rid,new)
            self.assertEqual(call("delete",new,"--demo","--confirm"),1)

    def test_probe_does_not_block_next_sample(self):
        from types import SimpleNamespace
        started, released = threading.Event(), threading.Event()
        marks = []
        rid = self.store.start("probe", "A", "A", "org.lab", 1)
        bridge = SimpleNamespace(usb=None, serial="test", enrich=lambda *_:None)
        run = Session(self.lab, bridge, rid, "org.lab", 1, profile())
        def capture(session, point):
            started.set()
            marks.append(released.wait(3))
            point["quality_error"] = "injected"
        def sample():
            if started.is_set():
                released.set()
                run.signal.set()
            return dict(foreground="org.lab", is_foreground=True)
        run.probe = SimpleNamespace(attempts=0, due=0, tick=capture)
        with patch("pulselab.lab.metrics.Sampler") as sampler, patch("pulselab.lab.hardware.describe",return_value={}):
            sampler.return_value.sample.side_effect = sample
            run.loop()
        self.assertEqual(marks, [True])
        points = self.store.points(rid)
        self.assertEqual(points[0]["quality_error"], "injected")
        self.assertNotIn("quality_error",points[-1])


class TraceTest(unittest.TestCase):
    def test_surface_only_and_exact_package(self):
        def message(tag, body):
            return tag + bytes([len(body)]) + body
        surface = message(b"\x2a", b"VRI-org.lab/.Home#5") + b"\x30\x02\x48\x40"
        packet = message(b"\x0a", message(b"\xe2\x04", message(b"\x22", surface)))
        row = inspect(packet, "org.lab")["layers"][0]
        self.assertEqual((row["late"],row["app_deadline_missed"]), (1,1))
        self.assertFalse(inspect(packet, "org.la")["matched"])
        with self.assertRaises(ValueError):
            inspect(packet[:-1], "org.lab")
