"""Window-aligned presentation counts, energy and sampling diagnostics."""
import math
import statistics

from .ios_energy import transport


def numeric(x):
    return type(x) in (float, int) and math.isfinite(x)


def bounded(x, lo, hi):
    return numeric(x) and lo <= x <= hi


def battery_power(p):
    if p.get("ios_sample") == 1 and (transport(p) != "wifi" or p.get("plugged") is not False):
        return None
    if p.get("battery_simulated") or p.get("plugged") or p.get("battery_status") == 2:
        return None
    current, voltage = p.get("current_ma"), p.get("voltage_mv")
    if p.get("charging") is False and bounded(current, -30000, -.01) and bounded(voltage, 2000, 10000):
        return round(-current * voltage / 1e6, 5)
    return None


def frame_gap(point):
    note = point.get("sf_note") or ""
    return "缺失" in note or "不连续" in note


def _eligible(point):
    return point.get("is_foreground") is True and not (
        point.get("error") or point.get("simulated") or point.get("battery_simulated")
    )


def _window_frames(point, seconds):
    """A new SF count belongs to the entire interval ending at this sample."""
    if frame_gap(point) or point.get("sf_suspect"):
        return None, None
    count = point.get("sf_frames")
    if type(count) is int and 0 <= count <= 2048:
        return count, "counted"
    # Legacy, non-SF producers supplied only a rate. Do not substitute a rate
    # for an explicit null count, a missing ring, or an uninitialized baseline.
    rate = point.get("fps")
    if "sf_frames" not in point and bounded(rate, 0, 1000) and rate > 0:
        return rate * seconds, "estimated"
    return None, None


class FrameWindows:
    """Observed FPS polls. A zero is real, a missing or synthesized rate is not."""
    def __init__(self, interval, settings):
        self.interval = interval
        self.target = settings.get("target_fps", 60)
        self.floor = settings.get("fps_floor", min(50, self.target))
        self.values = []
        self.low_count = 0
        self.previous = None
        self.streak = self.longest = self.total = 0.

    def add(self, point):
        rate = point.get("fps")
        if (not _eligible(point) or point.get("sf_suspect") or frame_gap(point)
                or not bounded(rate, 0, 500 if point.get("ios_sample") else 1000)):
            self.previous = None
            return
        self.values.append(rate)
        if rate >= self.floor:
            self.previous = None
            return
        self.low_count += 1
        previous, self.previous = self.previous, point
        dt = point["t"] - previous["t"] if previous else 0
        # Require two actual neighboring low observations. The time before the
        # first sample and after the last is unknown. Never bridge a missed poll.
        if (not 0 < dt < 1.5 * self.interval or point.get("break_before")
                or point.get("splice_before") or previous.get("foreground") != point.get("foreground")
                or previous.get("sf_layer") != point.get("sf_layer")
                or point.get("seq") is not None and previous.get("seq") is not None
                and point["seq"] != previous["seq"] + 1):
            self.streak = 0.
            return
        self.streak += dt
        self.total += dt
        self.longest = max(self.longest, self.streak)

    def result(self):
        values = sorted(self.values)
        n = len(values)
        low = statistics.mean(values[:(n + 99)//100]) if n >= 100 else None
        median = statistics.median(values) if n else None
        mean = statistics.mean(values) if n else None
        std = statistics.pstdev(values) if n else None
        return dict(
            sample_fps_count=n, fps_floor=self.floor, target_fps=self.target,
            sample_low_1_fps=round(low, 3) if low is not None else None,
            sample_low_count=self.low_count if n else None,
            sample_meet_pct=round(100*sum(x >= self.target*.95 for x in values)/n, 2) if n else None,
            low_streak_s=round(self.longest, 3) if n else None,
            low_total_s=round(self.total, 3) if n else None,
            fps_median=round(median, 3) if n else None,
            fps_stability_pct=(round(100*sum(median*.8 <= x <= median*1.2 for x in values)/n, 2)
                               if n else None),
            fps_std=round(std, 3) if n else None,
            fps_cv_pct=round(100*std/mean, 2) if mean else None,
        )


class SamplingStats:
    """Streaming stats also used by the cached run list and old DB reader."""

    def __init__(self, interval, settings=None):
        self.windows = FrameWindows(interval, settings or {})
        self.interval = interval
        self.previous = None
        self.latencies = []
        self.received = self.missing = self.gaps = 0
        self.frame_count = self.frame_seconds = 0
        self.energy_frames = self.energy_seconds = self.joules = 0
        self.methods = set()

    def _quality(self, previous, point):
        if point.get("error"):
            self.missing += 1
        else:
            self.received += 1
        if _eligible(point) and frame_gap(point):
            self.gaps += 1
        latency = point.get("sample_latency_ms")
        if bounded(latency, 0, 3600000):
            self.latencies.append(latency)
        if previous and self.interval > 0:
            elapsed = point["t"] - previous["t"]
            # Session timestamps are recorded on completion. Derive start-to-start
            # cadence when latency is available to avoid counting a long poll twice.
            preceding = previous.get("sample_latency_ms")
            if bounded(latency, 0, 3600000) and bounded(preceding, 0, 3600000):
                elapsed += (preceding - latency) / 1000
            self.missing += max(0, math.floor(elapsed / self.interval + .5) - 1)

    def add(self, point):
        self.windows.add(point)
        before = self.previous
        if point.get("simulated"):
            self.previous = None
            return
        cut = point.get("break_before") or point.get("splice_before")
        if cut:
            before = None
        self._quality(before, point)
        self.previous = point
        if cut or not _eligible(point) or point.get("ios_sample") == 1:
            return
        if before and (not _eligible(before) or before.get("foreground") != point.get("foreground")
                       or before.get("sf_layer") != point.get("sf_layer")):
            return
        dt = point["t"] - before["t"] if before else self.interval
        maximum = max(3, self.interval * 2.5)
        if not 0 < dt <= maximum:
            return
        frames, method = _window_frames(point, dt)
        if method is None:
            return
        if method == "counted":
            # The next frame window begins at the previous SF query. Long PSS
            # reads or ADB transfers after that query can skew host timestamps.
            dt = point.get("sf_elapsed_s", dt)
            if not bounded(dt, .001, maximum):
                return
            self.frame_count += frames
            self.frame_seconds += dt
        # An initial rate can describe a window, but power requires two
        # observed endpoints. Never interpolate across gaps or edit seams.
        if before is None:
            return
        first, last = battery_power(before), battery_power(point)
        if first is None or last is None:
            return
        self.joules += dt * (first + last) / 2
        self.energy_seconds += dt
        self.energy_frames += frames
        self.methods.add(method)

    def result(self):
        expected = self.received + self.missing
        method = None
        if self.energy_frames:
            method = next(iter(self.methods)) if len(self.methods) == 1 else "mixed"
        self.latencies.sort()
        p95 = self.latencies[math.ceil(len(self.latencies) * .95) - 1] if self.latencies else None
        return dict(
            **self.windows.result(),
            sample_expected=expected,
            sample_coverage=round(100 * self.received / expected, 2) if expected else None,
            sample_missing=self.missing,
            latency_p95_ms=p95,
            sf_gaps=self.gaps,
            energy_method=method,
            energy_frames=round(self.energy_frames, 3) if method else None,
            energy_seconds=round(self.energy_seconds, 3) if method else None,
            mj_per_frame=round(1000 * self.joules / self.energy_frames, 3) if method else None,
        )
