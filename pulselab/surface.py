"""SurfaceFlinger focus, layer selection and presentation history."""
import math
import re
import statistics

from .adb import check_package


def focus_window(text):
    """Return the foreground package and canonical Activity when reported."""
    for label in ("mCurrentFocus=", "mFocusedApp="):
        for line in text.splitlines():
            if label in line:
                match = re.search(r"\s([A-Za-z][A-Za-z0-9_.]*)/([\w.$]*)", line)
                if not match:
                    return None, None  # e.g., status bar or lockscreen
                try:
                    package = check_package(match[1])
                except ValueError:
                    return None, None
                component = package + match[2] if match[2].startswith(".") else match[2]
                return package, component or None
    return None, None


def parse_focus(text):
    return focus_window(text)[0]


def _ranked_layers(layers, package, exclude, component):
    if not package:
        return []
    match = re.compile(r"(?<![\w.])" + re.escape(package) + r"(?![\w.])")
    activity = None
    if component:
        aliases = [component]
        if component.startswith(package + "."):
            aliases.append(component[len(package):])
        activity = re.compile("/(?:" + "|".join(map(re.escape, aliases)) + r")(?![\w.$])")
    candidates = []
    for line in layers.splitlines():
        name = line.strip()
        # Android 17's list decorates the exact layer name with graph metadata.
        # --latency still needs the undecorated name INCLUDING the unique #id.
        wrapped = re.fullmatch(r"RequestedLayerState\{(.+#\d+)(?:\s+[^}]*)?\}", name)
        if wrapped:
            name = wrapped[1]
        if name in exclude or len(name) > 512 or not name.isprintable() or not match.search(name):
            continue
        if re.search(r"ActivityRecord|InputSink|Splash Screen|Snapshot|Background for|Dim Layer",
                     name, re.I):
            continue
        focused = bool(activity and activity.search(name))
        score = (4 * ("SurfaceView" in name) + 2 * ("BLAST" in name)
                 + 3 * name.startswith("VRI-") + ("/" in name) - 6 * ("Container" in name))
        candidates.append((focused, score, len(candidates), name))
    return sorted(candidates, reverse=True)


def select_layer(layers, package, exclude=(), component=None):
    ranked = _ranked_layers(layers, package, exclude, component)
    return ranked[0][-1] if ranked else None


class Frames:
    """Consume only fresh SF actual-present timestamps. Never reset a device's counters."""

    def __init__(self):
        self.last = None
        self.stationary = 0
        self.clock = None

    def sample(self, text, clock=None):
        values = dict(fps=None, refresh_hz=None, sf_refresh_hz=None, frame_ms=None,
                      frame_p95_ms=None, frame_p99_ms=None,
                      frame_max_ms=None, jank=None, big_jank=None, sf_suspect=False,
                      sf_note="无有效呈现时间戳", sf_frames=None, frame_intervals_ms=None)
        lines = text.strip().splitlines()
        if not lines or not re.fullmatch(r"[0-9]{1,19}", lines[0].strip()):
            self.last = None
            self.stationary = 0
            self.clock = None
            return values
        period = int(lines[0])
        if 1000000 <= period <= 1000000000:
            values["sf_refresh_hz"] = values["refresh_hz"] = round(1e9 / period, 2)
        stamps = []
        for line in lines[1:]:
            fields = line.split()
            if len(fields) == 3 and re.fullmatch(r"[0-9]{1,19}", fields[1]) and 0 < int(fields[1]) < 2**63 - 1:
                stamps.append(int(fields[1]))
        prev = self.last
        last_clock, self.clock = self.clock, clock
        self.last = max(stamps, default=None)
        if self.last is None:
            self.stationary = 0
            return values
        if prev is None or self.last < prev:
            self.stationary = 0
            values["sf_note"] = "呈现时间基线已建立" if prev is None else "时间轴回退，重建基线"
            values["sf_suspect"] = prev is not None
            return values
        if clock is not None and last_clock is not None and clock > last_clock:
            values["sf_elapsed_s"] = round(clock - last_clock, 6)
        fresh = [x for x in stamps if x > prev]
        if not fresh:
            self.stationary += 1
            values.update(fps=0.0, sf_frames=0, sf_note="没有新呈现记录", frame_intervals_ms=[])
            return values
        resuming = self.stationary > 0
        self.stationary = 0
        issues = []
        if any(a >= b for a, b in zip(fresh, fresh[1:])):
            issues.append("相同或逆序的呈现时间")
        times = sorted(set(fresh))
        values["sf_frames"] = len(times)
        elapsed = values.get("sf_elapsed_s")
        # OEMs can publish delayed frames in batches. The fresh frames alone
        # cannot span substantially more time than this polling window.
        if elapsed and (times[-1] - times[0]) / 1e9 > elapsed + max(.15, .15 * elapsed):
            issues.append("呈现记录不连续，新增帧跨度超过采样窗口")
        overflow = prev not in stamps
        # A zero-frame poll already accounted for the idle period. Only intervals
        # between new presentations are suitable for frame-time statistics.
        if not overflow and not resuming:
            times.insert(0, prev)
        if len(times) < 2:
            if overflow:
                values["sf_note"] = "环形记录缺失，呈现记录不连续"
            else:
                values.update(sf_note="静止后仅一帧，等待新间隔", frame_intervals_ms=[])
                if values.get("sf_elapsed_s"):
                    values["fps"] = round(1 / values["sf_elapsed_s"], 2)
            return values
        intervals = [(b - a) / 1e6 for a, b in zip(times, times[1:])]
        mean = statistics.mean(intervals)
        fps = 1000 / mean
        hz = values["refresh_hz"]
        if hz and len(intervals) >= 12 and fps > hz * 1.15:
            issues.append("呈现率高于报告刷新率 15%")
        values["sf_suspect"] = bool(issues)
        if overflow:
            issues.append("环形记录缺失，仅统计可见区间")
        threshold = max(33.33, 2 * statistics.median(intervals))
        ordered = sorted(intervals)
        values.update(fps=round(fps, 2), frame_ms=round(mean, 3),
                      frame_intervals_ms=[round(v, 6) for v in intervals],
                      frame_p95_ms=round(ordered[math.ceil(len(intervals) * 0.95) - 1], 3),
                      frame_p99_ms=round(ordered[math.ceil(len(intervals) * 0.99) - 1], 3),
                      frame_max_ms=round(ordered[-1], 3),
                      jank=sum(t > threshold for t in intervals),
                      big_jank=sum(t > max(100, 2 * threshold) for t in intervals),
                      sf_note="，".join(issues))
        return values


class LayerTracker:
    """Select one presentation stream and verify stale same-Activity alternatives."""

    def __init__(self):
        self.layer = self.component = None
        self.frames = Frames()
        self.next_scan = 0
        self.excluded = set()
        self.alternates = []
        self.candidate = None
        self.probe = Frames()

    def scan_due(self, now):
        return not self.layer or now >= self.next_scan

    def _select(self, layers, package, now):
        available = _ranked_layers(layers, package, (), self.component)
        # A transiently empty buffer must not send us to a background Activity.
        if available and available[0][0]:
            available = [row for row in available if row[0]]
        ranked = [row for row in available if row[-1] not in self.excluded]
        if not ranked and self.excluded:
            self.excluded.clear()
            ranked = available
        # Avoid flipping back to the last listed sibling after verifying a live one.
        tied = [row[-1] for row in ranked if row[:2] == ranked[0][:2]]
        layer = self.layer if self.layer in tied else next(iter(tied), None)
        self.alternates = [name for name in tied if name != layer]
        if self.candidate not in self.alternates:
            self.candidate = None
        self.next_scan = now + 5
        if layer != self.layer:
            self.layer = layer
            self.frames = Frames()
            self.candidate = None
            return True
        return False

    def _check_alternate(self, parts):
        if self.frames.stationary < 2 or not self.alternates:
            self.candidate = None
            return None
        if self.candidate:
            old = self.probe.last
            self.probe.sample(parts.get("alternate", ""))
            if old and self.probe.last and self.probe.last > max(old, self.frames.last):
                self.layer = self.candidate
                self.candidate = None
                self.next_scan = 0
                # Establish a new clock baseline. The other layer was read later
                # and must not inherit any counts or timing from the old layer.
                self.frames = Frames()
                return self.frames.sample(parts["alternate"])
            if not old and self.probe.last:
                return None
        self.candidate = self.alternates.pop(0)
        self.alternates.append(self.candidate)
        self.probe = Frames()
        return None

    def sample(self, parts, package, component, now):
        self.component = component
        if self.scan_due(now) and "layers" in parts:
            if self._select(parts["layers"], package, now):
                parts.pop("sf", None)
        clock = parts.get("sfclock", "").strip()
        clock = float(clock) if re.fullmatch(r"\d{1,12}(?:\.\d+)?", clock) else None
        values = self.frames.sample(parts.get("sf", ""), clock)
        if not self.layer:
            values["sf_note"] = "未找到目标图层"
        elif "sf" not in parts:
            values["sf_note"] = "已选择目标图层"
        elif self.frames.last is None:
            self.excluded.add(self.layer)
            self.next_scan = 0
        else:
            values = self._check_alternate(parts) or values
        return dict(values, sf_layer=self.layer)
