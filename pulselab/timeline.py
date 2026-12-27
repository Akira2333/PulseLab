"""Replay non-destructive time edits. Coordinates in a command refer to its input view.

The journal stores random seeds, never generated samples. Keep this module independent
of storage and processors: replaying an imported project must not run plugin code.
"""

import bisect
import math
import random
from collections import Counter

from .analysis import battery_power, bounded, numeric


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _draw(values, count, rng):
    """Match the donors' mean and population variance inside their observed range.

    For a fixed mean, finite output length can make the variance unattainable.
    The maximum is attained by using the endpoints plus at most one interior value.
    Prioritize the mean in that case (including a one-point replacement).
    """
    if not values:
        return [None] * count
    lo, hi = min(values), max(values)
    if lo == hi:
        return [lo] * count
    scale = hi - lo
    mean = math.fsum((x - lo) / scale for x in values) / len(values)
    if count == 1:
        return [lo + scale * mean]
    target = count * math.fsum(((x - lo) / scale - mean)**2 for x in values) / len(values)
    # Center a random vector then scale it to the desired norm or first bound.
    z = [rng.gauss(0, 1) for _ in range(count)]
    offset = math.fsum(z) / count
    z = [v - offset for v in z]
    norm = math.fsum(v*v for v in z)
    if not norm or not 0 < mean < 1:
        return [lo + scale * mean] * count
    desired = math.sqrt(target / norm)
    factor = min(desired, mean / -min(z), (1 - mean) / max(z))
    result = [mean + factor*v for v in z]
    if factor < desired:
        # The boundary truncated variance. Move towards the maximum-variance
        # vector in the same rank order. Both vectors have exactly the same sum.
        mass = count * mean
        delta = [0.] * count
        for rank, i in enumerate(sorted(range(count), key=result.__getitem__, reverse=True)):
            delta[i] = min(1., max(0., mass - rank)) - result[i]
        a = math.fsum(d*d for d in delta)
        b = math.fsum((x - mean)*d for x,d in zip(result, delta))
        gap = max(0., target - norm * factor**2)
        divisor = b + math.sqrt(b*b + a*gap)
        step = min(1., gap / divisor) if divisor > 0 else 1.
        result = [x + step*d for x,d in zip(result, delta)]
    return [min(hi, max(lo, lo + v*scale)) for v in result]


# These fields describe real events, measurement quality, data sources or derived
# values. A synthetic FPS must not manufacture evidence for a frame audit.
_OMIT = {
    "sample_latency_ms", "sf_elapsed_s",
    "quality_stamp_s","quality_uncertainty_s","quality_error",
    "seq", "t", "break_before", "splice_before", "simulated", "error", "processor_errors",
    "foreground", "is_foreground", "link", "traffic_source", "warnings", "alerts",
    "sf_layer", "sf_suspect", "sf_frames", "sf_note", "frame_intervals_ms", "frame_ms",
    "frame_p95_ms", "frame_p99_ms", "frame_max_ms", "jank", "big_jank", "low_1_fps",
    "optical_delta", "optical_fps", "optical_status", "optical_threshold", "camera_fps",
    "camera_stable", "app_mem_age_s", "app_mem_cached", "sensor_stale", "sensor_age_ms",
    "sensor_age_s", "sensor_elapsed_ms", "thermal_status",
    "charging", "battery_status", "plugged", "battery_simulated", "current_raw_ma",
    "current_inverted", "current_source", "capacity_source", "current_ma", "power_w",
    "frames_per_j", "mj_per_frame",
}
_ARRAYS = {"cpu_cores_pct", "cpu_cores_mhz", "cpu_limits_mhz"}
_LIMITS = {
    "fps": (0, 1000), "gfx_fps": (0, 1000), "voltage_mv": (2000, 10000),
    "current_ma": (-30000, 30000), "avg_current_ma": (-30000, 30000),
    "battery_c": (-40, 120), "cpu_c": (-40, 160), "gpu_c": (-40, 160),
    "capacity_mah": (100, 100000), "app_threads": (0, 1000000),
}


def _limits(key):
    if key in _LIMITS:
        return _LIMITS[key]
    if key.endswith("_pct"):
        return 0, 100
    if key.endswith("_mhz"):
        return 0, 10000
    if key.endswith(("_hz", "_mb", "_kbs", "_mah", "_wh", "_lux")):
        return 0, 1e15
    return -1e15, 1e15


def _pair_limits(rows, smaller, larger):
    """Pair related columns by rank if independent draws violated a hard limit."""
    if smaller not in rows[0] or larger not in rows[0]:
        return
    pairs = [p for p in rows if numeric(p[smaller]) and numeric(p[larger])]
    if any(p[smaller] > p[larger] for p in pairs):
        values = sorted(p[smaller] for p in pairs)
        for p, x in zip(sorted(pairs, key=lambda p: p[larger]), values):
            p[smaller] = min(x, p[larger])


def _synthesize(kept, selected, seed):
    # Only coordinates and the splice boundary can survive from the selection.
    donors = [p for p in kept if not p.get("simulated") and not p.get("error")
              and not p.get("battery_simulated")]
    _require(donors, "至少保留一个有效的非模拟采样点")
    n = len(selected)
    rng = random.Random(seed)
    context = Counter((p.get("foreground"), p.get("is_foreground") is True)
                      for p in donors).most_common(1)[0][0]
    keys = set().union(*(p.keys() for p in donors))
    widths = {key: max((len(p.get(key) or ()) for p in donors), default=0)
              for key in _ARRAYS.intersection(keys)}
    # Prevent a single very wide observation from expanding across the entire
    # timeline on project import. The project parser also caps total elements.
    _require((sum(widths.values()) + len(keys)) * (len(donors) + n) <= 16000000,
             "模拟补齐的字段或逐核数据过多，请缩短会话")
    result = []
    for old in selected:
        p = dict(t=old["t"], simulated=True, link="模拟", foreground=context[0],
                 is_foreground=context[1], alerts=[], warnings=[])
        if "seq" in old:
            p["seq"] = old["seq"]
        if old.get("splice_before"):
            p["splice_before"] = True
        result.append(p)

    def column(field, source, index=None):
        lo, hi = _limits(field)
        values = [v for v in source if bounded(v, lo, hi)]
        for p, value in zip(result, _draw(values, n, rng)):
            if index is not None:
                p[field].append(value)
            else:
                p[field] = round(value) if field == "app_threads" and value is not None else value

    for key in sorted(keys - _OMIT):
        if key in widths:
            arrays = [p.get(key) or () for p in donors]
            for p in result:
                p[key] = []
            for index in range(widths[key]):
                column(key, (arr[index] for arr in arrays if index < len(arr)), index)
        else:
            column(key, (p.get(key) for p in donors))

    _pair_limits(result, "app_cpu_pct", "cpu_pct")
    _pair_limits(result, "mem_mb", "mem_total_mb")
    _pair_limits(result, "app_mem_mb", "mem_mb")
    _pair_limits(result, "charge_mah", "capacity_mah")
    for p in result:
        cores = p.get("cpu_cores_mhz", ())
        for i, (freq, limit) in enumerate(zip(cores, p.get("cpu_limits_mhz", ()))):
            if numeric(freq) and numeric(limit):
                cores[i] = min(freq, limit)

    # Preserve the monitored power distribution. Current is dependent on this
    # value and voltage, so drawing all three independently would be inconsistent.
    powers = [battery_power(p) for p in donors]
    powers = [w for w in powers if w is not None and w > 0]
    if not powers:
        column("current_ma", (p.get("current_ma") for p in donors))
    for p, watts in zip(result, _draw(powers, n, rng)):
        if watts is not None:
            volts = p["voltage_mv"]
            # Extreme voltage/power pairs may violate the current measurement range.
            p["voltage_mv"] = volts = min(watts * 1e6 / .01, max(volts, watts * 1e6 / 30000))
            p.update(charging=False, plugged=False, battery_status=3, current_source="模拟",
                     current_ma=min(-.01, max(-30000., -watts * 1e6 / volts)))
        else:
            p.update(charging=None, plugged=None, battery_status=None)
        p["power_w"] = power = battery_power(p)
        fps = p.get("fps")
        p["frame_ms"] = round(1000 / fps, 3) if numeric(fps) and fps >= .0001 else None
        usable = p["is_foreground"] and numeric(fps) and power and power > 0
        p["frames_per_j"] = round(fps / power, 3) if usable else None
        p["mj_per_frame"] = round(1000 * power / fps, 3) if usable and fps >= .0001 else None
        for key in ("frame_intervals_ms", "frame_p95_ms", "frame_p99_ms", "frame_max_ms",
                    "low_1_fps", "jank", "big_jank", "sf_frames", "optical_fps", "camera_fps"):
            if key in keys:
                p[key] = None
    return result


class _Seam:
    """Piecewise map for a splice, including annotations between two samples."""

    def __init__(self, stamps, i, j, start, end, interval):
        self.start = start
        self.end = end
        # Default samples are millisecond timestamps. Normalize shifted decimals
        # so a display endpoint of 4.8 is still selected by the closed [2, 4.8].
        # Retain finer timestamps when nanosecond rounding could merge neighbors.
        self.snap = all(stamps[k] - stamps[k-1] >= 2e-9
                        for k in range(max(1, i), len(stamps)))
        self.left = stamps[i-1] if i else 0.
        self.right = stamps[j]
        if not i:
            # Preserve the acquisition offset of the very first sample.
            self.target = stamps[0]
        elif self.clean(self.left + interval) < self.right:
            self.target = self.left + interval
        else:
            # A sub-period burst should still shorten the view. Unrelated jitter
            # elsewhere in the session must never shrink a normal splice.
            step = min(stamps[k] - stamps[k-1] for k in range(i, j+1))
            self.target = self.left + step
        if self.snap and i:
            self.target = self.clean(self.target)
        _require((not i or self.target > self.left) and self.target < self.right,
                 "时间精度不足，无法拼接")
        remaining = start - self.left + self.right - end
        self.ratio = (self.target - self.left) / remaining
        self.pivot = self.left + (start - self.left) * self.ratio

    def clean(self, t):
        return round(t, 9) if self.snap else t

    def shift(self, t):
        # Add the relative offset to the new anchor, avoiding cancellation near 0.
        return self.target if t == self.right else self.clean(self.target + (t - self.right))

    def forward(self, t):
        if t < self.left:
            return t
        if t >= self.right:
            return self.shift(t)
        if t < self.start:
            return self.clean(self.left + (t - self.left) * self.ratio)
        if t > self.end:
            return self.clean(self.target - (self.right - t) * self.ratio)
        return None

    def inverse(self, t):
        if t >= self.target:
            return self.right if t == self.target else self.clean(self.right + (t - self.target))
        if t < self.left:
            return t
        if t < self.pivot:
            return self.left + (t - self.left) / self.ratio
        raw = self.right - (self.target - t) / self.ratio
        # The closed deleted interval has no inverse. Use its first surviving
        # neighbor for an annotation placed exactly on the new seam.
        if raw <= self.end:
            return min(self.right, self.end + max(1e-9 if self.snap else 1e-12, 3e-16 * self.end))
        return raw


def _merge(ranges, start, end):
    merged = []
    for a, b in sorted(ranges + [(start, end)]):
        if not merged or a > merged[-1][1]:
            merged.append((a, b))
        else:
            merged[-1] = merged[-1][0], max(merged[-1][1], b)
    return merged


def _move_cuts(cuts, seam):
    """Legacy cuts remain breaks unless removed by the new splice."""
    moved = []
    for a, b in cuts:
        if a >= seam.start and b <= seam.end:
            continue
        x, y = seam.forward(a), seam.forward(b)
        moved.append((seam.pivot if x is None else x, seam.pivot if y is None else y))
    return moved


def _replay(points, marks, history, cursor, interval, mapping=False):
    _require(type(history) is list and len(history) <= 1024, "编辑历史超出限制")
    _require(type(cursor) is int and 0 <= cursor <= len(history), "撤销位置无效")
    _require(numeric(interval) and interval > 0, "采样周期无效")
    original = [dict(t=p["t"], raw=p["t"]) for p in points] if mapping else list(points)
    source_marks = list(marks)
    stamps = [p["t"] for p in original]
    _require(all(bounded(t, 0, 1e9) and (not k or t > stamps[k-1])
                 for k, t in enumerate(stamps)), "时间序列无效")
    original_end = stamps[-1] if stamps else 0
    edited, notes = original, source_marks
    axis_end = original_end
    cuts, seams = [], []
    splices = fills = 0
    for index, action in enumerate(history[:cursor]):
        if action == {"action": "restore"}:
            _require(cuts or splices or fills, "没有可恢复的区间")
            edited, notes = original, source_marks
            stamps = [p["t"] for p in original]
            axis_end = original_end
            cuts, seams = [], []
            splices = fills = 0
            continue

        _require(type(action) is dict and action.get("action") == "exclude", "区间操作格式无效")
        mode = action.get("mode")
        allowed = {"action", "start", "end"}
        if "mode" in action:
            _require(mode in ("splice", "simulate"), "请选择拼接或模拟补齐")
            allowed.add("mode")
        if mode == "simulate" and "seed" in action:
            allowed.add("seed")
        _require(set(action) == allowed, "区间操作含未知字段或缺少字段")
        start, end = action["start"], action["end"]
        _require(stamps and bounded(start, 0, axis_end) and bounded(end, start, axis_end),
                 "编辑区间超出采集范围")
        i = bisect.bisect_left(stamps, start)
        j = bisect.bisect_right(stamps, end)
        _require(j-i < len(edited), "至少保留一个采样点")
        if mode:
            _require(i < j, "选区内没有采样点")
        else:
            # Original v1 exclusions can lie strictly between two samples. They
            # retain the raw time axis and block integration across that gap.
            _require(end >= original[0]["t"], "排除区间超出采集范围")
            merged = _merge(cuts, start, end)
            _require(merged != cuts, "区间已排除")
            cuts = merged

        if mode == "simulate":
            seed = action.get("seed", index+1)
            _require(type(seed) is int and 1 <= seed <= 2**31-1, "模拟种子无效")
            if not mapping:
                replacement = _synthesize(edited[:i] + edited[j:], edited[i:j], seed)
                edited = edited[:i] + replacement + edited[j:]
            fills += 1
            continue

        if mode == "splice":
            if j == len(edited):
                axis_end = stamps[i-1]
                edited = edited[:i]
                notes = [m for m in notes if m["t"] <= axis_end]
                cuts = [(a, min(b, axis_end)) for a,b in cuts if a <= axis_end]
            else:
                seam = _Seam(stamps, i, j, start, end, interval)
                edited = edited[:i] + [dict(p, t=seam.shift(p["t"])) for p in edited[j:]]
                edited[i]["splice_before"] = True
                axis_end = edited[-1]["t"]
                notes = [dict(m, t=t) for m in notes if (t := seam.forward(m["t"])) is not None]
                cuts = _move_cuts(cuts, seam)
                seams.append(seam)
            splices += 1
        else:
            edited = edited[:i] + edited[j:]
            notes = [m for m in notes if not start <= m["t"] <= end]
        stamps = [p["t"] for p in edited]

    if cuts:
        # A legacy interval between samples must break time-weighted integration,
        # even when a later edit replaces the point immediately after the cut.
        edited = list(edited)
        for _, end in cuts:
            k = bisect.bisect_right(stamps, end)
            if k < len(edited):
                edited[k] = dict(edited[k], break_before=True)
    simulated = sum(p.get("simulated") is True for p in edited)
    return dict(points=edited, marks=notes, exclusions=[dict(start=a, end=b) for a,b in cuts],
                display_end=axis_end, splice_count=splices, simulate_count=fills,
                simulated_samples=simulated, has_simulated=bool(simulated)), seams


def replay(points, marks, history, cursor, interval=1):
    """Materialize the requested prefix without changing the inputs or renumbering seq."""
    return _replay(points, marks, history, cursor, interval)[0]


def raw_time(t, history, cursor, points, interval=1):
    """Convert the time of a new display annotation back to its raw storage coordinate."""
    view, seams = _replay(points, [], history, cursor, interval, mapping=True)
    _require(view["points"] and bounded(t, 0, view["display_end"]), "场景标记时间超出范围")
    _require(not any(c["start"] <= t <= c["end"] for c in view["exclusions"]),
             "无法在已排除的区间打标")
    for p in view["points"]:
        if p["t"] == t:
            return p["raw"]
    for seam in reversed(seams):
        t = seam.inverse(t)
    return t
