"""On-device controlled animation checks. Draw rate and presentation stay independent."""
import re
import time

from .adb import check_serial
from .insights import interval_report, profile
from .metrics import Sampler, read_foreground

PACKAGE = "io.pulselab.agent"
DRAW = re.compile(r"PULSEMOTION goal=(\d+) draws=(\d+) elapsed=(\d+) draw_fps=([\d.]+)")


def _open(adb, serial, rate):
    result = adb.shell(serial, f"am start -W -n {PACKAGE}/.MotionActivity --ei rate {rate}", timeout=12)
    if "Error" in result or "Exception" in result:
        raise ValueError("请先安装配套 APK 并解锁手机")


def measure(adb, serial, rate, seconds):
    _open(adb, serial, rate)
    sampler = Sampler(adb, serial, PACKAGE)
    rows = []
    start = time.monotonic()
    for index in range(seconds + 3):
        tick = time.monotonic()
        point = sampler.sample()
        if not point["is_foreground"]:
            raise ValueError("目标测试页没有取得焦点，已停止")
        now = time.monotonic()
        point.update(t=round(now - start, 3), seq=index,
                     sample_latency_ms=round((now - tick) * 1000, 2))
        rows.append(point)
        if index < seconds + 2:
            time.sleep(max(.05, tick + 1 - now))
    dump = adb.shell(serial, f"dumpsys activity {PACKAGE}/.MotionActivity")
    resumed = next((section for section in dump.split("ACTIVITY ")
                    if "mResumed=true" in section), "")
    match = DRAW.search(resumed)
    if not match or int(match[1]) != rate:
        raise ValueError("测试页状态变化，无法核对绘制率")
    summary = interval_report(rows[1:], profile())["summary"]
    fps = summary["fps"]
    draw = float(match[4])
    accepted = (fps is not None and summary["fps_coverage"] >= 75
                and not summary["sf_gaps"] and summary["sample_coverage"] >= 90
                and abs(fps - rate) <= max(1, rate * .1)
                and abs(draw - rate) <= max(1, rate * .1))
    return dict(target_fps=rate, drawn_fps=draw, presented_fps=fps,
                fps_coverage=summary["fps_coverage"], sample_coverage=summary["sample_coverage"],
                latency_p95_ms=summary["latency_p95_ms"], gaps=summary["sf_gaps"],
                passed=accepted, samples=[p["fps"] for p in rows])


def benchmark(adb, serial, seconds, rounds=1):
    check_serial(serial)
    if not 4 <= seconds <= 60 or not 1 <= rounds <= 10:
        raise ValueError("场景可测 4 至 60 秒，1 至 10 轮")
    model = adb.shell(serial, "getprop ro.product.model")
    sdk = adb.shell(serial, "getprop ro.build.version.sdk")
    results = []
    try:
        # A cold static Activity can have no actual-present timestamps at all.
        # Warm the same singleTop surface, then reset the workload and counters.
        # Missing history during measurement must still fail the static check.
        _open(adb, serial, 60)
        time.sleep(4)
        if read_foreground(adb, serial) != PACKAGE:
            raise ValueError("预热期间目标测试页失去焦点")
        for run in range(rounds):
            for rate in (0, 30, 60):
                results.append(dict(round=run + 1, **measure(adb, serial, rate, seconds)))
    finally:
        if read_foreground(adb, serial) == PACKAGE:
            adb.shell(serial, f"am start --activity-clear-top -n {PACKAGE}/.MainActivity")
    return dict(model=model, sdk=sdk, warmup_seconds=4, checks=results, passed=all(r["passed"] for r in results))
