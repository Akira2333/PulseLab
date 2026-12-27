"""Local-only, append-oriented SQLite session store."""
import contextlib
import json
import re
import sqlite3
import time

from . import presentations, projects, quality
from .ios_energy import scope_fields, transport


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
            quality.migrate(con)
            # Refresh derived data when upgrading. Never rewrite original samples.
            pending = con.execute(
                "SELECT id FROM runs WHERE stats IS NULL OR instr(stats, ?) = 0 "
                "OR (instr(stats, ?) > 0 AND instr(stats, ?) = 0)",
                ('"sample_low_1_fps":', '"ios_screen":true', '"ios_transport":'),
            ).fetchall()
        for row in pending:
            self.finish(row[0])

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
            if profile and not demo and not re.fullmatch(r"ios-[0-9a-f]{16}", unit or ""):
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
                if meta.get("frame_source") == "external":
                    context["_ios_frames"] = presentations.load(con, rid)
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

    def capture_result(self, rid, point):
        fields = {k:point[k] for k in ("quality_stamp_s", "quality_uncertainty_s", "quality_error")
                  if k in point}
        if not fields:
            return
        key = (rid, point["seq"])
        with self.open() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT point FROM samples WHERE run=? AND seq=?", key).fetchone()
            if row:
                data = json.loads(row[0])
                data.update(fields)
                con.execute("UPDATE samples SET point=? WHERE run=? AND seq=?", (encode(data), *key))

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
            settings = projects.saved_profile(con, rid)
            s = projects.summary(projects.read_view(con,rid,interval=row[0]),row[0],settings)
            presentations.overlay(s, presentations.load(con,rid), projects.profile(settings))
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
        point = json.loads(last) if last else {}
        if "display_end" not in r:
            r["display_end"] = point.get("t", 0)
        # Before the first tick (or after a failed connection), only the device
        # key is available. Once samples exist, their source takes precedence.
        ios = bool(r.get("ios_screen") or point.get("ios_sample") == 1)
        if not point and not r.get("samples"):
            ios = bool(ios or re.fullmatch(r"ios-[0-9a-f]{16}", r["unit"] or ""))
        r.update(scope_fields(ios, r.get("ios_transport") or transport(point)))
        if ios and not r.get("samples"):
            r["sf_gaps"] = r["wh"] = None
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
        self.delete_runs([rid])

    def delete_runs(self, ids, demo=None):
        from .records import check_ids
        check_ids(ids)
        with self.open() as con:
            con.execute("BEGIN IMMEDIATE")
            for rid in ids:
                row = con.execute("SELECT stats,demo FROM runs WHERE id=?", (rid,)).fetchone()
                if not row or row["stats"] is None:
                    raise ValueError("记录不存在或仍在采集中，请刷新后重试")
                if demo is not None and bool(row["demo"]) != demo:
                    raise ValueError("演示记录与实测记录须分开删除")
            keys = [(rid,) for rid in ids]
            for table in ("samples", "config", "marks", "projects", "quality_images"):
                con.executemany(f"DELETE FROM {table} WHERE run=?", keys)
            con.executemany("DELETE FROM runs WHERE id=?", keys)
        return len(ids)

    def save(self, name, actions):
        with self.open() as con:
            con.execute("INSERT OR REPLACE INTO scripts VALUES(?,?)", (name,encode(actions)))

    def scripts(self):
        with self.open() as con:
            return {r[0]:json.loads(r[1]) for r in con.execute("SELECT * FROM scripts")}

    def examples(self):
        from .demos import samples
        with self.open() as con:
            con.execute("BEGIN IMMEDIATE")
            ids = [row[0] for row in con.execute("SELECT id FROM runs WHERE demo=1 ORDER BY id DESC")]
            if ids:
                return ids
            for variant, model, name, package in (
                (2, "Nova X1", "视频播放", "demo.video"),
                (1, "Orbit S", "高帧游戏", "demo.game"),
                (0, "Nova X1", "高帧游戏", "demo.game"),
            ):
                rid = con.execute("INSERT INTO runs VALUES(NULL,?,?,?,?,?,1,1,NULL)",
                                  (name,model,"demo-"+model,package,time.time())).lastrowid
                con.execute("INSERT INTO config VALUES(?,?,?)", (rid,"{}","{}"))
                con.executemany("INSERT INTO samples VALUES(?,?,?)",
                                ((rid,p["seq"],encode(p)) for p in samples(variant, package)))
                stats = projects.summary(projects.read_view(con, rid, interval=1), 1)
                con.execute("UPDATE runs SET stats=? WHERE id=?", (encode(stats), rid))
                ids.append(rid)
            return ids[::-1]
