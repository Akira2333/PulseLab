"""Compare device power against a timestamped external whole-device reference."""
import csv
import io
import math
import statistics

from .sampling import battery_power, bounded


def _read_meter(text, offset):
    if not isinstance(text, str) or len(text.encode("utf-8")) > 8 * 1024 * 1024:
        raise ValueError("功率计 CSV 需为 8 MiB 以内的 UTF-8 文本")
    if not bounded(offset, -1e9, 1e9):
        raise ValueError("时间偏移应为有限秒数")
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    data = []
    try:
        if [s.strip() for s in next(reader, [])] != ["t", "power_w"]:
            raise ValueError("功率计 CSV 需要 t,power_w 两列，单位分别为秒和瓦")
        for row in reader:
            if not row:
                continue
            if len(row) != 2 or len(data) >= 1_000_000:
                raise ValueError(f"功率计第 {reader.line_num} 行应有两列，最多支持 100 万个测点")
            try:
                stamp, watts = map(float, row)
            except ValueError as exc:
                raise ValueError(f"功率计第 {reader.line_num} 行需要数值秒和瓦") from exc
            if not bounded(stamp, 0, 1e9) or not bounded(watts, .00001, 300):
                raise ValueError(f"功率计第 {reader.line_num} 行超出范围，请核对秒和瓦的单位及放电方向")
            stamp += offset
            if data and stamp <= data[-1][0]:
                raise ValueError(f"功率计第 {reader.line_num} 行时间未递增")
            data.append((stamp, watts))
    except csv.Error as exc:
        raise ValueError(f"功率计 CSV 第 {reader.line_num} 行格式无效") from exc
    if len(data) < 4:
        raise ValueError("功率计至少需要 4 个测点")
    return data


def _gap_limit(times, floor, ceiling):
    step = statistics.median(b - a for a, b in zip(times, times[1:]))
    return min(ceiling, max(floor, step * 2.5))


def _meter_mean(meter, index, start, end, limit):
    """Trapezoidal integration over all meter knots, including clipped ends."""
    if start < meter[0][0] or end > meter[-1][0]:
        return None
    energy = 0.
    while meter[index][0] < end:
        t0, p0 = meter[index]
        t1, p1 = meter[index + 1]
        if t1 - t0 > limit:
            return None
        left, right = max(t0, start), min(t1, end)
        fraction = ((left - t0) + (right - t0)) / (2 * (t1 - t0))
        energy += (right - left) * (p0 + (p1 - p0) * fraction)
        index += 1
    return energy / (end - start)


def _matched(points, meter):
    phone_limit = _gap_limit([p["t"] for p in points], 3, 12.5)
    meter_limit = _gap_limit([t for t, _ in meter], .25, 5)
    index = 0
    for a, b in zip(points, points[1:]):
        start, end = a["t"], b["t"]
        if (end - start > phone_limit or a.get("foreground") != b.get("foreground")
                or any(p.get("is_foreground") is not True or p.get("error") for p in (a, b))):
            continue
        first, last = battery_power(a), battery_power(b)
        if first is None or last is None:
            continue
        while index + 1 < len(meter) and meter[index + 1][0] <= start:
            index += 1
        reference = _meter_mean(meter, index, start, end, meter_limit)
        if reference is not None:
            yield end - start, (first + last) / 2, reference


def calibrate(points, text, offset=0):
    """Return an advisory fit without altering measurements or saved projects."""
    meter = _read_meter(text, offset)
    points = list(points)
    if len(points) < 4:
        raise ValueError("会话至少需要 4 个测点")
    previous = -1
    for point in points:
        if not isinstance(point, dict) or not bounded(point.get("t"), 0, 1e9) or point["t"] <= previous:
            raise ValueError("会话时间应为严格递增的非负秒数")
        previous = point["t"]
        if any(point.get(key) for key in ("simulated", "splice_before", "break_before", "ios_sample")):
            raise ValueError("请使用原始、完整的 Android 实测时间轴校准")
    pairs = list(_matched(points, meter))
    if len(pairs) < 3:
        raise ValueError("至少需要 3 段有效重叠放电区间，请检查前台、供电、采样间隙和时间偏移")
    duration = math.fsum(dt for dt, _, _ in pairs)

    def mean(fn):
        return math.fsum(dt * fn(x, y) for dt, x, y in pairs) / duration

    device = mean(lambda x, y: x)
    reference = mean(lambda x, y: y)
    if not .1 <= device / reference <= 10:
        raise ValueError("两路功率量级差异过大，请核对单位为瓦、时钟对齐及供电测量位置")
    variance = mean(lambda x, y: (x - device) ** 2)
    ref_variance = mean(lambda x, y: (y - reference) ** 2)
    low, high = min(x for _, x, _ in pairs), max(x for _, x, _ in pairs)
    fit = None
    recommendation = "负载变化不足，请增加不同功率的稳定场景后再拟合。"
    if high - low >= .25 and variance > 1e-9 and ref_variance > 1e-9:
        covariance = mean(lambda x, y: (x - device) * (y - reference))
        slope = covariance / variance
        intercept = reference - slope * device
        r2 = min(1., covariance ** 2 / (variance * ref_variance))
        fit = dict(slope=round(slope, 6), intercept_w=round(intercept, 6), r2=round(r2, 6),
                   range_w=[round(low, 5), round(high, 5)])
        if len(pairs) < 10 or duration < 10:
            recommendation = "拟合区间较少，请补充至少 10 段、合计至少 10 秒的不同负载测量。"
        elif slope <= 0 or r2 < .9:
            recommendation = "相关性不足，请检查时钟偏移和测量位置，重新对齐后复测。"
        else:
            recommendation = (f"在 {low:.3f} 至 {high:.3f} W 范围内，可用参考功率 ≈ "
                              f"{slope:.6f} × 手机功率 {intercept:+.6f} W 做独立复测验证。")
    return dict(offset_s=offset, matched_intervals=len(pairs), rejected_intervals=len(points) - 1 - len(pairs),
                duration_s=round(duration, 5), time_coverage_pct=round(100 * duration / (previous - points[0]["t"]), 2),
                device_mean_w=round(device, 6), meter_mean_w=round(reference, 6),
                bias_w=round(device - reference, 6), bias_pct=round(100 * (device / reference - 1), 4),
                mae_w=round(mean(lambda x, y: abs(x - y)), 6),
                rmse_w=round(math.sqrt(mean(lambda x, y: (x - y) ** 2)), 6),
                fit=fit, recommendation=recommendation)
