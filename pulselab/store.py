"""Local-only, append-oriented SQLite session store."""
import contextlib
import json
import math
import random
import sqlite3
import time

from .analysis import battery_power
from . import projects, quality


def encode(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class Store:
    def __init__(self, db):
        self.db = str(db)
        with self.open() as con:
            con.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS runs(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, model TEXT, unit TEXT,
                    package TEXT, started REAL, interval REAL, demo INTEGER, stats TEXT);
                CREATE TABLE IF NOT EXISTS samples(
                    run INTEGER, seq INTEGER, point TEXT, PRIMARY KEY(run,seq));
                CREATE TABLE IF NOT EXISTS scripts(name TEXT PRIMARY KEY, actions TEXT);
                CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS config(run INTEGER PRIMARY KEY, profile TEXT, hardware TEXT);
                CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY,run INTEGER,t REAL,label TEXT);
                CREATE INDEX IF NOT EXISTS marks_by_run ON marks(run,t);
            """ + projects.SCHEMA + quality.SCHEMA)
            pending = [x[0] for x in con.execute("SELECT id FROM runs WHERE stats IS NULL")]
            seed = not con.execute("SELECT 1 FROM settings WHERE name='seeded'").fetchone()
        for rid in pending:
            self.finish(rid)
        if seed:
            self.examples()
            with self.open() as con:
                con.execute("INSERT OR REPLACE INTO settings VALUES('seeded','1')")

    @contextlib.contextmanager
    def open(self):
        db = sqlite3.connect(self.db, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def start(self, name, model, unit, package, interval, demo=False, profile=None):
        with self.open() as con:
            rid = con.execute("INSERT INTO runs VALUES(NULL,?,?,?,?,?,?,?,NULL)",
                              (name,model,unit,package,time.time(),interval,int(demo))).lastrowid
            con.execute("INSERT INTO config VALUES(?,?,?)",(rid,encode(profile or {}),"{}"))
            if profile and not demo:
                con.execute("INSERT OR REPLACE INTO settings VALUES('last_profile',?)",(encode(profile),))
            return rid

    def last_profile(self):
        with self.open() as con:
            row = con.execute("SELECT value FROM settings WHERE name='last_profile'").fetchone()
        return json.loads(row[0]) if row else {}

    def hardware(self,rid,values):
        with self.open() as con:
            con.execute("UPDATE config SET hardware=? WHERE run=?",(encode(values),rid))

    def annotate(self,rid,t,label,revision=None):
        with self.open() as con:
            con.execute("BEGIN IMMEDIATE")
            t = projects.mark_time(con,rid,t,revision)
            count = con.execute("SELECT count(*) FROM marks WHERE run=?",(rid,)).fetchone()[0]
            if count>=projects.MAX_MARKS:
                raise ValueError("场景标记数量超过限制")
            return con.execute("INSERT INTO marks(run,t,label) VALUES(?,?,?)",(rid,t,label)).lastrowid

    def context(self,rid):
        with self.open() as con:
            con.execute("BEGIN")
            row = con.execute("SELECT interval FROM runs WHERE id=?",(rid,)).fetchone()
            if not row:
                return dict(profile={},hardware={},marks=[])
            view = projects.read_view(con,rid,interval=row[0],include_ids=True,marks_only=True)
            return self._read_context(con,rid,view)

    def report_inputs(self,rid,with_points=True):
        """Metadata, cuts, marks and measurements come from one SQLite snapshot."""
        with self.open() as con:
            con.execute("BEGIN")
            run = con.execute(self._meta_sql + " WHERE r.id=?", (rid,)).fetchone()
            if not run:
                raise ValueError("找不到会话")
            view = projects.read_view(con,rid,interval=run["interval"],include_ids=True,
                                      marks_only=not with_points)
            context = self._read_context(con,rid,view)
            meta = self.unpack(run)
            if with_points:
                meta.update({k:view[k] for k in projects.VIEW_FIELDS})
            return meta,context,view["points"] if with_points else None

    @staticmethod
    def _read_context(con,rid,view):
        row = con.execute("SELECT profile,hardware FROM config WHERE run=?",(rid,)).fetchone()
        result = dict(profile=json.loads(row[0]) if row else {}, hardware=json.loads(row[1]) if row else {},
                      marks=view["marks"])
        if view["exclusions"]:
            result["exclusions"] = view["exclusions"]
        return result

    def append(self, rid, seq, p):
        with self.open() as con:
            con.execute("INSERT INTO samples VALUES(?,?,?)", (rid, seq, encode(p)))

    def points(self, rid, after=-1):
        with self.open() as con:
            con.execute("BEGIN")
            return projects.read_points(con,rid,after)

    def finish(self, rid):
        with self.open() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT interval FROM runs WHERE id=?",(rid,)).fetchone()
            if not row:
                raise ValueError("找不到会话")
            s = projects.summary(projects.read_view(con,rid,interval=row[0]),row[0])
            con.execute("UPDATE runs SET stats=? WHERE id=?", (encode(s),rid))

    # Older databases and growing recordings have no cached display end yet.
    _meta_sql = ("SELECT r.*,coalesce(p.revision,0) AS revision,coalesce(p.imported,0) AS imported,"
                 "CASE WHEN instr(coalesce(r.stats,''),'\"display_end\"')=0 THEN "
                 "(SELECT point FROM samples WHERE run=r.id ORDER BY seq DESC LIMIT 1) END AS last_point "
                 "FROM runs r LEFT JOIN projects p ON p.run=r.id")

    def meta(self, rid):
        with self.open() as con:
            row = con.execute(self._meta_sql + " WHERE r.id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("找不到会话")
        return self.unpack(row)

    @staticmethod
    def unpack(row):
        r = dict(row)
        stats = r.pop("stats")
        last = r.pop("last_point",None)
        r["open"] = stats is None
        r.update(json.loads(stats or "{}"))
        r.pop("exclusions",None)
        if "display_end" not in r:
            r["display_end"] = json.loads(last)["t"] if last else 0
        for key in ("splice_count","simulate_count","simulated_samples"):
            r.setdefault(key,0)
        r["has_simulated"] = bool(r["simulated_samples"])
        return r

    def forecast_scenes(self,scenes):
        """Each scene and its simulation flag must come from the same revision."""
        result = []
        with self.open() as con:
            con.execute("BEGIN")
            for scene in scenes:
                row = con.execute(self._meta_sql + " WHERE r.id=?",(int(scene["id"]),)).fetchone()
                if not row:
                    raise ValueError("找不到会话")
                result.append((self.unpack(row),scene["weight"]))
        return result

    def runs(self):
        with self.open() as con:
            return [self.unpack(x) for x in con.execute(self._meta_sql + " ORDER BY r.id DESC")]

    def delete(self, rid):
        with self.open() as con:
            if not con.execute("DELETE FROM runs WHERE id=? AND stats IS NOT NULL", (rid,)).rowcount:
                raise ValueError("请先停止采集")
            con.execute("DELETE FROM samples WHERE run=?", (rid,))
            con.execute("DELETE FROM config WHERE run=?", (rid,))
            con.execute("DELETE FROM marks WHERE run=?", (rid,))
            con.execute("DELETE FROM projects WHERE run=?", (rid,))
            con.execute("DELETE FROM quality_images WHERE run=?", (rid,))

    def save(self, name, actions):
        with self.open() as con:
            con.execute("INSERT OR REPLACE INTO scripts VALUES(?,?)", (name,encode(actions)))

    def scripts(self):
        with self.open() as con:
            return {r[0]:json.loads(r[1]) for r in con.execute("SELECT * FROM scripts")}

    def examples(self):
        for variant, model, name, package in (
            (2, "Nova X1", "视频播放", "demo.video"),
            (1, "Orbit S", "高帧游戏", "demo.game"),
            (0, "Nova X1", "高帧游戏", "demo.game")):
            rid = self.start(name, model, "demo-"+model, package, 1, True)
            rng = random.Random(14+variant)
            with self.open() as con:
                for i in range(181):
                    n = rng.uniform
                    wave = 0.4*math.sin(i/9) + .18*math.cos(i/3) + .18*math.cos(i/1.7)
                    dip = max(0, 1-min(abs(i-k) for k in [22,57,94,127,153,164])/3)
                    fps = round([119,107,30][variant] - dip*[20,24,1][variant] +
                                n(-1.8, .6) * (.1 if variant==2 else 1) - abs(wave)*3, 1)
                    watts = [4.3,5.1,1.6][variant] + (wave + n(-.23,.23) + dip*.75)*(.4 if variant==2 else 1)
                    p = dict(t=i, seq=i, fps=fps, frame_ms=round(1000/fps, 2),
                             frame_p95_ms=round(1060/fps, 2), frame_max_ms=round(1200/fps+dip*35,2),
                             jank=int(dip>.95), big_jank=0, refresh_hz=120, gfx_fps=round(fps*.99,1),
                             battery_pct=82-i//150, battery_c=round(34+i*.019+wave*.3,1),
                             cpu_c=round(48+i*.028+wave*4,1), gpu_c=round(46+i*.023+wave*4,1),
                             cpu_pct=round([38,49,15][variant]+wave*10+n(-4,4),1),
                             gpu_pct=round([67,78,23][variant]+wave*10+n(-5,5),1),
                             cpu_mhz=round(2230+wave*300), gpu_mhz=round(685+wave*120),
                             app_cpu_pct=round(22+wave*8,1), mem_total_mb=12288,
                             app_mem_mb=round(2376+wave*35), mem_mb=round(7523+wave*100),
                             voltage_mv=4050-i//5, capacity_mah=4930, charging=False,
                             rx_kbs=round(150+wave*90,1), tx_kbs=round(38+wave*15,1),
                             foreground=package, is_foreground=True, link="演示", alerts=[],
                             optical_status="演示数据，无外部相机", sf_layer="Demo SurfaceView")
                    p["current_ma"] = -round(watts*1e6/p["voltage_mv"], 1)
                    p["power_w"] = battery_power(p)
                    p["frames_per_j"] = round(p["fps"]/p["power_w"], 2)
                    p["sf_refresh_hz"] = p["refresh_hz"]
                    con.execute("INSERT INTO samples VALUES(?,?,?)", (rid,i,encode(p)))
            self.finish(rid)
