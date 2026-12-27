"""Quality checks for a single, pre-warmed, nominally 1 Hz white-screen stage.

Each accepted real sample represents one acquisition slot. Do not interpolate
missing points, bridge gaps for energy estimates, or infer panel nits from the
window brightness setting. This is battery-side whole-device power.

The acquisition layer must verify disconnect, discharge and white-window focus
for every reading, and retain missed slots with power_w=None. Optional supplied
status flags can invalidate a stage here; missing flags do not certify a device.
"""
import math
from statistics import median


MIN_KEPT = 8
MIN_COVERAGE = .70
MAD_TO_SIGMA = 1.4826


def _finite(value):
    return type(value) in (int, float) and -1e9 < value < 1e9 and math.isfinite(value)


def _percentile(values, q):
    p = (len(values) - 1) * q
    i = int(p)
    return values[i] + (values[math.ceil(p)] - values[i]) * (p - i)


def summarize_stage(points):
    """Return sample mean, final median and unscaled MAD in watts, or reject.

    'discarded' indexes the unfiltered input. A rejected stage always has
    value=None, even if diagnostics still report a usable subset of readings.
    """
    points = list(points)
    candidates, rejected = [], set()
    invalid_power = lost_focus = wrong_order = False
    last = None
    for i, point in enumerate(points):
        if not isinstance(point, dict):
            rejected.add(i)
            continue
        t, watts = point.get('t'), point.get('power_w')
        if (point.get('battery_status', 3) != 3 or
                any(point.get(k, False) not in (False, 0)
                    for k in ('charging', 'plugged', 'battery_simulated', 'external_connected'))):
            invalid_power = True
            rejected.add(i)
            continue
        if any(point.get(k, True) not in (True, 1) for k in ('active', 'is_foreground')):
            lost_focus = True
            rejected.add(i)
            continue
        if not _finite(t) or t < 0 or not _finite(watts) or not .001 <= watts <= 300 or (
                point.get('simulated') or point.get('stale') or point.get('error')):
            rejected.add(i)
            continue
        if last is not None and t <= last:
            wrong_order = True
            rejected.add(i)
            continue
        last = t
        candidates.append((i, t, watts))

    # An absolute noise floor avoids discarding small deviations when a meter
    # rounds most readings to the same value (raw MAD = 0).
    kept, sustained = [], False
    if candidates:
        center = median(p[2] for p in candidates)
        raw_mad = median(abs(p[2] - center) for p in candidates)
        tolerance = max(.08, .025 * center, 3.5 * MAD_TO_SIGMA * raw_mad)
        streak, previous, sign = 0, -2, 0
        for p in candidates:
            delta = p[2] - center
            if abs(delta) <= tolerance:
                kept.append(p)
                continue
            rejected.add(p[0])
            current = 1 if delta > 0 else -1
            streak = streak + 1 if p[0] == previous + 1 and current == sign else 1
            previous, sign = p[0], current
            sustained |= streak >= 3

    n = len(kept)
    powers = sorted(p[2] for p in kept)
    middle = median(powers) if n else None
    mad = median(abs(x - middle) for x in powers) if n else None

    def result(reason, accepted=False):
        return dict(value=round(math.fsum(powers) / n, 5) if accepted else None,
                    median=round(middle, 5) if n else None, mad=round(mad, 5) if n else None,
                    kept=n, total=len(points), discarded=sorted(rejected), reason=reason)

    if invalid_power:
        return result('供电状态不明、外接电源或模拟电池状态，请确认已断电放电后重测')
    if lost_focus:
        return result('白屏失去前台或焦点，请重新开始本档')
    if wrong_order:
        return result('采样时间重复或倒序，请检查采集连接')
    if n < MIN_KEPT or n < MIN_COVERAGE * len(points):
        return result('有效采样不足，需至少 8 点且覆盖本档 70%')
    if sustained:
        return result('连续多点偏离基线，疑似负载阶跃，请重测本档')
    gaps = [b[1] - a[1] for a, b in zip(kept, kept[1:])]
    if not .5 <= median(gaps) <= 2 or min(gaps) < .3 or max(gaps) > 3.5:
        return result('采样间隔异常或中断时间过长，请检查无线连接')

    # Compare the early and late thirds in acquisition order, not sorted order.
    span = max(2, n // 3)
    first = median(p[2] for p in kept[:span])
    final = median(p[2] for p in kept[-span:])
    if abs(final - first) > max(.08, .08 * middle):
        return result('档位内功耗持续漂移，请延长预热并重测')
    spread = _percentile(powers, .9) - _percentile(powers, .1)
    if MAD_TO_SIGMA * mad > max(.08, .1 * middle) or spread > max(.22, .26 * middle):
        return result('档位内功耗波动过大，请排除后台负载并重测')
    return result('通过稳定性检查' if not rejected else '已剔除缺测或孤立尖峰，剩余样本稳定', True)
