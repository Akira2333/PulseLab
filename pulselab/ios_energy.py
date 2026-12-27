"""iOS whole-screen sampling. Device power-source changes run on a slower clock than FPS."""
import math
import re


# A sustained absence of updates is missing evidence, never a license to extrapolate.
MAX_UPDATE_GAP = 65.0
LINKS = {"usb": "iOS USB", "wifi": "iOS Wi-Fi"}
_TRANSPORTS = {name: key for key, name in LINKS.items()}


RESOURCE_LIMITS = {
    "cpu_pct": 100, "gpu_pct": 100, "gpu_renderer_pct": 100, "gpu_tiler_pct": 100,
    "mem_mb": 1e6, "mem_total_mb": 1e6,
    "ios_free_mb": 1e6, "rx_kbs": 1e8, "tx_kbs": 1e8,
}
TARGET_LIMITS = {"app_cpu_pct": 6400, "ios_footprint_mb": 1e6, "app_rss_mb": 1e6,
                 "ios_app_rx_kbs": 1e8, "ios_app_tx_kbs": 1e8,
                 "ios_read_kbs": 1e8, "ios_write_kbs": 1e8,
                 "ios_app_rx_pps": 1e8, "ios_app_tx_pps": 1e8}


ALL_RESOURCE_LIMITS = RESOURCE_LIMITS | TARGET_LIMITS


def valid_bundle_id(value):
    """An optional Apple target. Its process metrics do not scope screen FPS."""
    return isinstance(value, str) and len(value) <= 255 and (
        not value or re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*", value) is not None)


def transport(point):
    """Translate a known device source without copying arbitrary wire strings to reports."""
    return _TRANSPORTS.get(point.get("link"))


def scope_fields(ios, connection=None):
    return dict(ios_screen=ios, ios_transport=connection if ios else None,
                fps_scope="screen" if ios else "foreground")


def within(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum and math.isfinite(value)


def coherent(source_dt, host_dt):
    """Bound network jitter and reject clock resets, sleeps and stale battery snapshots."""
    return (0 < host_dt <= MAX_UPDATE_GAP and 0 < source_dt <= MAX_UPDATE_GAP
            and abs(source_dt - host_dt) <= max(2.5, source_dt * .2))


class IOSPower:
    """Integrate only neighboring device updates, never repeated host polls or generated points."""

    def __init__(self):
        self.seen = False
        self.transport = None
        self.seconds = self.wh = 0.
        self.previous = None
        self.anchor = None

    def add(self, p):
        if p.get("ios_sample") != 1:
            self.previous = self.anchor = None
            return
        connection = transport(p)
        if not self.seen:
            self.transport = connection
        elif self.transport != connection:
            self.transport = None
        self.seen = True
        t, epoch = p.get("t"), p.get("ios_power_epoch")
        if (connection != "wifi" or not within(t, 0, 1e9) or not within(epoch, 0, 1e9)
                or p.get("is_foreground") is not True or p.get("simulated")
                or p.get("charging") is not False or p.get("plugged") is not False
                or p.get("battery_simulated") or p.get("error")):
            self.previous = self.anchor = None
            return
        if (p.get("break_before") or p.get("splice_before") or not self.previous
                or self.previous[1] != epoch or not 0 < t - self.previous[0] <= 3):
            self.anchor = None
        self.previous = t, epoch
        stamp = p.get("ios_battery_updated_s")
        if stamp is None and p.get("power_w") is None:
            # A healthy wireless session between two IORegistry updates.
            return
        # Imported only on new updates, not each poll. analysis also hosts summarize().
        from .analysis import battery_power
        watts = battery_power(p)
        if not within(stamp, 1, 1e12) or watts is None or p.get("power_w") != watts:
            self.anchor = None
            return
        if self.anchor is not None:
            last_t, last_stamp, last_watts = self.anchor
            if stamp == last_stamp:
                return
            dt = t - last_t
            if coherent(stamp - last_stamp, dt):
                self.seconds += dt
                self.wh += dt * (watts + last_watts) / 7200.
        self.anchor = t, stamp, watts
