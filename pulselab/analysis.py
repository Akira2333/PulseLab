"""Measurement policy. Keep raw measurements, inferred quantities and missing data distinct."""
import base64
import statistics
import time
from collections import deque

from .ios_energy import IOSPower, scope_fields
from .sampling import SamplingStats, battery_power, bounded, numeric


class Optical:
    """Rolling, brightness-compensated luma difference, not a count of GPU submissions."""
    def __init__(self):
        self.last = self.updated = None
        self.window = deque(maxlen=1000)
        self.preview = None
        self.delta = 0

    def feed(self, message):
        if message.get("dropped"):
            self.last = None
            self.window.clear()
        if message.get("width") != 64 or message.get("height") != 36:
            raise ValueError("相机画面尺寸不匹配")
        for frame in message["frames"]:
            stamp = frame["t"]
            y = base64.b64decode(frame["y"], validate=True)
            if len(y) != 2304 or not numeric(stamp):
                raise ValueError("相机数据无效")
            if self.last and stamp <= self.last[0]:
                continue
            # Keep every column in the centre to avoid aliasing thin moving patterns.
            roi = b"".join(y[r*64+4:r*64+60] for r in range(3, 33))
            if self.last and stamp - self.last[0] < 150:
                previous = self.last[1]
                bias = (sum(roi) - sum(previous)) / len(roi)
                diff = sum(abs(a-b-bias) for a,b in zip(roi, previous)) / len(roi)
                self.delta = round(diff, 2)
                self.window.append((stamp, stamp - self.last[0], diff))
                while self.window and self.window[0][0] < stamp - 3000:
                    self.window.popleft()
            else:
                self.window.clear()
            self.last = stamp, roi
            self.preview = frame["y"]
            self.updated = time.monotonic()

    def read(self, threshold=4):
        data = list(self.window)
        if not self.updated or time.monotonic()-self.updated > 1.6 or not data:
            return {}
        length = sum(row[1] for row in data) / 1000
        if length < 1:
            return {}
        return dict(camera_fps=round(len(data)/length, 2),
                    optical_fps=round(sum(row[2] >= threshold for row in data)/length, 2),
                    optical_delta=self.delta,
                    camera_stable=max(row[1] for row in data) < 2500*length/len(data))


class CrossCheck:
    def __init__(self, consecutive=3):
        self.counts = {}
        self.consecutive = consecutive
        self.identity = None

    def calculate(self, p):
        fps, gfx, opt, rate, hz = (p.get(k) for k in
                                   ("fps","gfx_fps","optical_fps","camera_fps","refresh_hz"))
        flags = []
        identity = p.get("foreground"), p.get("sf_layer")
        if identity != self.identity:
            self.counts.clear()
            self.identity = identity
        if not p.get("is_foreground"):
            self.counts.clear()
            return {"alerts": [], "optical_status": "等待前台呈现帧"}
        def evidence(key, condition, note):
            self.counts[key] = self.counts.get(key, 0) + 1 if condition else 0
            if self.counts[key] >= self.consecutive:
                flags.append(note)
        evidence("sf", p.get("sf_suspect"), "SF 时间戳或上报异常")
        if not bounded(fps, 1, 1000):
            self.counts = {"sf": self.counts["sf"]}
            return {"alerts": flags, "optical_status": "等待前台呈现帧"}
        evidence("hz", numeric(hz) and hz > 0 and fps > hz*1.1, "呈现率超过刷新率，复核 SF 上报")
        evidence("gfx", bounded(gfx, 10, 500) and fps > 1.55*gfx,
                 "SF 高于应用绘制率，疑似插帧或渲染路径差异")
        trusted = (numeric(opt) and numeric(rate) and p.get("camera_stable")
                   and rate >= 1.9 * max(fps, opt))
        evidence("high", trusted and opt >= 1.32*fps and opt-fps >= 8,
                 "光学变化率偏高，疑似显示端插帧")
        evidence("low", trusted and 5 <= opt <= fps*.68 and fps-opt >= 8,
                 "SF 高于画面变化率，复核重复帧或虚高上报")
        status = ("未接入或等待取样" if not numeric(opt) else
                  "采样率不足或时间间隔不稳" if not trusted else
                  "画面变化过少" if opt < 5 else "已交叉比对")
        return {"alerts": flags, "optical_status": status}


def summarize(points, interval=1, settings=None):
    duration = wh = fg_time = 0.
    ios = IOSPower()
    timing = SamplingStats(interval, settings)
    caps, fps, temps, cpus, frames = [], [], [], [], []
    prev = None
    samples = simulated = 0
    for p in points:
        samples += 1
        timing.add(p)
        if ios.seen or p.get("ios_sample") == 1:
            ios.add(p)
        simulated += int(p.get('simulated') is True)
        if p.get("is_foreground") is not True or p.get("battery_simulated"):
            prev = None
            continue
        for field, seq in (("capacity_mah", caps), ("fps", fps), ("battery_c", temps),
                           ("cpu_pct", cpus), ("frame_ms", frames)):
            if numeric(p.get(field)):
                seq.append(p[field])
        if prev and not p.get("break_before"):
            dt = p["t"] - prev["t"]
            if 0 < dt <= max(interval*2.5, 3) and prev.get("foreground") == p.get("foreground"):
                fg_time += dt
                a, b = (battery_power(row) for row in (prev, p))
                if a is not None and b is not None:
                    wh += dt * (a + b) / 7200
                    duration += dt
        prev = p
    if ios.seen:
        # The IORegistry clock advances independently of Core Animation.
        duration, wh = ios.seconds, ios.wh
    avg = lambda x: round(statistics.mean(x), 3) if x else None
    counted = bool(timing.frame_seconds and not ios.seen and not simulated)
    mean_fps = round(timing.frame_count / timing.frame_seconds, 3) if counted else avg(fps)
    stats = timing.result()
    if ios.seen:
        # Missing SurfaceFlinger evidence on iOS cannot be reported as zero gaps.
        stats["sf_gaps"] = None
    return dict(samples=samples, simulated_samples=simulated, has_simulated=bool(simulated),
                seconds=round(duration, 3), foreground_s=round(fg_time, 3),
                wh=round(wh, 6) if duration or not ios.seen else None,
                power_w=round(wh*3600/duration, 4) if duration else None,
                capacity_mah=statistics.median(caps) if caps else None, fps=mean_fps,
                fps_method="counted" if counted else "sampled" if fps else None,
                battery_c=max(temps) if temps else None, cpu_pct=avg(cpus), frame_ms=avg(frames),
                **scope_fields(ios.seen, ios.transport), **stats)


def forecast(scenes, capacity, voltage, usable):
    if not scenes or not bounded(voltage, 2.5, 9) or not bounded(usable, 1, 100):
        raise ValueError("请添加场景，核对标称电压和可用电量比例")
    if any(r.get("has_simulated") or r.get("simulated_samples") for r,w in scenes):
        raise ValueError("含模拟补点的会话不能用于续航预测，请撤销补点或选择其他会话")
    if any(r.get("ios_screen") for r,w in scenes):
        raise ValueError("iOS 电池诊断仅反映低频放电趋势，不支持外推续航")
    if len({(r["unit"],r["demo"]) for r,w in scenes}) != 1:
        raise ValueError("组合续航只允许同一设备的场景，演示数据与实测不可混用")
    if any(not bounded(w, .01, 1e6) for r,w in scenes):
        raise ValueError("场景权重必须大于零")
    if any(not bounded(r.get("power_w"), .001, 300) or r["seconds"] < 30
           for r,w in scenes):
        raise ValueError("每个场景至少需要 30 秒有效前台放电样本，请拔线并使用无线调试")
    observed = [r["capacity_mah"] for r,w in scenes if bounded(r.get("capacity_mah"),100,50000)]
    source = "用户输入"
    if capacity is None and observed:
        capacity = statistics.median(observed)
        source = "设备满充容量"
    if not bounded(capacity, 100, 50000):
        raise ValueError("无法读取实际满充容量，请输入经校准的 mAh 值")
    total = sum(w for r,w in scenes)
    watts = sum(r["power_w"]*w for r,w in scenes) / total
    wh = capacity * voltage * usable / 100000.
    return dict(hours=round(wh/watts, 3), wh=round(wh, 4), watts=round(watts, 4),
                capacity=capacity, source=source, voltage=voltage, usable=usable,
                demo=bool(scenes[0][0]["demo"]),
                scenes=[dict(name=r["name"], run=r["id"], percent=round(w*100/total, 2),
                             watts=r["power_w"], seconds=r["seconds"]) for r,w in scenes])
