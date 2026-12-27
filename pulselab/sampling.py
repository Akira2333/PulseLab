"""Window-aligned presentation counts, energy and sampling diagnostics."""
import math

from .ios_energy import transport


def numeric(x):
    return type(x) in (float, int) and math.isfinite(x)


def bounded(x, lo, hi):
    return numeric(x) and lo <= x <= hi


def battery_power(p):
    if p.get("ios_sample") == 1 and (transport(p) == "usb" or p.get("plugged") is not False):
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


class SamplingStats:
    """Streaming stats also used by the cached run list and old DB reader."""

    def __init__(self, interval):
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
            sample_coverage=round(100 * self.received / expected, 2) if expected else None,
            sample_missing=self.missing,
            latency_p95_ms=p95,
            sf_gaps=self.gaps,
            energy_method=method,
            energy_frames=round(self.energy_frames, 3) if method else None,
            energy_seconds=round(self.energy_seconds, 3) if method else None,
            mj_per_frame=round(1000 * self.joules / self.energy_frames, 3) if method else None,
        )
