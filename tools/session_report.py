"""Read a single PulseLab SQLite session and export a standalone printable report."""
import argparse
import contextlib
from datetime import datetime
from html import escape
import json
from pathlib import Path
import re
import sqlite3
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pulselab.analysis import numeric, battery_power
from pulselab.host import default_home
from pulselab.ios_energy import transport, valid_bundle_id
from pulselab.projects import read_view, VIEW_FIELDS
from pulselab import presentations
from pulselab.insights import RULES, profile, interval_report


def read_session(database, run_id, start=0, end=None):
    """Snapshot an existing database without Store initialization, including WAL rows."""
    if not numeric(start) or not 0 <= start <= 1e9 or (
            end is not None and (not numeric(end) or not start <= end <= 1e9)):
        raise ValueError("开始和结束时间应为非负秒数，结束时间不得早于开始时间")
    file = Path(database).resolve(strict=True)
    with contextlib.closing(sqlite3.connect(file.as_uri()+"?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        return read_snapshot(conn, run_id, start, end)


def read_snapshot(conn, run_id, start=0, end=None, *, allow_empty=False):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    row = conn.execute("SELECT id,name,model,package,started,interval,demo,stats IS NULL AS live "
                       "FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        raise ValueError("没有此编号的会话")
    config = conn.execute("SELECT profile,hardware FROM config WHERE run=?", (run_id,)).fetchone() \
        if "config" in tables else None
    hardware = json.loads(config["hardware"] or "{}") if config else {}
    settings = profile(json.loads(config["profile"] or "{}") if config else {})
    # Replay before filtering. A deleted segment changes the timestamps of
    # later marks, and a simulation needs support outside the export range.
    view = read_view(conn, run_id, interval=row["interval"])
    def selected(item):
        return start <= item["t"] and (end is None or item["t"] <= end)
    marks = [mark for mark in view["marks"] if selected(mark)]
    points = [point for point in view["points"] if selected(point)]
    for point in points:
        if point.get("ios_sample") != 1:
            point["power_w"] = battery_power(point)
    report = interval_report(points, settings, row["interval"], start, end)
    report["frame_peaks"] = []
    if view["points"] and view["points"][0].get("ios_sample") == 1:
        report["frame_peaks"] = presentations.apply_to_selection(
            report["summary"], presentations.load(conn, run_id), settings,
            transport(view["points"][0]), start, end)
    if not points and not report["summary"]["intervals"] and not allow_empty:
        raise ValueError("区间内没有采样记录或完整逐帧间隔")
    report.update({key: view[key] for key in VIEW_FIELDS})
    report.update(run=dict(row), hardware=hardware, marks=marks, points=points,
                  exclusions=view["exclusions"])
    return report


# Never serialize raw records, layer names, serials, device keys, other foreground
# packages or network endpoints. Sanitize even short labels that a user may paste.
PRIVATE = re.compile(
    r"(?i)(?:\b(?:uid|serial|serialno|sn|imei|ip)\b|序列号)\s*[:=：]?\s*[\w.:\-\[\]]+"
    r"|(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?::\d+)?"
    r"|(?:[a-f0-9]{0,4}:){2,7}[a-f0-9]{0,4}"
    r"|[a-z][\w-]*(?:\.[a-z][\w-]*)+"
    r"|(?<![a-z0-9])[a-f0-9]{8,}(?![a-z0-9])"
    r"|(?<![a-z0-9])[a-z0-9]{12,}(?![a-z0-9])")


def safe(value):
    if value is None or value == "":
        return "—"
    return escape(PRIVATE.sub("〔已隐藏〕", str(value))[:150])


def number(x, places=1, unit=""):
    return (f"{x:.{places}f}" + (" "+unit if unit else "")) if numeric(x) else "—"


def clock(t):
    ticks = round(t*100)
    return "%02d:%02d.%02d" % (ticks//6000, ticks//100 % 60, ticks % 100)


def pairs(items):
    return '<dl>' + "".join(f"<div><dt>{key}</dt><dd>{value}</dd></div>"
                            for key,value in items) + "</dl>"


PALETTE = ("#59e5ba", "#ad97ff", "#ffba72", "#68b3ff")
PLOTS = (
    ("呈现帧率", "FPS", (("fps","SurfaceFlinger"),)),
    ("帧时间", "ms", (("frame_ms","平均"), ("frame_p95_ms","P95"), ("frame_max_ms","最长"))),
    ("处理器负载", "%", (("cpu_pct","整机 CPU"), ("app_cpu_pct","应用 CPU"), ("gpu_pct","GPU"))),
    ("应用内存", "MiB", (("app_mem_mb","PSS"), ("app_rss_mb","RSS"))),
    ("温度", "°C", (("battery_c","电池"), ("skin_c","表面"), ("cpu_c","CPU"), ("gpu_c","GPU"))),
    ("整机放电功耗", "W", (("power_w","电池端估算"),)),
    ("电池净电流", "mA", (("current_ma","负值为放电"),)),
    ("电池电压", "mV", (("voltage_mv","电池端"),)),
)
IOS_PLOTS = (
    ("整屏帧率", "FPS", (("fps","Core Animation"),)),
    ("电池放电趋势", "W", (("power_w","新读数估算"),)),
    ("剩余电量", "%", (("battery_pct","设备报告"),)),
    ("电池温度", "°C", (("battery_c","电池诊断"),)),
    PLOTS[-2], PLOTS[-1],
)
IOS_RESOURCES = (
    ("整机负载", "%", (("cpu_pct","CPU"), ("gpu_pct","GPU"))),
    ("GPU 分项", "%", (("gpu_renderer_pct","渲染"), ("gpu_tiler_pct","分块"))),
    ("整机内存估算", "MiB", (("mem_mb","已用"), ("ios_free_mb","空闲"))),
    ("整机网络", "KiB/s", (("rx_kbs","下行"), ("tx_kbs","上行"))),
    ("目标应用 CPU", "%", (("app_cpu_pct","单核为 100%"),)),
    ("目标应用内存", "MiB", (("app_rss_mb","RSS"), ("ios_footprint_mb","物理占用"))),
    ("目标应用网络", "KiB/s", (("ios_app_rx_kbs","下行"), ("ios_app_tx_kbs","上行"))),
    ("目标应用网络包", "包/s", (("ios_app_rx_pps","收包"), ("ios_app_tx_pps","发包"))),
    ("目标应用磁盘", "KiB/s", (("ios_read_kbs","读"), ("ios_write_kbs","写"))),
)


def compact(segment):
    """Retain extrema per horizontal pixel for long, uninterrupted sample runs."""
    if len(segment) <= 1200:
        return segment
    groups = {}
    for x,y in segment:
        groups.setdefault(int(x), []).append((x,y))
    output = []
    for values in groups.values():
        output.extend(sorted({values[0], values[-1], min(values,key=lambda p:p[1]),
                              max(values,key=lambda p:p[1])}))
    return output


def plot(spec, data):
    title, unit, lines = spec
    points, marks = data["points"], data["marks"]
    samples = [p[key] for p in points if p.get("is_foreground") is True
               for key,_ in lines if numeric(p.get(key))]
    header = f'<article class="chart"><h3>{title} <small>{unit}</small></h3>'
    if not samples:
        if lines[0][0] == "power_w":
            msg = "缺少有效放电读数。外部供电、模拟电池或电流方向不明时不估算整机功率。"
        elif data["summary"].get("ios_screen"):
            msg = "所选区间缺少该指标的有效读数。请检查设备连接和系统支持情况。"
        else:
            msg = "当前区间无有效前台读数，请核对前台状态与设备支持情况。"
        return header + f'<div class="missing">{msg}</div></article>'
    first, last = data["summary"]["start"], data["summary"]["end"]
    low, high = min(samples), max(samples)
    if low == high:
        pad = max(.1,abs(low)*.03)
    else:
        pad = (high-low)*.07
    low, high = low-pad, high+pad

    def x(t):
        return 65 + 500 * (t-first)/(last-first) if last>first else 315

    def y(v):
        return 145 - 130 * (v-low)/(high-low)

    legend, paths = [], []
    digits = 2 if high-low<3 else 1 if high-low<40 else 0
    for n in range(4):
        v = low+(high-low)*n/3
        paths.append(f'<path d="M65 {y(v):.1f}H565" class="grid"/>'
                     f'<text x="57" y="{y(v)+4:.1f}" text-anchor="end">{number(v,digits)}</text>')
    for i,t in enumerate([first,(first+last)/2,last] if last>first else [first]):
        anchor = ("start","middle","end")[i] if last>first else "middle"
        paths.append(f'<text x="{x(t):.1f}" y="171" text-anchor="{anchor}">{clock(t)}</text>')
    for i,point in enumerate(points):
        if point.get("splice_before"):
            paths.append(f'<path d="M{x(point["t"]):.1f} 15V145" stroke="#59e5ba" opacity=".6"/>')
        if not point.get("simulated") or (i and points[i-1].get("simulated")):
            continue
        j = i
        while j+1 < len(points) and points[j+1].get("simulated"):
            j += 1
        left = x((points[i-1]["t"]+point["t"])/2 if i else first)
        right = x((points[j+1]["t"]+points[j]["t"])/2 if j+1 < len(points) else last)
        paths.append(f'<rect x="{left:.2f}" y="15" width="{max(2,right-left):.2f}" '
                     'height="130" fill="#ffb555" opacity=".15"/>')
    for mark in marks:
        if first <= mark["t"] <= last:
            paths.append(f'<path d="M{x(mark["t"]):.1f} 15V145" class="mark"/>')
    gap = max(3, data["run"]["interval"] * 2.5)
    for i,(key,name) in enumerate(lines):
        segments = []
        previous = None
        for point in points:
            if point.get("is_foreground") is not True or not numeric(point.get(key)):
                previous = None
                continue
            if (previous is None or point.get("break_before") or
                    (point.get("ios_sample") and point.get("splice_before")) or not 0 < point["t"]-previous["t"] <= gap
                    or point.get("foreground") != previous.get("foreground")):
                segments.append([])
            segments[-1].append((x(point["t"]), y(point[key])))
            previous = point
        if not segments:
            continue
        color = PALETTE[i]
        legend.append(f'<span><b style="color:{color}">●</b> {name}</span>')
        for segment in segments:
            if len(segment)==1:
                px,py=segment[0]
                paths.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="2.7" fill="{color}"/>')
            else:
                coords=" ".join(f"{px:.2f},{py:.2f}" for px,py in compact(segment))
                paths.append(f'<polyline points="{coords}" stroke="{color}"/>')
    return (header + '<div class="legend">'+"".join(legend)+'</div>'
            + f'<svg viewBox="0 0 580 184" role="img" aria-label="{title}时间轴">'
            + "".join(paths) + "</svg></article>")


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#edf2f8;background:#0c1016;
font:14px/1.55 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1240px;margin:auto;padding:32px}header,.head,.legend{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
header{justify-content:space-between;border-bottom:1px solid #2a3543;padding-bottom:16px}
header strong{font-size:21px}strong span,.accent{color:#59e5ba}
.status{color:#ffcb91;font-size:13px}h1{font-size:28px;margin:24px 0 4px}h2{font-size:18px;margin:28px 0 12px}
h3{margin:0;font-size:15px}p,small,dt,.legend,footer,.missing{color:#a2b1c4}
p{margin:4px 0 15px}article,dl,table{border:1px solid #283241;background:#151b24;border-radius:12px}
article{padding:18px;min-width:0;break-inside:avoid}.charts,.stats,dl{display:grid;gap:14px}
.charts{grid-template-columns:repeat(2,minmax(0,1fr))}
.stats,dl{grid-template-columns:repeat(4,minmax(0,1fr))}.stats strong{display:block;font-size:24px;margin-top:5px}
dl{padding:18px 20px;margin:10px 0;gap:16px 18px;break-inside:avoid}dt{font-size:12px}dd{margin:2px 0 0;overflow-wrap:anywhere}
.legend{font-size:12px;min-height:22px;margin:5px 0 2px}.legend b{font-size:15px}
svg{display:block;width:100%}text{font:13px Consolas,monospace;fill:#a2b1c4}
.grid{stroke:#303a49;stroke-dasharray:4 4}.mark{stroke:#ffba72;stroke-dasharray:3 3}
polyline{fill:none;stroke-linecap:round;stroke-linejoin:round;stroke-width:2}
.missing{display:grid;place-items:center;padding:35px 15px;min-height:170px}
table{border-spacing:0;width:100%;text-align:left}td,th{padding:10px 15px;border-bottom:1px solid #2a3543}
tr{break-inside:avoid}tr:last-child td{border:none}.tags{display:flex;flex-wrap:wrap;gap:12px}
.tags span{border:1px solid #364153;border-radius:8px;padding:7px 12px}
footer{margin-top:24px;font-size:12px}
@media screen and (max-width:800px){main{padding:16px}.charts{grid-template-columns:1fr}.stats,dl{grid-template-columns:repeat(2,minmax(0,1fr))}}
@page{size:A4;margin:12mm}
@media print{body{background:white;color:#142433;font-size:10pt}main{padding:0}article,dl,table{background:white;border-color:#d4dce7}
article,dl{padding:9px}p,small,dt,.legend,footer,.missing{color:#435970}text{fill:#44596b}.grid{stroke:#c8d1dd}
strong span,.accent,.status{color:#116451}.legend b,polyline,circle{filter:brightness(.68);print-color-adjust:exact}
.stats strong{font-size:15pt}.charts,.stats,dl{gap:8px}h1{font-size:18pt}h2{margin-top:14px;break-after:avoid}
h3{font-size:11pt}td,th{padding:6px 8px;border-color:#c9d2dc}.missing{min-height:95px}
.charts{break-inside:auto}.timeline{break-before:page}}
"""


def stability_section(s):
    windows = pairs((
        ("实测采样窗", number(s.get("sample_fps_count"), 0, "个")),
        ("采样窗低 1%", number(s.get("sample_low_1_fps"), 2, "FPS")),
        ("帧率中位数", number(s.get("fps_median"), 2, "FPS")),
        ("中位数 ±20% 内", number(s.get("fps_stability_pct"), 2, "%")),
        ("目标达标窗占比", number(s.get("sample_meet_pct"), 2, "%")),
        ("低帧采样窗", number(s.get("sample_low_count"), 0, "个")),
        ("最长连续低帧", number(s.get("low_streak_s"), 2, "秒")),
        ("低帧累计时长", number(s.get("low_total_s"), 2, "秒")),
        ("帧率变异系数", number(s.get("fps_cv_pct"), 2, "%")),
    ))
    text = ("按有效实测采样窗数统计，保留 0 FPS，缺测和模拟补点不计。"
            "至少有 100 个窗口时，取帧率最低的 1% 求算术均值，数量向上取整。"
            "达标指达到目标帧率的 95%。低帧时长只累计相邻两次都低于告警阈值的连续时段。")
    html = f"<h2>采样窗稳定性</h2>{windows}<p>{text}</p>"
    source = s.get("frame_source")
    if source not in ("sf", "external"):
        return html
    label = "外部导入的逐帧记录" if source == "external" else "前台图层逐帧间隔"
    frames = pairs((
        ("有效帧间隔", number(s.get("intervals"), 0, "个")),
        ("平均帧时间", number(s.get("frame_mean_ms"), 3, "ms")),
        ("P95 帧时间", number(s.get("p95_ms"), 3, "ms")),
        ("P99 帧时间", number(s.get("p99_ms"), 3, "ms")),
        ("逐帧 1% Low", number(s.get("low_1_fps"), 2, "FPS")),
        ("逐帧 0.1% Low", number(s.get("low_01_fps"), 2, "FPS")),
        ("超过目标帧预算", number(s.get("frame_budget_miss_pct"), 2, "%")),
        ("最长帧时间", number(s.get("frame_max_ms"), 3, "ms")),
    ))
    note = ("逐帧 Low 使用相应比例中最长帧间隔的平均值换算。"
            "1% 和 0.1% 分别需要至少 100 个和 1,000 个有效间隔。")
    if source == "external":
        frames += pairs((
            ("平均呈现帧率", number(s.get("frame_present_fps"), 3, "FPS")),
            ("导入偏移", number(s.get("frame_offset_s"), 3, "秒")),
            ("起点", number(s.get("frame_first_s"), 3, "秒")),
            ("终点", number(s.get("frame_last_s"), 3, "秒")),
            ("覆盖时长", number(s.get("frame_span_s"), 3, "秒")),
        ))
        note += "此处仅使用手动导入的实测帧数据，整屏采样曲线保持原样。"
    return html + f"<h2>{label}</h2>{frames}<p>{note}</p>"


def render(data):
    s,r,h = data["summary"],data["run"],data["hardware"]
    ios = s.get("ios_screen")
    model = h.get("market_name") or h.get("model") or (r["model"] if r["demo"] else None)
    title = safe(r["name"])
    stamp = datetime.fromtimestamp(r["started"]).strftime("%Y-%m-%d %H:%M:%S")
    status = "合成演示数据" if r["demo"] else "采集中快照" if r["live"] else "设备采集"
    if data.get("splice_count"):
        status += f' · 时间轴已拼接 {data["splice_count"]} 次'
    if s.get("simulated_samples"):
        status += f' · 含模拟补点 {s["simulated_samples"]} 个，统计含模拟值'
    elif data.get("has_simulated"):
        status += ' · 工程含模拟补点，当前选区未包含模拟点'
    cards = (("平均呈现帧率", "fps", 2, "FPS"), ("1% Low", "low_1_fps", 2, "FPS"),
             ("P99 帧时间", "p99_ms", 2, "ms"), ("平均放电功耗", "power_w", 3, "W"))
    if ios:
        connection = {"usb": "USB", "wifi": "Wi-Fi"}.get(s.get("ios_transport"), "连接方式未知")
        status += " · iOS 整屏 / " + connection
        cards = (("整屏平均帧率", "fps", 2, "FPS"), ("有效帧率读数", "fps_count", 0, "次"),
                 ("放电功率读数", "power_samples", 0, "次"), ("电池端平均功率估算", "power_w", 3, "W"))
    summary = "".join(f'<article><small>{label}</small><strong class="accent">'
                      f'{number(s[k],digits,unit)}</strong></article>' for label,k,digits,unit in cards)
    method = {"counted": "实计呈现帧", "estimated": "按速率估算", "mixed": "实计与估算并用"}
    details = pairs((
        ("累计前台时长",number(s["foreground_s"],2,"秒")),
        ("有效放电时长",number(s["seconds"],2,"秒")),
        ("放电能量",number(s["wh"] if s["seconds"] else None,5,"Wh")),
        ("每帧能耗",number(s["mj_per_frame"],2,"mJ")),
        ("能耗分母",method.get(s.get("energy_method"), "—")),
        ("能耗对应帧数",number(s.get("energy_frames"),2)),
        ("能耗对应时长",number(s.get("energy_seconds"),2,"秒")),
        ("采样完整率",number(s.get("sample_coverage"),2,"%")),
        ("估计缺样",number(s.get("sample_missing"),0,"次")),
        ("采样耗时 P95",number(s.get("latency_p95_ms"),2,"ms")),
        ("有效帧间隔数",s["intervals"]),("帧率样本覆盖率",number(s["fps_coverage"],1,"%")),
        ("目标达成率",number(s["meet_pct"],1,"%")),("帧率标准差",number(s["fps_std"],2,"FPS")),
        ("卡顿 / 严重卡顿",number(s["jank_total"],0)+" / "+number(s["big_jank_total"],0)),
        ("慢帧数量",number(s["slow_count"],0)),("帧记录缺失窗口",s["sf_gaps"]),
        ("内存缓存样本",s["cached_pss"]),("平均整机 CPU",number(s["cpu_pct"],1,"%")),
        ("平均 GPU",number(s["gpu_pct"],1,"%")),("应用 PSS 峰值",number(s["app_mem_max"],1,"MiB")),
        ("电池温度峰值",number(s["battery_c"],1,"°C")),
    ))
    hardware = pairs((
        ("设备",safe(model)), ("Android / API",safe(h.get("android"))+" / "+safe(h.get("api"))),
        ("处理器",safe(h.get("soc"))),("GPU",safe(h.get("gpu"))),
        ("CPU 规格",safe(h.get("clusters"))),("屏幕分辨率",safe(h.get("resolution"))),
        ("系统内存",number(h.get("ram_gb"),2,"GiB")),("满充容量",number(s["capacity_mah"],0,"mAh")),
        ("目标应用",escape(r["package"]) if r["package"] and re.fullmatch(
            r"[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+",r["package"]) else "跟随前台"),
        ("应用版本",escape(h["app_version"]) if isinstance(h.get("app_version"),str)
         and re.fullmatch(r"\d+(?:\.\d+){0,5}",h["app_version"]) else "—"),
        ("采样周期",number(r["interval"],1,"秒")),("平均系统亮度",number(s["brightness_pct"],2,"%")),
    ))
    labels = "".join(f'<span>{clock(m["t"])}　{safe(m["label"])}</span>' for m in data["marks"])
    rows = "".join(f'<tr><td>{clock(e["start"])}</td><td>{clock(e["end"])}</td>'
                   f'<td>{safe(e["name"])}</td><td>{int(e["count"])}</td></tr>' for e in data["events"])
    events = ('<table><thead><tr><th>开始</th><th>结束</th><th>类型</th><th>样本数</th></tr></thead>'
              f'<tbody>{rows}</tbody></table>' if rows else '<p>所选区间没有记录到异常事件。</p>')
    settings = pairs((meta[3],f'{data["profile"][k]} {meta[4]}') for k,meta in RULES.items())
    specs = IOS_PLOTS if ios else PLOTS
    if ios:
        specs += tuple(spec for spec in IOS_RESOURCES if any(
            numeric(point.get(key)) for point in data["points"] for key,_ in spec[2]))
    charts = "".join(plot(spec,data) for spec in specs) if data["points"] else ""
    supply = sum(p.get("charging") is True and p.get("is_foreground") is True for p in data["points"])
    inverted = sum(p.get("current_inverted") is True and p.get("is_foreground") is True for p in data["points"])
    polarity = (f"<p>{inverted} 个前台点的 BatteryManager 原始电流为正，手机明确报告断电放电。已按放电方向校正，原始电流保存在样本中。</p>" if inverted else "")
    coverage = f'{s["active"]} 个处于前台，{supply} 个前台点有外部供电。'
    policy = "目标达成率为呈现帧率达到目标值 95% 的有效样本占比。1% Low 按最慢 1% 的帧间隔均值换算，少于 100 个间隔时不计算。横线表示缺少有效数据。"
    if s.get("fps_method") == "counted":
        policy += "平均帧率采用连续有效窗口内的新呈现帧数除以对应时长。"
    elif s.get("fps_method") == "sampled":
        policy += "平均帧率为有效读数的算术平均。"
    policy += "每帧能耗只使用帧数与放电功率同时可用的时段。缺样数按轮询节奏与失败记录估计。"
    timeline = "前台时间轴"
    legend = "断点表示缺样或前台变化。绿色实线表示拼接处，琥珀色底表示模拟补点。"
    footer = "相邻有效前台放电样本按时间积分。整机功耗含屏幕、后台服务和采集开销。外接电源状态下的电池净电流无法代表整机输入功率。帧率差异仅供复核，不能单独证明插帧或上报异常。"
    if ios:
        coverage = f'{s["active"]} 个含有效响应，{supply} 个报告外部供电或充电。'
        policy = ("Core Animation 反映整屏合成活动，包含系统界面。选择应用仅限定进程资源读数。"
                  "整屏采样无法还原逐帧时间或每帧能耗。电池功率按新读数估算，空缺表示证据不足。")
        if s.get("ios_transport") == "usb":
            policy += "USB 有线采集期间禁用放电功率与能量估算。"
        timeline = "整屏时间轴"
        legend = "绿色实线表示拼接处。孤立点表示单次读数，不重复填充旧值。"
        if not data["points"]:
            coverage = "本区间仅含外部逐帧数据。"
            timeline = "采样范围"
            legend = "本区间未收到整屏或资源采样，未生成对应曲线。"
            events = "<p>缺少整屏采样，无法判断采样告警。</p>"
        footer = ("只在供电状态明确且连续、电池与主机时钟间隔一致的相邻更新之间按梯形法积分。"
                  "电池低频趋势包含采集和背景开销，不能用于预测续航，也不能据此判定插帧。")
        details = pairs((
            ("有效采集时长",number(s["foreground_s"],2,"秒")),
            ("有效放电时长",number(s["seconds"],2,"秒")),
            ("覆盖区间能量估算",number(s["wh"] if s["seconds"] else None,5,"Wh")),
            ("电池温度峰值",number(s["battery_c"],1,"°C")),
            ("整屏帧率最低值",number(s["fps_min"],2,"FPS")),
            ("整屏帧率最高值",number(s["fps_max"],2,"FPS")),
            ("帧率标准差",number(s["fps_std"],2,"FPS")),
            ("预期采样窗帧率覆盖率",number(s["fps_coverage"],1,"%")),
            ("采样完整率",number(s["sample_coverage"],2,"%")),
            ("估计缺样",number(s["sample_missing"],0,"次")),
        ))
        bundle = r.get("package")
        hardware = pairs((("设备",safe(model)), ("系统",safe(h.get("rom"))),
                          ("连接",connection), ("帧率采样范围","整屏 Core Animation"),
                          ("资源目标",escape(bundle) if bundle and valid_bundle_id(bundle) else "未指定")))
        resources = (("平均整机 CPU", "cpu_pct", "%"), ("平均 GPU", "gpu_pct", "%"),
                     ("整机最低空闲", "ios_free_min", "MiB"), ("平均已用内存", "mem_mb", "MiB"),
                     ("平均整机下行", "rx_kbs", "KiB/s"), ("平均整机上行", "tx_kbs", "KiB/s"),
                     ("应用 CPU · 单核为 100%", "app_cpu_pct", "%"),
                     ("应用 RSS 峰值", "app_rss_max", "MiB"),
                     ("应用物理占用峰值", "ios_footprint_max", "MiB"),
                     ("平均应用下行", "ios_app_rx_kbs", "KiB/s"),
                     ("平均应用上行", "ios_app_tx_kbs", "KiB/s"),
                     ("平均 GPU 渲染负载", "gpu_renderer_pct", "%"),
                     ("平均 GPU 分块负载", "gpu_tiler_pct", "%"),
                     ("平均应用收包", "ios_app_rx_pps", "包/s"),
                     ("平均应用发包", "ios_app_tx_pps", "包/s"),
                     ("平均应用磁盘读", "ios_read_kbs", "KiB/s"),
                     ("平均应用磁盘写", "ios_write_kbs", "KiB/s"))
        if any(numeric(s.get(key)) for _,key,_ in resources):
            details += pairs((title,number(s[key],2,unit)) for title,key,unit in resources
                             if numeric(s.get(key)))
        settings = pairs((RULES[k][3],f'{data["profile"][k]} {RULES[k][4]}')
                         for k in ("target_fps","fps_floor","temp_ceiling"))
    coverage = f'{len(data["points"])} 个采样点，其中 {coverage}' if data["points"] else coverage
    axis = "横轴为当前时间轴的分钟和秒。竖虚线代表场景标记。" if charts else ""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>PulseLab · {title}</title><style>{STYLE}</style></head><body><main>
<header><strong>Pulse<span>Lab</span>　<span>性能分析</span></strong>
<span class="status">{status}　/　会话 #{r["id"]}</span></header>
<h1>{title}</h1><p>{stamp} 开始　·　{clock(s["start"])} 至 {clock(s["end"])}　
·　{coverage}</p>
<div class="stats">{summary}</div>{details}{polarity}
<p>{policy}</p>{stability_section(s)}
<h2>设备与环境</h2>{hardware}
<h2>场景标记</h2><div class="tags">{labels or '<p>区间内未添加场景标记。</p>'}</div>
<h2 class="timeline">{timeline}</h2><p>{axis}{legend}</p>
<div class="charts">{charts}</div>
<h2>采集与告警阈值</h2>{settings}
<h2>异常记录</h2>{events}
<footer>{footer}此文件可离线阅读和打印。</footer>
</main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description="按会话与时段导出独立 HTML 性能报告")
    default = default_home() / "pulse.db"
    parser.add_argument("--db", type=Path, default=default, help="PulseLab SQLite 会话库")
    parser.add_argument("--id", type=int, required=True, help="会话编号")
    parser.add_argument("--start", type=float, default=0, help="起点秒数，包含边界")
    parser.add_argument("--end", type=float, help="终点秒数，包含边界")
    parser.add_argument("--output", "--out", "-o", type=Path, help="输出 HTML 文件路径")
    parser.add_argument("--force", action="store_true", help="覆盖同名 HTML 文件")
    args = parser.parse_args(argv)
    destination = args.output or Path("PulseLab-%d.html" % args.id)
    if destination.suffix.lower() not in (".htm",".html") or (
            destination.exists() and destination.samefile(args.db)):
        parser.error("请指定独立的 .html 输出文件")
    try:
        data = read_session(args.db, args.id, args.start, args.end)
        html = render(data)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w" if args.force else "x", encoding="utf-8") as f:
            f.write(html)
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        parser.error(str(exc))
    print(destination)
    return 0


if __name__ == "__main__":
    main()
