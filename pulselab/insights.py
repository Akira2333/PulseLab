"""Per-session sampling policy and transparent, local interval diagnostics."""
import math
import statistics
from collections import deque

from .analysis import bounded, numeric, summarize
from .sampling import frame_gap

# key: default, minimum, maximum, label, unit. The UI consumes the same definition.
RULES = {
    "target_fps": (60, 1, 500, "目标帧率", "FPS"),
    "fps_floor": (50, 0, 500, "低帧告警", "FPS"),
    "slow_frame_ms": (100, 5, 5000, "慢帧阈值", "ms"),
    "cpu_ceiling": (85, 1, 100, "整机 CPU 上限", "%"),
    "temp_ceiling": (45, 10, 90, "电池温度上限", "°C"),
    "consecutive": (3, 1, 20, "帧率核验连续窗口", "次"),
    "pss_interval": (5, 1, 10, "应用内存周期", "秒"),
    "duration": (0, 0, 86400, "定时停止 · 0 不限", "秒"),
}


def profile(overrides=None):
    if overrides is None:
        overrides = {}
    if not isinstance(overrides,dict) or set(overrides) - RULES.keys():
        raise ValueError("采集配置包含未知选项")
    settings = {}
    for k, (default, lo, hi, title, unit) in RULES.items():
        value = overrides.get(k, default)
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError("%s 应为 %d 至 %d 的整数"%(title, lo, hi))
        settings[k] = value
    if settings["fps_floor"]>settings["target_fps"]:
        raise ValueError("低帧告警阈值不能超过目标帧率")
    return settings


def intervals(point):
    return [ms for ms in point.get("frame_intervals_ms") or () if bounded(ms,.001,3600000)]


def frame_stats(values):
    if not values:
        return dict(intervals=0, p95_ms=None, p99_ms=None, low_1_fps=None, low_01_fps=None, frame_std_ms=None)
    ordered = sorted(values)
    n = len(ordered)
    # Do not call a maximum frame time a 1% Low if there are fewer than 100 frames.
    def tail(period):
        if n < period:
            return None
        count = (n+period-1)//period
        return round(1000/statistics.mean(ordered[-count:]), 2)

    return dict(intervals=n, p95_ms=round(ordered[math.ceil(n*.95)-1],3),
                p99_ms=round(ordered[math.ceil(n*.99)-1],3),
                low_1_fps=tail(100), low_01_fps=tail(1000),
                frame_std_ms=round(statistics.pstdev(values),3))


class RollingFrames:
    """Last 300 valid intervals, restricted to one layer and a continuous foreground."""
    def __init__(self):
        self.values = deque(maxlen=300)
        self.layer = None

    def update(self, p):
        layer = p.get("foreground"),p.get("sf_layer")
        rows = intervals(p)
        if not rows or layer!=self.layer or frame_gap(p) or not p.get("is_foreground") or p.get("break_before"):
            self.values.clear()
        self.layer = layer
        if rows and p.get("is_foreground"):
            self.values.extend(rows)
        p["low_1_fps"] = frame_stats(self.values)["low_1_fps"]


def violations(p, settings):
    if p.get("is_foreground") is not True:
        return []
    out = []
    for field, key, note in (("fps","fps_floor","低帧率"),("frame_max_ms","slow_frame_ms","慢帧"),
                             ("cpu_pct","cpu_ceiling","CPU 高负载"),("battery_c","temp_ceiling","电池温度偏高")):
        x = p.get(field)
        if numeric(x) and (x < settings[key] if field=="fps" else x >= settings[key]):
            out.append(note)
    return out


def interval_report(points, settings, interval=1, start=0, end=None):
    """Use raw frames for tail metrics, foreground sample values for per-sample ratios."""
    if not bounded(start,0,1e9) or (end is not None and not bounded(end,start,1e9)):
        raise ValueError("区间起止时间无效")
    selected = [p for p in points if p["t"] >= start and (end is None or p["t"] <= end)]
    clip_leading = start > 0 and len(selected) > 1 and selected[0].get("sf_frames") is not None
    if clip_leading:
        # Inclusive power endpoints, but the first SF history describes the
        # interval BEFORE the selection. Keep that sample as the left boundary.
        selected[0] = dict(selected[0], sf_frames=None, fps=None, frame_ms=None,
                           frame_intervals_ms=None, jank=None, big_jank=None,
                           frame_max_ms=None, sf_note="")
    summary = measures(selected, settings, interval, clip_leading)
    return dict(summary=summary, events=_events(selected, settings, interval), profile=settings)


def measures(selected, settings, interval, clip_leading=False):
    """Metrics common to the saved library, selected regions and batch reports."""
    active = [p for p in selected if p.get("is_foreground") is True]
    def column(k):
        return [p[k] for p in active if numeric(p.get(k))]
    def avg(xs):
        return round(statistics.mean(xs),3) if xs else None
    fps = column("fps")
    expected_fps = len(active) - int(clip_leading and selected[0].get("is_foreground") is True)
    summary = summarize(selected, interval, settings)
    if summary["ios_screen"]:
        # Screen scope has no foreground filter. Count missing polls and actual
        # errors in the denominator, even when all developer services failed.
        expected_fps = summary["sample_expected"]
        fps = [p["fps"] for p in active if bounded(p.get("fps"), 0, 500) and
               not (p.get("simulated") or p.get("error") or p.get("battery_simulated"))]
    raw = [] if summary["ios_screen"] else [x for p in active for x in intervals(p)]
    summary.update(frame_stats(raw))
    summary.update(
        start=selected[0]["t"] if selected else None, end=selected[-1]["t"] if selected else None,
        active=len(active), fps_count=len(fps),
        fps_coverage=round(100*len(fps)/expected_fps,2) if expected_fps else None,
        fps_min=min(fps) if fps else None, fps_max=max(fps) if fps else None,
        frame_source="sf" if raw else None,
        frame_budget_miss_pct=(round(100*sum(ms > 1000/settings["target_fps"] + .001
                                            for ms in raw)/len(raw), 2) if raw else None),
        meet_pct=(round(100*sum(x>=settings["target_fps"]*.95 for x in fps)/len(fps),2)
                  if fps and not summary["ios_screen"] else None),
        slow_count=sum(v>=settings["slow_frame_ms"] for v in raw) if raw else None,
        jank_total=sum(column("jank")) if column("jank") else None,
        big_jank_total=sum(column("big_jank")) if column("big_jank") else None,
        frame_max_ms=max(raw) if raw else None,
        frame_mean_ms=avg(raw), gpu_pct=avg(column("gpu_pct")), app_cpu_pct=avg(column("app_cpu_pct")),
        app_mem_max=max(column("app_mem_mb"),default=None), brightness_pct=avg(column("brightness_pct")),
        app_cpu_basis="single_core" if summary["ios_screen"] else "all_cores",
        mem_mb=avg(column("mem_mb")), mem_total_mb=avg(column("mem_total_mb")),
        app_rss_mb=avg(column("app_rss_mb")), app_rss_max=max(column("app_rss_mb"), default=None),
        rx_kbs=avg(column("rx_kbs")), tx_kbs=avg(column("tx_kbs")),
        ios_free_mb=avg(column("ios_free_mb")), ios_free_min=min(column("ios_free_mb"), default=None),
        ios_footprint_mb=avg(column("ios_footprint_mb")),
        ios_footprint_max=max(column("ios_footprint_mb"), default=None),
        ios_app_rx_kbs=avg(column("ios_app_rx_kbs")), ios_app_tx_kbs=avg(column("ios_app_tx_kbs")),
        gpu_renderer_pct=avg(column("gpu_renderer_pct")), gpu_tiler_pct=avg(column("gpu_tiler_pct")),
        ios_read_kbs=avg(column("ios_read_kbs")), ios_write_kbs=avg(column("ios_write_kbs")),
        ios_app_rx_pps=avg(column("ios_app_rx_pps")), ios_app_tx_pps=avg(column("ios_app_tx_pps")),
        power_samples=sum(numeric(p.get("power_w")) for p in active),
        cached_pss=sum(bool(p.get("app_mem_cached")) for p in active))
    drops = comparable = 0
    for a,b in zip(selected,selected[1:]):
        dt = b["t"] - a["t"]
        if (b.get("break_before") or b.get("splice_before") or frame_gap(a) or frame_gap(b)
                or not 0 < dt <= max(3, interval*2.5) or not a.get("is_foreground") or not b.get("is_foreground")
                or a.get("foreground")!=b.get("foreground") or a.get("sf_layer")!=b.get("sf_layer")
                or not all(numeric(p.get("fps")) for p in (a,b))):
            continue
        comparable += 1
        if a["fps"]-b["fps"] > 8:
            drops += 1
    summary["drops"] = drops if comparable else None
    return summary


def _events(selected, settings, interval):
    events, current = [], {}
    prev = None
    for p in selected:
        if prev and (p.get("break_before") or p["t"]-prev["t"]>max(3,interval*2.5) or p.get("foreground")!=prev.get("foreground")):
            current = {}
        # Simulated points contribute to the displayed curve, never to device alerts.
        notes = [] if p.get("simulated") else violations(p,settings)+list(p.get("alerts") or [])
        current = {key:v for key,v in current.items() if key in notes}
        for note in notes:
            if note not in current:
                current[note] = dict(name=note,start=p["t"],end=p["t"],count=0)
                events.append(current[note])
            current[note]["count"]+=1
            current[note]["end"]=p["t"]
        prev = p
    return events
