"""A measured iOS timeline never overwrites a CA reading or creates energy."""
import contextlib
import csv
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import cli
import desktop
from pulselab import presentations, projects
from pulselab.insights import profile
from pulselab.ios import SampleBuilder
from pulselab.lab import Lab

FRAMES = "frame_ms\n" + "10\n"*990 + "20\n"*9 + "120\n"


class MeasuredFrames(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.lab = Lab(self.root, self.root, discover=False)
        self.addCleanup(self.lab.close)
        self.store = self.lab.store
        self.rid = self.store.start("验证", "iPhone", "ios-0123456789abcdef", "", 1)
        builder = SampleBuilder("usb")
        for t in range(14):
            self.store.append(self.rid, t, builder.sample(dict(kind="sample", at=t, frame_rx=t, fps=60), t))
        self.store.finish(self.rid)

    def api(self, op, **args):
        args.setdefault("id", self.rid)
        return self.lab.handle(op, args)

    def attach(self):
        return self.api("ios-frames-import", revision=0, text=FRAMES, offset=1)

    def test_full_range_and_partial_frames(self):
        old = self.api("points")
        self.assertIsNone(self.api("report")["summary"]["low_1_fps"])
        self.assertEqual(self.attach()["intervals"], 1000)
        full = self.api("report")["summary"]
        self.assertEqual(full["frame_source"], "external")
        self.assertEqual(full["low_1_fps"], 33.33)
        self.assertEqual(full["low_01_fps"], 8.33)
        self.assertEqual(full["frame_span_s"], 10.2)
        self.assertEqual(full["frame_present_fps"], 98.039)
        self.assertEqual(full["p99_ms"], 10)
        self.assertEqual(full["slow_count"], 1)
        self.assertEqual(full["frame_budget_miss_pct"], 1)
        self.assertEqual(full["fps"], 60)
        self.assertIsNone(full["power_w"])
        self.assertEqual(old, self.api("points"))
        self.assertNotIn("_ios_frames", self.api("context"))
        self.assertEqual(self.api("report",start=1,end=2)["summary"]["low_1_fps"],100)
        cut = self.api("report",start=1.001,end=2.009)["summary"]
        self.assertEqual(cut["intervals"],99)
        self.assertIsNone(cut["low_1_fps"])
        self.assertEqual(self.api("report",start=11,end=11.199)["summary"]["frame_max_ms"],20)
        self.assertEqual(self.api("report",start=12)["summary"]["intervals"],0)
        self.assertIsNone(self.api("report",start=12)["summary"]["low_1_fps"])

    def test_measured_frames_between_polls_remain_visible_in_every_view(self):
        from tools.session_report import read_session

        self.attach()
        window = dict(start=1.1, end=1.9)
        report = self.api("report", **window)["summary"]
        snapshot = read_session(self.store.db, self.rid, **window)
        self.assertEqual(report, snapshot["summary"])
        self.assertEqual(snapshot["points"], [])
        self.assertEqual((report["start"], report["end"], report["intervals"]), (1.1, 1.9, 80))
        self.assertEqual((report["fps_scope"], report["ios_transport"], report["app_cpu_basis"]),
                         ("screen", "usb", "single_core"))
        self.assertEqual((report["samples"], report["fps"], report["power_w"], report["wh"]),
                         (0, None, None, None))
        html = self.api("html", **window)
        self.assertIn("00:01.10 至 00:01.90", html)
        self.assertIn("仅含外部逐帧数据", html)
        self.assertNotIn("<svg ", html)
        self.assertNotIn("Android", html)
        peer = self.store.start("Android", "Phone", "other", "org.fixture", 1)
        for t in range(4):
            self.store.append(peer, t, dict(seq=t, t=t, is_foreground=True, fps=30))
        self.store.finish(peer)
        ids = [peer, self.rid]
        left, right = self.api("compare", ids=ids, **window)["runs"]
        self.assertEqual((left["samples"], left["fps"], left["start"]), (0, None, None))
        self.assertEqual((right["intervals"], right["samples"], right["p95_ms"]), (80, 0, 10))
        with self.assertRaises(ValueError):
            self.api("compare", ids=ids, start=1.101, end=1.109)
        with self.assertRaises(ValueError):
            self.api("html", start=1.101, end=1.109)

    def test_measured_bounds_extend_a_single_poll_without_inventing_more(self):
        self.attach()
        selection = dict(start=1.11, end=2.22)
        snapshot = self.api("report", **selection)["summary"]
        self.assertEqual((snapshot["start"], snapshot["end"], snapshot["intervals"],
                          snapshot["samples"]), (1.11, 2.22, 111, 1))
        html = self.api("html", **selection)
        self.assertIn("00:01.11 至 00:02.22", html)
        self.assertIn("1 个采样点", html)
        self.assertIn("<circle ", html)

    def test_only_report_contains_five_longest_complete_measured_intervals(self):
        from tools.session_report import read_session

        self.assertEqual(self.api("report")["frame_peaks"], [])
        self.attach()
        report = self.api("report")
        peaks = report["frame_peaks"]
        self.assertEqual(len(peaks), 5)
        self.assertEqual(peaks[0], dict(start=11.08, end=11.2, ms=120))
        self.assertEqual(peaks[1], dict(start=10.9, end=10.92, ms=20))
        self.assertEqual([p["ms"] for p in peaks], [120, 20, 20, 20, 20])
        self.assertEqual(peaks, read_session(self.store.db, self.rid)["frame_peaks"])
        self.assertNotIn("frame_peaks", report["summary"])
        self.assertNotIn("frame_peaks", self.store.meta(self.rid))
        self.assertEqual(self.api("report", start=11.05, end=11.19)["frame_peaks"],
                         [dict(start=11.06, end=11.08, ms=20)])
        self.assertEqual(self.api("report", start=11.1, end=11.2)["frame_peaks"], [])

    def test_portability_recompute_and_delete(self):
        self.attach()
        self.store.finish(self.rid)
        self.assertEqual(self.store.meta(self.rid)["low_1_fps"],33.33)
        self.assertIn("33.33", self.api("html"))
        with zipfile.ZipFile(io.BytesIO(self.api("runs-export", ids=[self.rid],format="summary"))) as z:
            row = next(csv.DictReader(io.StringIO(z.read("summary.csv").decode("utf-8-sig"))))
        self.assertEqual((row["frame_source"],row["low_01_fps"]),("external","8.33"))
        body = self.api("project-export")
        self.assertEqual(json.loads(body)["version"],3)
        second = self.lab.handle("project-import",body)
        self.assertEqual(self.store.meta(second)["low_1_fps"],33.33)
        self.assertEqual(self.api("ios-frames-export",id=second),self.api("ios-frames-export"))
        self.assertEqual(self.api("ios-frames-remove",id=second,revision=0)["revision"],1)
        comparison = self.api("compare", ids=[self.rid,second])["runs"]
        self.assertEqual([x["low_1_fps"] for x in comparison],[33.33,None])
        self.assertNotIn("ios_frames",json.loads(self.api("project-export",id=second)))
        self.api("runs-delete",ids=[self.rid],demo=False)
        with self.store.open() as con:
            self.assertIsNone(presentations.load(con,self.rid))

    def test_revision_and_incompatible_edits(self):
        for kwargs in (dict(id=True),dict(revision=True),dict(revision=1),dict(text="fps\n60\n")):
            with self.assertRaises(ValueError):
                self.api("ios-frames-import", **dict(dict(revision=0,text=FRAMES),**kwargs))
        self.attach()
        with self.assertRaises(ValueError):
            self.api("ios-frames-remove",revision=0)
        with self.assertRaises(ValueError):
            self.api("ios-frames-import",revision=1,text=FRAMES)
        with self.assertRaises(ValueError):
            self.api("edit",action="exclude",start=1,end=2,revision=1)
        self.api("ios-frames-remove",revision=1)
        self.api("edit",action="exclude",start=1,end=2,revision=2)
        with self.assertRaises(ValueError):
            self.api("ios-frames-import",revision=3,text=FRAMES)

    def test_strict_project_and_atomic_failure(self):
        self.attach()
        file,_ = projects._parse(self.api("project-export"))
        for data in ([0,0],[False,1000],[0,14_000_000_000],[1.2,1500],[0],None):
            bad = dict(file,ios_frames=dict(file["ios_frames"],stamps_ns=data))
            with self.assertRaises(ValueError):
                projects._validate(bad)
        for bad in (dict(file,version=2),dict(file,run=dict(file["run"],demo=1))):
            with self.assertRaises(ValueError):
                projects._validate(bad)
        self.api("ios-frames-remove",revision=1)
        with patch.object(projects,"MAX_PROJECT", 60), self.assertRaises(ValueError):
            self.api("ios-frames-import",revision=2,text=FRAMES)
        self.assertEqual(self.store.meta(self.rid)["revision"],2)
        with self.assertRaises(ValueError):
            self.api("ios-frames-export")

    def test_alignment_roundtrip(self):
        parse = presentations.parse
        self.assertEqual(parse("\ufeffpresent_s\r\n120\r\n120.010001\r\n120.11\r\n",-120,1)["stamps_ns"],
                         [0,10_001_000,110_000_000])
        data = parse("frame_ms\n10\n20\n30\n40\n",-.02,.05)
        self.assertEqual(data["stamps_ns"],[10_000_000,40_000_000])
        result = {}
        presentations.overlay(result,data,profile({}),.011,.04)
        self.assertEqual(result["intervals"],0)
        for text in ("fps\n1\n2","frame_ms\n0\n","present_s\n1\n1","frame_ms\nNaN",
                     "present_s\n1\n0","frame_ms\n16,16","frame_ms\n=1","frame_ms\n-1",
                     "present_s\n0\n1\n4000","present_s\n2\n3"):
            with self.assertRaises(ValueError):
                parse(text,0,1)

    def test_cli_roundtrip_over_loopback(self):
        server = desktop.server(self.lab)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        self.addCleanup(worker.join,2)
        self.addCleanup(server.shutdown)
        rid=str(self.rid)
        path = self.root / "frames.csv"
        out = self.root / "aligned.csv"
        path.write_text(FRAMES,encoding="utf-8")
        def run(*argv):
            args=cli.parser().parse_args(["--port",str(server.server_port),*argv])
            return cli.execute(args)
        with patch.dict(os.environ,PULSELAB_TOKEN=server.secret):
            self.assertEqual(run("ios-frames-import",rid,str(path),"--revision","0","--offset","1")["intervals"],1000)
            run("ios-frames-export",rid,"--out",str(out))
            self.assertEqual(out.read_text().splitlines()[:3],["present_s","1","1.01"])
            with self.assertRaises(FileExistsError):
                run("ios-frames-export",rid,"--out",str(out))
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                run("ios-frames-remove",rid,"--revision","1","--c")
            with self.assertRaises(ValueError):
                run("call","ios-frames-remove")
            run("ios-frames-remove",rid,"--revision","1","--confirm")
            self.assertEqual(run("ios-frames-import",rid,str(out),"--revision","2")["low_1_fps"],33.33)
        with patch("cli.LocalAPI") as client:
            run("ios-start","--device","test","--name","game","--bundle-id","net.game",
                "--target-fps","120","--fps-floor","95")
            client.return_value.assert_called_once_with("ios-start",device="test",name="game",
                bundle_id="net.game", profile=dict(target_fps=120,fps_floor=95))
            self.assertIs(type(client.return_value.call_args.kwargs["profile"]["target_fps"]),int)
