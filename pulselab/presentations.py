"""An independent, measured frame timeline for a completed iOS run.

The operating system's one-second CA readings stay intact. Never expand an
FPS sample into evenly spaced frames. Durations are stored as integer
nanosecond boundaries so the same offsets survive CSV/project round trips.
"""
from bisect import bisect_left, bisect_right
from decimal import Decimal
import heapq
import io
import json
import re

from .design import encode, require
from .ios_energy import scope_fields
from .sampling import bounded

MAX_CSV = 16 * 1024**2
MAX_STAMPS = 1_000_001
SECOND = 1_000_000_000
MIN_INTERVAL = 1_000
MAX_INTERVAL = 3600 * SECOND
SCHEMA = """
CREATE TABLE IF NOT EXISTS ios_frames(
    run INTEGER PRIMARY KEY, timeline TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS remove_ios_frames AFTER DELETE ON runs
BEGIN DELETE FROM ios_frames WHERE run=OLD.id; END;
"""
NUMBER = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,12})?")


def _ns(seconds):
    return int(round(Decimal(str(seconds)) * SECOND))


def parse(text, offset, duration):
    require(isinstance(text, str) and 0 < len(text.encode("utf-8")) <= MAX_CSV,
            "请选择 16 MiB 以内的 UTF-8 逐帧 CSV")
    require(bounded(offset, -1e9, 1e9), "逐帧偏移需要有效秒数")
    stream = io.StringIO(text, newline=None)
    first = stream.readline().lstrip("\ufeff").strip()
    require(first in ("present_s", "frame_ms"), "首行应为 present_s 或 frame_ms，不能使用每秒 FPS")
    limit = _ns(duration)
    origin = _ns(offset)
    elapsed = 0
    previous = None if first == "present_s" else origin
    keep = [origin] if previous is not None and 0 <= origin <= limit else []
    count = 0
    for line_no, raw in enumerate(stream, 2):
        field = raw.strip()
        if not field:
            continue
        require(NUMBER.fullmatch(field), f"逐帧 CSV 第 {line_no} 行应为单个非负十进制数")
        if first == "present_s":
            stamp = origin + _ns(field)
        else:
            elapsed += int(round(Decimal(field) * 1_000_000))
            stamp = origin + elapsed
        if previous is not None:
            require(MIN_INTERVAL <= stamp - previous <= MAX_INTERVAL,
                    f"第 {line_no} 行时间未递增或间隔超过一小时，请检查单位和重复数据")
        previous = stamp
        count += 1
        require(count <= MAX_STAMPS - int(first == "frame_ms"), "逐帧记录最多 100 万个区间")
        if 0 <= stamp <= limit:
            keep.append(stamp)
    require(len(keep) >= 2, "没有完整帧落在会话内，请检查秒数、毫秒和时间偏移")
    return dict(format=first, offset_ns=origin, stamps_ns=keep)


def validate(data, duration):
    require(type(data) is dict and set(data) == {"format", "offset_ns", "stamps_ns"}
            and data["format"] in ("present_s", "frame_ms")
            and type(data["offset_ns"]) is int and abs(data["offset_ns"]) <= 10**18,
            "逐帧数据格式或偏移无效")
    stamps = data["stamps_ns"]
    require(type(stamps) is list and 2 <= len(stamps) <= MAX_STAMPS, "逐帧时间序列长度无效")
    limit = _ns(duration)
    prev = None
    for t in stamps:
        require(type(t) is int and 0 <= t <= limit and
                (prev is None or MIN_INTERVAL <= t-prev <= MAX_INTERVAL),
                "逐帧时间序列非递增、越界或间隔无效")
        prev = t


def load(con, rid):
    # Offline session_report also opens old, read-only databases.
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ios_frames'").fetchone():
        return None
    row = con.execute("SELECT timeline FROM ios_frames WHERE run=?", (rid,)).fetchone()
    return json.loads(row[0]) if row else None


def apply_to_selection(summary, data, settings, connection, start=0, end=None):
    """An iOS range can contain measured frames between two whole-screen polls."""
    if not summary["samples"]:
        summary.update(scope_fields(True, connection), sf_gaps=None, wh=None, app_cpu_basis="single_core")
    return overlay(summary, data, settings, start, end)


def overlay(summary, data, settings, start=0, end=None):
    if data is None:
        return []
    from .insights import frame_stats
    stamps = data["stamps_ns"]
    lo = bisect_left(stamps, _ns(start))
    hi = len(stamps) if end is None else bisect_right(stamps, _ns(end))
    intervals = [(stamps[i]-stamps[i-1])/1e6 for i in range(lo+1, hi)]
    n = len(intervals)
    summary.update(frame_stats(intervals))
    if n:
        # Report the union of observed bounds, not just the coarser CA polls.
        first, last = stamps[lo]/SECOND, stamps[hi-1]/SECOND
        summary["start"] = first if summary.get("start") is None else min(first, summary["start"])
        summary["end"] = last if summary.get("end") is None else max(last, summary["end"])
    budget = 1000 / settings["target_fps"]
    # Allow 0.001 ms for a decimal CSV rounded to microseconds.
    misses = sum(x > budget + .001 for x in intervals)
    summary.update(
        frame_source="external", frame_offset_s=data["offset_ns"]/SECOND,
        frame_present_fps=round(n*SECOND/(stamps[hi-1]-stamps[lo]), 3) if n else None,
        frame_first_s=stamps[lo]/SECOND if n else None,
        frame_last_s=stamps[hi-1]/SECOND if n else None,
        frame_span_s=round((stamps[hi-1]-stamps[lo])/SECOND, 6) if n else 0,
        frame_mean_ms=round(sum(intervals)/n, 4) if n else None,
        frame_max_ms=round(max(intervals), 4) if n else None,
        slow_count=sum(x >= settings["slow_frame_ms"] for x in intervals) if n else None,
        frame_budget_miss_pct=round(100*misses/n, 2) if n else None,
    )
    # Rank using integer durations. Keep only complete intervals inside the
    # selected range and break ties in the order in which they occurred.
    peaks = heapq.nlargest(5, range(lo+1, hi), key=lambda i: stamps[i]-stamps[i-1])
    return [dict(start=stamps[i-1]/SECOND, end=stamps[i]/SECOND,
                 ms=(stamps[i]-stamps[i-1])/1e6) for i in peaks]


def export(store, rid):
    with store.open() as con:
        data = load(con, rid)
    require(data, "当前记录没有外部逐帧数据")
    # Use fixed decimal formatting, including for timestamps < 0.0001 s.
    rows = io.StringIO()
    rows.write("present_s\n")
    for t in data["stamps_ns"]:
        sec, ns = divmod(t, SECOND)
        rows.write(f"{sec}.{ns:09d}".rstrip("0").rstrip(".") + "\n")
    body = rows.getvalue().encode("ascii")
    require(len(body) <= MAX_CSV, "时间戳 CSV 超出 16 MiB，请导出完整工程")
    return body


def change(store, payload, *, remove=False):
    from . import projects
    from .insights import profile
    rid, revision = payload.get("id"), payload.get("revision")
    require(type(rid) is int and 0 < rid < 2**63 and type(revision) is int and revision >= 0,
            "请提供会话编号及当前修订号")
    run = store.meta(rid)
    require(not run["open"] and not run["demo"] and run["ios_screen"] and run["samples"] > 0,
            "仅已停止且有采样的非演示 iOS 会话可附加逐帧数据")
    require(run["revision"] == revision, "工程已更新，请刷新后重试")
    data = None
    if not remove:
        data = parse(payload.get("text"), payload.get("offset", 0), run["display_end"])
    with store.open() as con:
        con.execute("BEGIN IMMEDIATE")
        row = projects._row(con, rid)
        state = projects._project(con, rid)
        require(state["revision"] == revision, "工程已更新，请刷新后重试")
        require(row["stats"] is not None and not row["demo"], "无法修改当前会话")
        attached = con.execute("SELECT 1 FROM ios_frames WHERE run=?", (rid,)).fetchone()
        if remove:
            require(attached, "没有可移除的逐帧数据")
            con.execute("DELETE FROM ios_frames WHERE run=?", (rid,))
        else:
            require(not attached, "请先移除已有逐帧数据")
            require(not projects.exclusions(con, rid) and not run.get("splice_count"),
                    "请先恢复时间线，逐帧数据须与原始时间轴对齐")
            con.execute("INSERT INTO ios_frames VALUES (?,?)", (rid, encode(data)))
        config = con.execute("SELECT profile FROM config WHERE run=?", (rid,)).fetchone()
        settings = profile(json.loads(config[0]) if config else {})
        view = projects.read_view(con, rid, interval=row["interval"])
        stats = projects.summary(view, row["interval"], settings)
        overlay(stats, data, settings)
        con.execute("UPDATE runs SET stats=? WHERE id=?", (encode(stats), rid))
        con.execute("INSERT INTO projects(run,revision) VALUES(?,1) "
                    "ON CONFLICT(run) DO UPDATE SET revision=revision+1", (rid,))
        if not remove:
            # Reject an attachment that would make a previously portable run unexportable.
            projects.export_snapshot(con, rid)
        return dict(id=rid, revision=revision+1, frame_source=stats.get("frame_source"),
                    intervals=stats.get("intervals", 0), low_1_fps=stats.get("low_1_fps"))
