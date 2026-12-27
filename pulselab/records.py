"""Review, export and remove runs. Each archive uses one immutable SQLite view."""
import csv
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile

from tools import session_report
from . import presentations, projects
from .insights import interval_report, profile

ACTIONS = {"ios-frames-import", "ios-frames-remove", "ios-frames-export",
           "calibrate", "context", "report", "html", "project", "project-import", "project-export",
           "edit", "points", "examples", "runs-delete", "runs-export", "compare"}
COMPARISON_METRICS = (
    "sample_low_1_fps", "sample_fps_count", "target_fps", "fps_floor", "sample_meet_pct",
    "sample_low_count", "low_streak_s", "low_total_s", "fps_median", "fps_stability_pct",
    "fps_cv_pct", "fps_std", "fps_min", "fps_max", "frame_source", "intervals", "p95_ms",
    "low_01_fps", "frame_mean_ms", "frame_max_ms", "cpu_pct", "gpu_pct", "app_cpu_pct",
    "frame_present_fps", "sample_expected", "frame_budget_miss_pct", "frame_offset_s", "frame_first_s", "frame_last_s", "frame_span_s",
    "app_cpu_basis", "app_mem_max", "rx_kbs", "tx_kbs", "ios_free_min", "ios_free_mb",
    "mem_mb", "mem_total_mb", "app_rss_mb", "app_rss_max",
    "gpu_renderer_pct", "gpu_tiler_pct", "ios_read_kbs", "ios_write_kbs", "ios_app_rx_pps", "ios_app_tx_pps",
    "ios_footprint_mb", "ios_footprint_max", "ios_app_rx_kbs", "ios_app_tx_kbs",
)
SUMMARY = ("id", "name", "model", "package", "started", "demo", "imported", "revision",
           "samples", "seconds", "foreground_s", "fps", "low_1_fps", "p99_ms",
           "power_w", "wh", "mj_per_frame", "energy_method", "energy_frames",
           "fps_coverage", "sample_coverage", "sample_missing", "sf_gaps", "latency_p95_ms",
           "splice_count", "simulated_samples", "ios_screen", "ios_transport", "fps_scope",
           "fps_method", "fps_count", "power_samples", "battery_c", "display_end") + COMPARISON_METRICS
LIMIT = 256 * 1024 * 1024


def check_ids(ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 100
            or any(type(i) is not int or not 1 <= i < 2**63 for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("请选择 1 至 100 条不同的测试记录")


def cell(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def csv_bytes(columns, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(cell(row.get(key)) for key in columns)
        if buf.tell() > LIMIT:
            raise ValueError("导出超过 256 MiB，请缩小范围")
    return buf.getvalue().encode("utf-8-sig")


def export_runs(store, ids, fmt):
    check_ids(ids)
    if fmt not in ("project", "html", "csv", "summary"):
        raise ValueError("未知导出格式")
    output = io.BytesIO()
    size = 0
    summaries = []
    with store.open() as con, ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        con.execute("BEGIN")
        for rid in ids:
            row = con.execute(store._meta_sql + " WHERE r.id=?", (rid,)).fetchone()
            if not row or row["stats"] is None:
                raise ValueError(f"记录 #{rid} 不存在或仍在采集中")
            run = store.unpack(row)
            if fmt == "summary":
                if run["samples"]:
                    run.update(session_report.read_snapshot(con, rid)["summary"])
                if not run.get("seconds"):
                    # Blank means no valid discharge interval, including USB captures.
                    run["wh"] = None
                summaries.append(run)
                continue
            if fmt == "project":
                ext = "pulselab"
                body = projects.export_snapshot(con, rid)
            elif fmt == "html":
                ext = fmt
                if not run["samples"]:
                    raise ValueError(f"记录 #{rid} 没有采样数据，请导出工程")
                body = session_report.render(session_report.read_snapshot(con, rid)).encode()
            else:
                ext = fmt
                points = projects.read_points(con, rid)
                base = {key: run[key] for key in ("id", "demo", "model", "name", "package", "revision",
                                                  "ios_screen", "ios_transport", "fps_scope")}
                columns = list(dict.fromkeys([*base, *(k for p in points for k in p)]))
                body = csv_bytes(columns, (dict(p, **base) for p in points))
            size += len(body)
            if size > LIMIT:
                raise ValueError("导出超过 256 MiB，请分批选择记录")
            prefix = "demo" if run["demo"] else "run"
            archive.writestr(f"{prefix}-{rid}.{ext}", body)
        if summaries:
            archive.writestr("summary.csv", csv_bytes(SUMMARY, summaries))
    return output.getvalue()


def compare_runs(store, ids, start=0, end=None):
    """Read all edited summaries at one SQLite revision, without inventing a winner."""
    check_ids(ids)
    if not 2 <= len(ids) <= 4:
        raise ValueError("请选择 2 至 4 条已结束的记录")
    rows = []
    with store.open() as con:
        con.execute("BEGIN")
        for rid in ids:
            row = con.execute(store._meta_sql + " WHERE r.id=?", (rid,)).fetchone()
            if not row or row["stats"] is None:
                raise ValueError(f"记录 #{rid} 不存在或仍在采集中")
            run = store.unpack(row)
            if rows and bool(run["demo"]) != bool(rows[0]["demo"]):
                raise ValueError("实测库与演示库不能混合对比")
            # A valid external interval can fall between the other device's polls.
            # Preserve an empty row for that peer instead of borrowing its full-run stats.
            stats = session_report.read_snapshot(con, rid, start, end, allow_empty=True)["summary"]
            # Do not inherit full-run values for a metric missing in a subrange.
            item = {k: run.get(k) for k in ("id", "name", "model", "package", "demo", "revision",
                                             "fps_scope", "ios_screen", "ios_transport", "has_simulated")}
            item.update({k: stats.get(k) for k in ("start", "end", "samples", "fps", "fps_count",
                         "fps_coverage", "fps_method", "sample_coverage", "battery_c", "power_w",
                         "seconds", "wh", "low_1_fps", "p99_ms", "mj_per_frame", "power_samples",
                         "foreground_s", "latency_p95_ms", "sample_missing", "sf_gaps") + COMPARISON_METRICS})
            if not item["seconds"]:
                item.update(wh=None, power_w=None)
            rows.append(item)
    if not any(item["samples"] or item["intervals"] for item in rows):
        raise ValueError("对比区间内没有采样记录或完整逐帧间隔")
    mixed = len({item["fps_scope"] for item in rows}) > 1
    return dict(alignment="elapsed_seconds", mixed_scope=mixed, runs=rows,
                note=("整屏与前台图层帧率仅供对照趋势。iOS 应用 CPU 以单核为 100%，"
                      "Android 以全部核心为 100%，请勿直接排名。") if mixed else "")


def handle(store, op, data):
    if op in ("ios-frames-import", "ios-frames-remove"):
        return presentations.change(store, data, remove=op == "ios-frames-remove")
    if op == "ios-frames-export":
        check_ids([data.get("id")])
        return presentations.export(store, data["id"])
    if op == "compare":
        return compare_runs(store, data.get("ids"), data.get("start", 0), data.get("end"))
    if op == "project-import":
        return projects.import_project(store, data)
    if op == "examples":
        return store.examples()
    if op == "runs-delete":
        if type(data.get("demo")) is not bool:
            raise ValueError("请确认所选记录类型")
        return store.delete_runs(data.get("ids"), data["demo"])
    if op == "runs-export":
        return export_runs(store, data.get("ids"), data.get("format"))
    rid = int(data["id"])
    if op == "project-export":
        return projects.export_project(store, rid)
    if op == "project":
        return projects.project(store, rid)
    if op == "edit":
        return projects.edit(store, rid, data)
    if op == "points":
        return store.points(rid, int(data.get("after", -1)))
    start, end = data.get("start", 0), data.get("end")
    if op == "html":
        return session_report.render(session_report.read_session(store.db, rid, start, end))
    run, context, points = store.report_inputs(rid, with_points=op != "context")
    context["profile"] = profile(context["profile"])
    if op == "calibrate":
        from .calibration import calibrate
        if (run["open"] or run["demo"] or run.get("ios_screen") or run["splice_count"]
                or run["has_simulated"] or context.get("exclusions")):
            raise ValueError("校准需要完整且已结束的 Android 实测记录，请先恢复时间轴")
        text = data.get("text")
        if not isinstance(text, str) or len(text.encode()) > 8 * 1024 * 1024:
            raise ValueError("功率计文件应为 8 MiB 以内的 UTF-8 CSV")
        result = calibrate(points, text.lstrip("\ufeff"), data.get("offset", 0))
        return dict(result, id=rid, revision=run["revision"])
    if op == "context":
        return context
    result = interval_report(points, context["profile"], run["interval"], start, end)
    result["frame_peaks"] = []
    if run["ios_screen"]:
        result["frame_peaks"] = presentations.apply_to_selection(
            result["summary"], context.pop("_ios_frames", None), context["profile"], run["ios_transport"],
            start, end)
    result.update(revision=run["revision"], hardware=context["hardware"],
                  exclusions=context.get("exclusions", []),
                  marks=[m for m in context["marks"] if start <= m["t"] and (end is None or m["t"] <= end)],
                  run={k:run[k] for k in ("name","model","id","demo","package","interval","started",
                                          "ios_screen","ios_transport","fps_scope")
                       + projects.VIEW_FIELDS})
    result.update({k:run[k] for k in projects.VIEW_FIELDS})
    return result
