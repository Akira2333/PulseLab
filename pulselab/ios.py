"""USB and Wi-Fi iOS session adapter. No Apple or Python 3.12 dependency in the main process."""
import contextlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

from .analysis import battery_power
from .host import default_home, platform_name
from .insights import profile
from .ios_energy import (ALL_RESOURCE_LIMITS, LINKS, MAX_UPDATE_GAP, RESOURCE_LIMITS,
                         TARGET_LIMITS, coherent, valid_bundle_id, within)


PLATFORM = platform_name()
SETUP = "bash tools/ios_setup.sh" if PLATFORM == "macos" else "tools/ios_setup.ps1"
MANAGER = "访达" if PLATFORM == "macos" else "Apple Devices"
ERRORS = {
    "dependencies": f"请先运行 {SETUP} 安装或修复 iOS 采集组件",
    "network": f"iOS 无线服务不可用，请检查{MANAGER}、局域网发现及防火墙设置",
    "offline": f"未找到无线设备。请用{MANAGER}通过 USB 信任并启用 Wi-Fi 显示，然后解锁并拔线",
    "usb": f"iOS USB 服务不可用，请检查数据线和{MANAGER}是否识别设备",
    "usb_offline": f"未找到已信任的 USB 设备。请用数据线连接，在{MANAGER}和解锁的设备上确认信任",
    "lost": "iOS 连接已中断，采集已结束。请解锁后重新查找设备",
    "no_channels": "未取得电池、图形或系统资源数据，请检查配对、开发者模式、开发者映像和系统兼容性",
    "timeout": "iOS 服务响应超时，请检查配对、手机锁屏和连接状态",
    "protocol": "iOS 采集组件返回的数据无效，请检查安装或版本",
}
NO_POWER = "等待可信放电读数"
NO_FPS = "等待整屏帧率"
SCOPE = "iOS · 整屏"
LINK = LINKS["wifi"]
USB_NOTE = "USB 连接不统计放电功率，测功耗请改用 Wi-Fi 并断开供电"
NOTE = "Core Animation 整屏统计，非游戏原生帧率，无逐帧时间戳"


def _settings(options):
    if options is None:
        return None
    if not isinstance(options, dict) or set(options) - {"target_fps", "fps_floor"}:
        raise ValueError("iOS 仅支持目标帧率和低帧阈值")
    target = options.get("target_fps", 60)
    if type(target) is not int:
        raise ValueError("目标帧率应为整数")
    return profile({"fps_floor": min(50, target), **options})


def _known(value, lo, hi):
    return value if within(value, lo, hi) else None


def _flag(value):
    return value if type(value) is bool else None


def _usable_battery(packet):
    if not isinstance(packet, dict):
        return False
    if any(_flag(packet.get(key)) is not None for key in ("plugged", "charging")):
        return True
    return any(within(packet.get(key), low, high) for key, low, high in (
        ("ma", -30000, 30000), ("mv", 2000, 10000), ("level", 0, 100),
        ("temperature", -30, 100), ("capacity", 100, 50000), ("design", 100, 50000)))


class SampleBuilder:
    """Accept one worker tick, validate wire units and distinguish fresh values from polls."""
    def __init__(self, transport="wifi", bundle_id=""):
        self.transport = transport
        self.bundle_id = bundle_id
        self.limits = ALL_RESOURCE_LIMITS if bundle_id else RESOURCE_LIMITS
        self.seen = {}
        self.resources = {}
        self.resource_status = ""
        self.clock = -1.
        self.last_update = self.last_seen_at = None
        self.last_battery = self.last_frame = None
        self.last_supply = None, None
        self.epoch = 0
        self.frame_status = NO_FPS
        self.power_status = USB_NOTE if transport == "usb" else NO_POWER

    def sample(self, event, seq):
        t = event.get("at")
        if not within(t, 0, 1e9) or t <= self.clock:
            raise ValueError(ERRORS["protocol"])
        if self.clock >= 0 and t - self.clock > 3:
            self.epoch += 1
        self.clock = t
        frame_rx = _known(event.get("frame_rx"), max(0, t - 2.5), t)
        fps = _known(event.get("fps"), 0, 500)
        if frame_rx is None or (self.last_frame is not None and frame_rx <= self.last_frame):
            fps = None
        if fps is not None:
            self.last_frame = frame_rx
            self.frame_status = "整屏 Core Animation · 无逐帧数据"
        elif event.get("frame_state") == "unavailable":
            self.frame_status = "整屏 FPS 不可用，请检查 iOS 17.4+、开发者模式及开发者映像"
        elif self.last_frame is None or t - self.last_frame > 2.5:
            self.frame_status = NO_FPS

        p = dict(seq=seq, t=t, ios_sample=1, link=LINKS[self.transport], foreground=SCOPE, is_foreground=False,
                 sf_note=NOTE, fps=fps, warnings=[], alerts=[], power_w=None, charging=None,
                 plugged=None, current_ma=None, voltage_mv=None)
        if fps is not None:
            p["ios_frame_rx_s"] = frame_rx

        packet = event.get("battery")
        rx = _known(event.get("battery_rx"), max(0, t - 2.5), t)
        usable = _usable_battery(packet)
        if usable and rx is not None and (self.last_battery is None or rx > self.last_battery):
            self.last_battery = rx
            self._battery(p, packet, rx)
        elif event.get("battery_state") in ("unavailable", "missing") or (packet is not None and not usable):
            self.power_status = "未开放电池诊断，功耗不可用"
            self.epoch += 1
        elif self.last_battery is None or t - self.last_battery > 2.5:
            self.power_status = "等待新的电池报文"
            self.epoch += 1
        elif self.last_seen_at is not None and t-self.last_seen_at <= MAX_UPDATE_GAP:
            # A one-second ticker occasionally falls just before the next battery poll.
            # Copy only the cable state, never a previous power, voltage or FPS value.
            p["charging"], p["plugged"] = self.last_supply
        p["ios_power_epoch"] = self.epoch
        self._resources(event, t)
        p.update(self.resources)
        p["is_foreground"] = fps is not None or "ios_battery_rx_s" in p or bool(self.resources)
        if not p["is_foreground"]:
            p["error"] = "iOS 本周期未返回有效数据"
        if self.last_seen_at is not None:
            age = round(t - self.last_seen_at, 3)
            p["ios_battery_age_s"] = age
            if (age > MAX_UPDATE_GAP and p["power_w"] is None
                    and p["charging"] is False and p["plugged"] is False):
                self.power_status = "电池更新超时，等待新读数"
        if self.transport == "usb":
            self.power_status = USB_NOTE
            p["plugged"] = True
        return p

    def _resources(self, event, t):
        # DVT samples arrive on separate clocks. Never retain a repeated, stale or
        # future reading, or carry a target-only field into a system-only run.
        self.resources = {}
        packet = event.get("resources")
        if isinstance(packet, dict):
            available = (RESOURCE_LIMITS if event.get("target_state") in ("absent", "unavailable")
                         else self.limits)
            for key, maximum in available.items():
                pair = packet.get(key)
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    continue
                value, rx = pair
                if (within(value, 0, maximum) and within(rx, max(0, t - 2.5), t)
                        and rx > self.seen.get(key, -1)):
                    self.seen[key] = rx
                    self.resources[key] = value
        if self.bundle_id and event.get("target_state") == "absent":
            self.resource_status = "目标应用未运行，请手动打开后等待采样"
        elif self.bundle_id and event.get("target_state") == "unavailable":
            self.resource_status = "无法读取目标进程，请检查开发者服务"
        elif self.resources.keys() & TARGET_LIMITS.keys():
            self.resource_status = "已收到目标进程读数 · 帧率仍为整屏"
        elif event.get("system_state") == "unavailable":
            self.resource_status = "系统资源服务不可用"
        elif self.bundle_id:
            self.resource_status = "等待目标进程读数"
        elif self.resources:
            self.resource_status = "已收到系统读数"
        else:
            self.resource_status = "等待系统读数"

    def _battery(self, p, b, rx):
        plugged = True if self.transport == "usb" else _flag(b.get("plugged"))
        charging = _flag(b.get("charging"))
        if plugged is None and charging is False:
            charging = None
        self.last_supply = charging, plugged
        p.update(charging=charging, plugged=plugged, ios_battery_rx_s=rx)
        pct = _known(b.get("level"), 0, 100)
        if pct is not None:
            p["battery_pct"] = pct
        stamp = _known(b.get("updated"), 1, 1e12)
        discharging = charging is False and plugged is False
        if not discharging:
            self.epoch += 1
            self.power_status = ("外部供电，拔线并移除无线充电器"
                                 if charging or plugged else "供电状态不明")
        if stamp is None:
            self.epoch += 1
            self.last_update = self.last_seen_at = None
            if discharging:
                self.power_status = "设备未提供电池更新时间，无法确认功率新鲜度"
            return
        if stamp == self.last_update:
            if discharging:
                self.power_status = "等待电池刷新 · 不重复使用缓存功率"
            return

        last, last_rx = self.last_update, self.last_seen_at
        self.last_update, self.last_seen_at = stamp, rx
        p["ios_battery_updated_s"] = stamp
        for key, name, lo, hi in (("battery_c","temperature",-30,100), ("capacity_mah","capacity",100,50000),
                                   ("design_mah","design",100,50000)):
            value = _known(b.get(name), lo, hi)
            if value is not None:
                p[key] = value
        if p.get("capacity_mah") is not None:
            p["capacity_source"] = "iOS FullChargeCapacity · 未校准"
        if last is None or not coherent(stamp - last, rx - last_rx):
            self.epoch += 1
            if discharging:
                self.power_status = "已记电池基准，等待下一次有效更新"
            return
        p["ios_update_interval_s"] = round(stamp - last, 3)
        p["current_raw_ma"] = _known(b.get("ma"), -30000, 30000)
        p["voltage_mv"] = _known(b.get("mv"), 2000, 10000)
        if discharging and p["current_raw_ma"] is not None and p["current_raw_ma"] < 0:
            p["current_ma"] = p["current_raw_ma"]
            p["current_source"] = "iOS InstantAmperage · 电池端估算"
            p["power_w"] = battery_power(p)
        if p["power_w"] is not None:
            self.power_status = "电池端估算 · 更新间隔 %g 秒" % p["ios_update_interval_s"]
        else:
            self.epoch += 1
            if discharging:
                self.power_status = "电流、电压或放电方向不可用"


def locate(base):
    """Prefer bundled resources on macOS. The optional runtime stays outside the app."""
    roots = []
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        bundled = getattr(sys, "_MEIPASS", None)
        if bundled:
            roots.append(Path(bundled))
        exe_dir = Path(sys.executable).parent
        if exe_dir.parts[-2:] == ("Contents", "MacOS"):
            roots.append(exe_dir.parent / "Resources")
        # A missing resource must not run an arbitrary script beside Downloads/*.app.
    else:
        roots.append(Path(base))
        if Path(base).name.lower() == "dist":
            roots.append(Path(base).parent)
    for root in roots:
        script = root/"tools"/"ios_worker.py"
        if script.is_file():
            override = os.environ.get("PULSELAB_IOS_PYTHON")
            if override:
                python = Path(override).expanduser()
                if not python.is_absolute():
                    return None, script
            elif sys.platform == "darwin":
                python = default_home()/"ios-venv"/"bin"/"python3"
            else:
                python = root/"build"/"ios-venv"/"Scripts"/"python.exe"
            return python, script
    return None, None


def _device(data):
    fields = {}
    for key, pattern in (("id",r"ios-[0-9a-f]{16}"), ("model",r"[A-Za-z0-9 .,+()_-]{1,96}"),
                         ("version",r"[0-9.]{1,22}"), ("build",r"[A-Za-z0-9.]{0,32}")):
        value = data.get(key, "")
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError(ERRORS["protocol"])
        fields[key] = value
    transport = data.get("transport", "wifi")
    if not isinstance(transport, str) or transport not in LINKS:
        raise ValueError(ERRORS["protocol"])
    return dict(fields, transport=transport)


def _pump(pipe, packets, stop):
    try:
        while not stop.is_set():
            line = pipe.readline(16385)
            if not line or len(line) > 16384:
                break
            packet = json.loads(line.decode("utf-8"))
            if not isinstance(packet, dict):
                break
            packets.put_nowait(packet)
    except (OSError, ValueError, queue.Full):
        pass
    finally:
        try:
            packets.put_nowait(None)
        except queue.Full:
            pass


def _events(python, script, stop, device, transport="wifi", bundle_id=""):
    args = [str(python), "-I", "-B", "-X", "utf8", "-u", str(script)]
    args += ["stream", device] if device else ["scan"]
    args += ["--transport", transport]
    if bundle_id:
        args.append("--bundle-id=" + bundle_id)
    env = {k:v for k,v in os.environ.items() if not (k.startswith("_PYI_") or k.startswith("PULSELAB_"))}
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=str(script.parent), env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        packets = queue.Queue(maxsize=64)
        reader = threading.Thread(target=_pump, args=(process.stdout, packets, stop), daemon=True)
        reader.start()
        deadline = time.monotonic() + 30
        try:
            while not stop.is_set():
                if time.monotonic() > deadline:
                    raise RuntimeError(ERRORS["timeout"])
                try:
                    event = packets.get(timeout=.2)
                except queue.Empty:
                    continue
                if event is None:
                    reason = "usb" if transport == "usb" else "network"
                    raise RuntimeError(ERRORS["lost" if device else reason])
                kind = event.get("kind")
                if kind == "error":
                    raise RuntimeError(ERRORS.get(event.get("reason"), ERRORS["protocol"]))
                if kind == "done" and not device:
                    break
                if device:
                    deadline = time.monotonic() + (48 if kind == "connected" else 6)
                yield event
        finally:
            with contextlib.suppress(OSError):
                process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            reader.join(1)


class IOSMonitor:
    """One explicit scan or measurement at a time. No discovery on launch or in offline mode."""
    def __init__(self, base, store, enabled=True):
        self.base, self.store, self.enabled = base, store, enabled
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.devices = {}
        self.transport = "wifi"
        self.error = self.device = ""
        self.rid = None
        self.closed = False
        self._clear()

    def _clear(self):
        self.fps = self.power = self.level = self.age = None
        self.received_at = None
        self.frame_status = self.power_status = self.resource_status = ""
        self.resources = {}
        self.bundle_id = ""

    def state(self):
        with self.lock:
            python, script = locate(self.base)
            installed = bool(script and python and python.is_file())
            stale = self.received_at is not None and time.monotonic() - self.received_at > 2.5
            return dict(enabled=self.enabled, installed=installed, busy=self.thread is not None,
                        transport=self.transport, platform=PLATFORM, bundle_id=self.bundle_id,
                        resources={} if stale else self.resources,
                        resource_status="等待系统读数" if stale else self.resource_status,
                        devices=list(self.devices.values()), id=self.rid, device=self.device,
                        stopping=self.stop.is_set() and self.thread is not None,
                        fps=None if stale else self.fps, power_w=None if stale else self.power,
                        battery_pct=None if stale else self.level, battery_age_s=None if stale else self.age,
                        frame_status=NO_FPS if stale else self.frame_status,
                        power_status=NO_POWER if stale else self.power_status, error=self.error)

    def handle(self, op, d):
        with self.lock:
            if not self.enabled or self.closed:
                raise ValueError("离线模式或程序已关闭，iOS 采集未启用")
            if op == "ios-stop":
                if self.rid is None or type(d.get("id")) is not int or d["id"] != self.rid:
                    raise ValueError("iOS 会话已变更，请刷新后再试")
                self.stop.set()
                return True
            if op not in ("ios-scan", "ios-start"):
                raise ValueError("未知 iOS 指令")
            if self.thread is not None:
                raise ValueError("iOS 正在查找设备或采集，请稍候")
            python, script = locate(self.base)
            if not script or not python or not python.is_file():
                raise ValueError(ERRORS["dependencies"])
            transport = d.get("transport", "wifi" if op == "ios-scan" else self.transport)
            if not isinstance(transport, str) or transport not in LINKS:
                raise ValueError("请选择 USB 或 Wi-Fi")
            device = None
            if op == "ios-start":
                key = d.get("device")
                name = d.get("name", "")
                bundle_id = d.get("bundle_id", "")
                if not valid_bundle_id(bundle_id):
                    raise ValueError("请输入有效的 iOS Bundle ID，或留空仅采集整机")
                settings = _settings(d.get("profile"))
                if not isinstance(key, str) or key not in self.devices:
                    raise ValueError("请先查找并选择已配对的 iOS 设备")
                from .projects import _text
                if not isinstance(name, str) or len(name.strip()) > 70:
                    raise ValueError("测试名请使用不超过 70 个可见字符")
                _text(name.strip(), 70)
                device = self.devices[key]
                if device["transport"] != transport or self.transport != transport:
                    raise ValueError("连接方式已变更，请重新查找 iOS 设备")
                default_name = "USB 测试" if transport == "usb" else "无线测试"
                self.rid = self.store.start("[iOS 整屏] " + (name.strip() or default_name),
                                            device["model"], key, bundle_id, 1, profile=settings)
                self.device = key
            else:
                self.devices = {}
                self.transport = transport
            self.stop.clear()
            self.error = ""
            self._clear()
            if device:
                self.bundle_id = bundle_id
                self.resource_status = "等待系统读数"
                self.frame_status = NO_FPS
                self.power_status = USB_NOTE if transport == "usb" else NO_POWER
            self.thread = threading.Thread(target=self._collect, args=(python,script,device), daemon=True)
            try:
                self.thread.start()
            except Exception:
                if self.rid is not None:
                    self.store.finish(self.rid)
                self.thread = self.rid = None
                self.device = ""
                raise
            return self.rid if device else self.state()

    def _collect(self, python, script, device):
        rid = self.rid
        builder = SampleBuilder(self.transport, self.bundle_id)
        seq = 0
        connected = False
        problem = ""
        try:
            target = {"bundle_id": self.bundle_id} if self.bundle_id else {}
            events = _events(python, script, self.stop, self.device, self.transport, **target)
            with contextlib.closing(events) as stream:
                for event in stream:
                    if self.stop.is_set():
                        break
                    kind = event.get("kind")
                    if not device and kind == "device":
                        found = _device(event)
                        if found["transport"] != self.transport:
                            raise ValueError(ERRORS["protocol"])
                        with self.lock:
                            self.devices[found["id"]] = found
                    elif device and kind == "connected" and not connected:
                        if _device(event) != device:
                            raise RuntimeError("设备信息变化，请重新查找 iOS 设备")
                        self.store.hardware(rid, dict(brand="Apple", model=device["model"],
                                            market_name=device["model"], rom=("iOS " + device["version"] +
                                            " " + device["build"]).strip()))
                        connected = True
                    elif connected and kind == "sample":
                        p = builder.sample(event, seq)
                        self.store.append(rid, seq, p)
                        seq += 1
                        with self.lock:
                            self.received_at = time.monotonic()
                            self.fps, self.power = p["fps"], p["power_w"]
                            self.level = p.get("battery_pct")
                            self.age = p.get("ios_battery_age_s")
                            self.frame_status = builder.frame_status
                            self.power_status = builder.power_status
                            self.resource_status = builder.resource_status
                            self.resources = builder.resources
                    else:
                        raise ValueError(ERRORS["protocol"])
            if not device and not self.devices:
                problem = ERRORS["usb_offline" if self.transport == "usb" else "offline"]
        except (RuntimeError, ValueError) as exc:
            problem = str(exc)[:170]
        except Exception:
            problem = "iOS 采集组件启动或数据写入失败，请检查安装和本机存储"
        finally:
            if rid is not None:
                try:
                    self.store.finish(rid)
                except Exception:
                    problem = "无法保存 iOS 会话摘要，请检查本机存储"
            with self.lock:
                if not device and problem:
                    self.devices = {}
                self.error = "" if self.stop.is_set() and not problem else problem
                self.thread = self.rid = None
                self.device = ""
                self._clear()

    def close(self):
        with self.lock:
            self.closed = True
            self.stop.set()
            worker = self.thread
        if worker:
            worker.join(8)
