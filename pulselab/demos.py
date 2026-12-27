"""Deterministic opt-in examples, never created during startup."""
import math
import random

from .analysis import battery_power


def samples(variant, package):
    rng = random.Random(14 + variant)
    for i in range(181):
        n = rng.uniform
        wave = 0.4*math.sin(i/9) + .18*math.cos(i/3) + .18*math.cos(i/1.7)
        dip = max(0, 1-min(abs(i-k) for k in [22,57,94,127,153,164])/3)
        fps = round([119,107,30][variant] - dip*[20,24,1][variant] +
                    n(-1.8, .6) * (.1 if variant==2 else 1) - abs(wave)*3, 1)
        watts = [4.3,5.1,1.6][variant] + (wave + n(-.23,.23) + dip*.75)*(.4 if variant==2 else 1)
        p = dict(t=i, seq=i, fps=fps, frame_ms=round(1000/fps, 2),
                 frame_p95_ms=round(1060/fps, 2), frame_max_ms=round(1200/fps+dip*35,2),
                 jank=int(dip>.95), big_jank=0, refresh_hz=120, gfx_fps=round(fps*.99,1),
                 battery_pct=82-i//150, battery_c=round(34+i*.019+wave*.3,1),
                 cpu_c=round(48+i*.028+wave*4,1), gpu_c=round(46+i*.023+wave*4,1),
                 cpu_pct=round([38,49,15][variant]+wave*10+n(-4,4),1),
                 gpu_pct=round([67,78,23][variant]+wave*10+n(-5,5),1),
                 cpu_mhz=round(2230+wave*300), gpu_mhz=round(685+wave*120),
                 app_cpu_pct=round(22+wave*8,1), mem_total_mb=12288,
                 app_mem_mb=round(2376+wave*35), mem_mb=round(7523+wave*100),
                 voltage_mv=4050-i//5, capacity_mah=4930, charging=False,
                 rx_kbs=round(150+wave*90,1), tx_kbs=round(38+wave*15,1),
                 foreground=package, is_foreground=True, link="演示", alerts=[],
                 optical_status="演示数据，无外部相机", sf_layer="Demo SurfaceView")
        p["current_ma"] = -round(watts*1e6/p["voltage_mv"], 1)
        p["power_w"] = battery_power(p)
        p["frames_per_j"] = round(p["fps"]/p["power_w"], 2)
        p["sf_refresh_hz"] = p["refresh_hz"]
        yield p
