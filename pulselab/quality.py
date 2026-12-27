"""Device captures and manual image evidence, separate from performance samples."""
import base64
import hashlib
import math
import struct
import time

from .hardware import _valid_png

SCHEMA = """
CREATE TABLE IF NOT EXISTS quality_images(
    id INTEGER PRIMARY KEY AUTOINCREMENT, run INTEGER NOT NULL, name TEXT NOT NULL,
    scene TEXT NOT NULL, source TEXT NOT NULL, stamp REAL, created REAL NOT NULL,
    w INTEGER NOT NULL, h INTEGER NOT NULL, digest TEXT NOT NULL, image BLOB NOT NULL,
    uncertainty_s REAL
);
CREATE INDEX IF NOT EXISTS quality_by_run ON quality_images(run,id);
"""
FIELDS = "id,run,name,scene,source,stamp,created,w,h,digest,uncertainty_s"
MAX_SIZE = 20*1024**2
MAX_LIBRARY = 1024**3


def migrate(con):
    """Keep older captures, with unknown timing error represented by NULL."""
    if "uncertainty_s" not in {row[1] for row in con.execute("PRAGMA table_info(quality_images)")}:
        con.execute("ALTER TABLE quality_images ADD COLUMN uncertainty_s REAL")


def _id(value):
    if type(value) is not int or value < 0:
        raise ValueError("无效的画面编号")
    return value


def _text(value, required=True):
    if not isinstance(value,str) or len(value)>80 or (required and not value.strip()):
        raise ValueError("请填写 1 至 80 字的画面名称")
    return value.strip()


def save(store, rid, name, scene, png, source, stamp=None, uncertainty_s=None):
    if uncertainty_s is not None and (stamp is None or type(uncertainty_s) not in (float, int)
                                      or not math.isfinite(uncertainty_s) or uncertainty_s < 0):
        raise ValueError("截图时间误差无效")
    if source not in ("manual","external","android","probe","recording"):
        raise ValueError("无效的画面来源")
    if not isinstance(png,str) or len(png)>MAX_SIZE*4//3+4:
        raise ValueError("单张图片不能超过 20 MiB")
    try:
        data = base64.b64decode(png,validate=True)
    except (ValueError,TypeError):
        raise ValueError("图片编码无效")
    if len(data)>MAX_SIZE or not _valid_png(data):
        raise ValueError("无效的 PNG 或图片过大")
    w,h = struct.unpack_from(">II",data,16)
    if min(w,h)<64 or w*h>16000000:
        raise ValueError("短边至少 64 像素，最多 1600 万像素")
    digest = hashlib.sha256(data).hexdigest()
    with store.open() as con:
        con.execute("BEGIN IMMEDIATE")
        if _id(rid) and not con.execute("SELECT 1 FROM runs WHERE id=?",(rid,)).fetchone():
            raise ValueError("关联会话不存在")
        count,total = con.execute("SELECT count(*),coalesce(sum(length(image)),0) FROM quality_images").fetchone()
        if count>=512 or total+len(data)>MAX_LIBRARY:
            raise ValueError("本地画面库已满，请导出并移除不再需要的画面")
        return con.execute(
            "INSERT INTO quality_images(run,name,scene,source,stamp,created,w,h,digest,image,uncertainty_s) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (rid, _text(name), _text(scene,False), source, stamp, time.time(), w, h,
             digest, data, uncertainty_s)).lastrowid


def handle(store, op, d):
    if op=="quality-add":
        source=d.get("source","manual")
        if source not in ("manual","external","recording"):
            raise ValueError("手动导入不能标注为设备直采")
        return save(store,d.get("run",0),d["name"],d.get("scene",""),d["png"],source)
    with store.open() as con:
        if op=="quality-list":
            return [dict(row) for row in con.execute("SELECT "+FIELDS+" FROM quality_images ORDER BY id DESC")]
        i=_id(d["id"])
        if op=="quality-get":
            row=con.execute("SELECT image,digest FROM quality_images WHERE id=?",(i,)).fetchone()
            if not row or hashlib.sha256(row[0]).hexdigest()!=row[1]:
                raise ValueError("画面缺失或摘要不一致，请刷新")
            return base64.b64encode(row[0]).decode("ascii")
        if op=="quality-remove":
            return bool(con.execute("DELETE FROM quality_images WHERE id=?",(i,)).rowcount)
        if op=="quality-rename":
            return bool(con.execute("UPDATE quality_images SET name=?,scene=? WHERE id=?",
                (_text(d["name"]),_text(d.get("scene",""),False),i)).rowcount)
    raise ValueError("未知画面操作")

class Probe:
    """Opt-in, serialized captures. Sample time stays on the raw monotonic clock."""
    def __init__(self, model):
        from random import SystemRandom
        self.rng = SystemRandom()
        self.model, self.attempts, self.due = model, 0, self.rng.uniform(3, 5)

    def tick(self, run, p):
        if (self.attempts >= 6 or p["t"] < self.due or not p.get("is_foreground")
                or not run.package or p.get("foreground") != run.package):
            return
        self.attempts += 1
        begin = time.monotonic()
        try:
            from .hardware import capture
            png = capture(run.lab.adb, run.bridge.serial, run.package)
            end = time.monotonic()
            if run.signal.is_set():
                return
            stamp = round((begin + end) * .5 - run.sample_start, 3)
            uncertainty = round((end - begin) * .5, 3)
            save(run.lab.store, run.rid, self.model[:80], run.package[:80], png, "probe", stamp, uncertainty)
            p.update(quality_stamp_s=stamp, quality_uncertainty_s=uncertainty)
        except Exception as exc:
            p["quality_error"] = str(exc)[:160]
        finally:
            self.due = time.monotonic() - run.sample_start + self.rng.uniform(6, 10)
