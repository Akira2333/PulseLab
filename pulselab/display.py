"""White-window brightness sweeps. No global settings writes or forced wake/unlock."""
import copy
import json
import re
import threading
import time

from .analysis import battery_power
from .display_curve import summarize_stage
from .metrics import parse_battery
from .adb import check_package

COMPONENT = "io.pulselab.agent/.WhiteActivity"
READ = ("dumpsys battery; dumpsys activity " + COMPONENT +
        " | grep 'PULSEWHITE level='")
MARK = re.compile(r"PULSEWHITE level=(-?\d+) current=(-?\d+) active=([01])")


def battery(text):
    p = parse_battery(text, "")
    if p.get("battery_simulated") or p.get("charging") is not False or p.get("battery_status") != 3:
        raise ValueError("未确认电池放电，请拔掉 USB 和其他电源，保持无线 ADB 连接")
    return p


def reading(text, level):
    p = battery(text)
    rows = MARK.findall(text)
    if len(rows) != 1 or rows[0][2] != "1" or int(rows[0][0]) != level:
        raise ValueError("白屏档位或前台焦点无法确认，已中止。请检查配套 APK 并关闭遮挡窗口")
    raw = int(rows[0][1])
    ma = raw / 1000.0 if 0 < abs(raw) <= 30000000 else None
    p["current_ma"] = -abs(ma) if ma else None
    return dict(current_raw_ma=ma, voltage_mv=p.get("voltage_mv"), power_w=battery_power(p),
                battery_pct=p.get("battery_pct"), battery_c=p.get("battery_c"), active=True,
                charging=False,battery_status=3,plugged=False)


def settings(d):
    levels, warm, count = d.get("levels"), d.get("warm",14), d.get("count",32)
    if (not isinstance(levels,list) or not 2 <= len(levels) <= 12 or
            any(type(n) is not int or not 1 <= n <= 100 for n in levels) or
            sorted(set(levels)) != levels):
        raise ValueError("请提供 2 至 12 个从小到大且不重复的整数档位，范围 1 到 100")
    if type(warm) is not int or type(count) is not int or not 3<=warm<=25 or not 10<=count<=40:
        raise ValueError("每档预热 3 至 25 秒，采集 10 至 40 个样本")
    return dict(levels=levels,warm=warm,count=count)


class Sweep:
    def __init__(self, adb, home, package=None):
        self.adb, self.home = adb, home
        self.component = check_package(package)+"/.WhiteActivity" if package else COMPONENT
        self.read_command = READ.replace(COMPONENT, self.component)
        self.lock = threading.RLock()
        self.thread = None
        self.serial = None
        self.cancel = threading.Event()
        self.info = dict(active=False,phase="等待测试",stages=[])

    def state(self, full=False):
        with self.lock:
            return {k:copy.deepcopy(v) for k,v in self.info.items() if full or k != "samples"}

    def update(self, **values):
        with self.lock:
            self.info.update(values)

    def start(self, serial, model, options):
        config = settings(options)
        with self.lock:
            if self.serial:
                raise ValueError("请先结束已有屏幕测试")
            self.serial = serial
            self.cancel.clear()
            self.info = dict(schema="pulselab.white/1",active=True,model=model,
                started=time.time(),phase="核对供电",stages=[],samples=[],**config)
            self.thread = threading.Thread(target=self.loop, daemon=True)
            self.thread.start()
        return True

    def set_level(self, level):
        msg = self.adb.shell(self.serial,"am start -W -n %s --ei level %d" % (self.component,level),timeout=7)
        if any(x in msg for x in ("Exception", "Error", "Permission Denial", "does not exist")):
            raise ValueError("无法开启全白窗口，请在设备管理中安装或更新配套 APK")

    def loop(self):
        info = self.info
        opened = False
        try:
            battery(self.adb.shell(self.serial,"dumpsys battery"))
            for level in info["levels"]:
                if self.cancel.is_set():
                    break
                self.update(phase="全白预热",level=level,index=0,watts=None)
                opened = True
                self.set_level(level)
                start = time.monotonic()
                if self.cancel.wait(info["warm"]):
                    break
                points = []
                for i in range(info["count"]):
                    if self.cancel.is_set():
                        break
                    tick = time.monotonic()
                    if tick-start>78:
                        raise ValueError("无线连接延迟过高，已结束本次白屏")
                    p = reading(self.adb.shell(self.serial,self.read_command,timeout=5),level)
                    p.update(t=round(time.monotonic()-start,3),level=level)
                    points.append(p)
                    with self.lock:
                        info["samples"].append(p)
                        self.update(index=i+1,watts=p["power_w"],phase="测量中")
                    if i>=3 and not any(x["power_w"] for x in points):
                        raise ValueError("设备未提供有效的电池电流或电压")
                    if i+1<info["count"]:
                        self.cancel.wait(max(.02,tick+1-time.monotonic()))
                if self.cancel.is_set():
                    break
                result = summarize_stage(points)
                with self.lock:
                    base = info["stages"][0]["value"] if info["stages"] else result["value"]
                    value = result["value"]
                    delta = round(value-base,5) if value is not None and base is not None else None
                    info["stages"].append(dict(level=level,delta=delta,**result))
            self.update(phase="已停止" if self.cancel.is_set() else "测试结束")
        except Exception as exc:
            self.update(phase="测试中断",error=str(exc)[:240])
        finally:
            if opened:
                try:
                    self.set_level(-1)
                except Exception:
                    self.update(recovery="无法确认窗口关闭。请点按手机退出，窗口也将在最近一次调档后 90 秒内自动关闭。")
            with self.lock:
                info.update(active=False,finished=time.time())
                if info["samples"]:
                    try:
                        folder = self.home / "display"
                        folder.mkdir(exist_ok=True)
                        name = "white-%d.json" % int(info["started"]*1000)
                        info["archive"] = str(folder / name)
                        (folder / name).write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding="utf8")
                    except OSError:
                        info.pop("archive",None)
                        info["archive_error"]="自动归档失败，请手动导出"
                self.serial = None

    def close(self):
        self.cancel.set()
        if self.thread:
            self.thread.join(15)

def validate_point(p,level,warm):
    """Shared voltage/current validation for both generations of display archives."""
    import math
    if (not isinstance(p,dict) or p.get("level")!=level or p.get("active") is not True
            or p.get("charging") is not False or p.get("battery_status")!=3
            or p.get("is_foreground",True) is not True
            or any(p.get(k,False) is not False for k in ("simulated","battery_simulated","plugged","external_connected","error","stale"))
            or type(p.get("t")) not in (int,float) or not warm<=p["t"]<100):
        raise ValueError("样本供电、档位、焦点或时间无效")
    row=dict(level=level,active=True,charging=False,battery_status=3)
    for key in ("t","current_raw_ma","voltage_mv","battery_pct","battery_c"):
        v=p.get(key)
        if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or abs(v)>100000):
            raise ValueError("样本数字超出范围")
        row[key]=v
    raw=row["current_raw_ma"]
    row["power_w"]=battery_power(dict(row,current_ma=-abs(raw) if raw else None))
    return row


def review(d):
    """Recompute complete stages from raw current and voltage. Ignore supplied chart values."""
    if (d.get("schema")!="pulselab.white/1" or d.get("active") is not False
            or not isinstance(d.get("model"),str) or len(d["model"])>128
            or type(d.get("started")) not in (int,float) or not 0<d["started"]<1e11):
        raise ValueError("不是已停止的白屏归档")
    cfg = settings(d)
    samples = d.get("samples")
    if not isinstance(samples,list) or not 0<len(samples)<=len(cfg["levels"])*cfg["count"]:
        raise ValueError("归档样本数无效")
    stages, clean = [], []
    for i,p in enumerate(samples):
        level=cfg["levels"][i//cfg["count"]]
        row=validate_point(p,level,cfg["warm"])
        clean.append(row)
        if len(clean)%cfg["count"]==0:
            r=summarize_stage(clean[-cfg["count"]:])
            base=stages[0]["value"] if stages else r["value"]
            delta=round(r["value"]-base,5) if r["value"] is not None and base is not None else None
            stages.append(dict(level=level,delta=delta,**r))
    return dict(schema=d["schema"],active=False,started=d["started"],model=d["model"],samples=clean,
                phase="已重新计算" if len(stages)==len(cfg["levels"]) else "未完成 · 仅重算完整档位",
                stages=stages,**cfg)
