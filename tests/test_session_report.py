"""Offline fixtures. No ADB discovery, user database, network or browser required."""
import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tools import session_report as report


class SessionReports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "带 空格 #1.db"
        self.output = self.db.with_name("区间.html")
        with contextlib.closing(sqlite3.connect(self.db)) as con:
            con.executescript("""
                CREATE TABLE runs(id,name,model,unit,package,started,interval,demo,stats);
                CREATE TABLE config(run, profile, hardware);
                CREATE TABLE marks(id,run,t,label);
                CREATE TABLE samples(run,seq,point);
                INSERT INTO runs VALUES(7,'演示 <script>bad()</script> 192.0.2.4',
                  'UNUSED-SERIAL','very-secret-uid','com.example.game',1700000000,1,0,NULL);
                INSERT INTO marks VALUES(1,7,1,'隐藏在区间外');
                INSERT INTO marks VALUES(2,7,2,'开局 UID=12345 abcdef01 com.example.secret');
            """)
            hardware = dict(market_name="测试机", android="17", api=37, serial="SENSITIVE123",
                            gpu="Demo GPU", uid=12345, ip="192.0.2.4", soc="Test SOC")
            con.execute("INSERT INTO config VALUES(?,?,?)", (7,'{"fps_floor":42}',json.dumps(hardware)))
            for t in range(6):
                active = t != 4
                point = dict(t=t, is_foreground=active, foreground=(
                    "com.example.game" if active else "com.example.secret"),
                    sf_layer="secret-layer", current_ma=-1000, voltage_mv=4000,
                    charging=t<2, power_w=99999, battery_c=35,
                    fps=40 if 2<=t<=3 else 60, frame_ms=20, app_mem_mb=1024,
                    frame_intervals_ms=[20]*50, cpu_pct=30, gpu_pct=40)
                con.execute("INSERT INTO samples VALUES(?,?,?)",(7,t,json.dumps(point)))
            con.commit()

    def test_readonly_snapshot_and_serialization(self):
        before = self.db.read_bytes()
        with patch("tools.session_report.sqlite3.connect", wraps=sqlite3.connect) as connect:
            data = report.read_session(self.db,7,2,5)
            self.assertIn("?mode=ro", connect.call_args[0][0])
            self.assertTrue(connect.call_args[1]["uri"])
        self.assertEqual(before,self.db.read_bytes())
        self.assertEqual(data["summary"]["active"],3)
        self.assertEqual(data["summary"]["power_w"],4)
        self.assertEqual(data["summary"]["seconds"],1)
        self.assertEqual(data["summary"]["intervals"],150)
        self.assertEqual(data["events"],[dict(name="低帧率",start=2,end=3,count=2)])
        html = report.render(data)
        self.assertEqual(html.count("<svg "),8)
        self.assertIn("开局",html)
        self.assertIn("42 FPS",html)
        self.assertIn("4.000 W",html)
        self.assertIn("测试机",html)
        self.assertIn("采集中快照",html)
        self.assertIn("com.example.game",html)
        self.assertIn("&lt;script&gt;",html)
        for secret in ("隐藏在区间外","12345","192.0.2.4","abcdef01","com.example.secret",
                       "secret-layer","very-secret-uid","SENSITIVE123","UNUSED-SERIAL",
                       "<script","href=","src="):
            self.assertNotIn(secret,html)

    def test_charging_and_no_foreground(self):
        html = report.render(report.read_session(self.db,7,0,1))
        self.assertIn("缺少有效放电读数",html)
        self.assertNotIn("99999",html)
        self.assertIn("0.00 秒",html)
        hidden = report.render(report.read_session(self.db,7,4,4))
        self.assertNotIn("<svg ",hidden)
        self.assertIn("无有效前台读数",hidden)

    def test_frame_counts_and_latency_in_subrange_html(self):
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            for seq, fps in ((2, 120), (3, 30)):
                raw = db.execute("SELECT point FROM samples WHERE seq=?", (seq,)).fetchone()[0]
                point = dict(json.loads(raw), fps=fps, sf_frames=fps, current_ma=-750,
                             frame_intervals_ms=[1000/fps]*fps, sample_latency_ms=seq*10)
                db.execute("UPDATE samples SET point=? WHERE seq=?", (json.dumps(point), seq))
            db.commit()
        data = report.read_session(self.db, 7, 2, 3)
        self.assertEqual(data["summary"]["energy_frames"], 30)
        html = report.render(data)
        self.assertIn("100.00 mJ", html)
        self.assertIn("实计呈现帧", html)
        self.assertIn("30.00 ms", html)

    def test_old_format_and_cli(self):
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.executescript("DROP TABLE config; DROP TABLE marks;")
        args = ["--db",str(self.db),"--id","7","--start","2","--end","2",
                "--out",str(self.output)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(report.main(args),0)
            with self.assertRaises(SystemExit):
                report.main(args)
            self.assertEqual(report.main(args+["--force"]),0)
        html = self.output.read_text(encoding="utf-8")
        self.assertIn("<circle",html)
        self.assertIn("50 FPS",html)
        self.assertIn("@media print",html)
        self.assertNotIn("secret-layer",html)

    def test_invalid_selection_and_missing_database(self):
        for rid,start,end in ((9,0,None),(7,8,None),(7,3,2),(7,-1,None),(7,0,float("nan"))):
            with self.assertRaises(ValueError):
                report.read_session(self.db,rid,start,end)
        missing = self.db.with_name("missing.db")
        with self.assertRaises(FileNotFoundError):
            report.read_session(missing,7)
        self.assertFalse(missing.exists())

    def test_downsample_retains_extrema(self):
        data = [(i/20,85) for i in range(6000)]
        data[8], data[9] = (.4,1),(.45,127)
        result = report.compact(data)
        self.assertLess(len(result),1200)
        self.assertIn((.4,1),result)
        self.assertIn((.45,127),result)
        self.assertIn(data[-1],result)


if __name__ == "__main__":
    unittest.main()
