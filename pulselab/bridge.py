"""ADB bootstrap and signed HTTP transport. No unauthenticated network discovery."""
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import subprocess
import threading
import time

from .analysis import numeric
from .adb import check_package
from .local_monitor import Activation, PACKAGE


def peer_package(override=None):
    if override is None:
        return PACKAGE
    value = check_package(override)
    if "." not in value:
        raise ValueError("请传入完整 Android applicationId")
    return value


def check_peer_sample(data, role):
    """Require a real v1 sensor envelope from independently implemented agents."""
    if (not isinstance(data, dict) or data.get("ok") is not True or
            type(data.get("protocol")) is not int or data["protocol"] != 1 or
            data.get("role") != role or type(data.get("elapsed_ms")) is not int or
            not 0 <= data["elapsed_ms"] < 2**63):
        raise ValueError("自研 APP 的 /sample 应返回 ok=true、protocol=1、匹配的 role 和整数 elapsed_ms")
    return data


def adb_path(base):
    candidates = [os.getenv("PULSELAB_ADB"), base/"platform-tools"/"adb.exe", base/"adb.exe"]
    try:
        configured = Path((base/"adb-path.txt").read_text(encoding="utf-8-sig").strip())
        if configured.is_absolute() and configured.name.lower() == "adb.exe":
            candidates.append(configured)
    except (OSError, ValueError):
        pass
    candidates.append(shutil.which("adb"))
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.getenv(env):
            candidates.append(Path(os.getenv(env))/"platform-tools"/"adb.exe")
    candidates.append(Path(os.getenv("LOCALAPPDATA","."))/"Android/sdk/platform-tools/adb.exe")
    return next((str(p) for p in candidates if p and Path(p).is_file()), "adb")


def private_ip(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in ipaddress.IPv4Network(net) for net in
               ("10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12")):
        raise ValueError("仅限局域网 IPv4 地址")
    return str(ip)


def wireless(adb, address, code):
    ip, _, port = address.partition(":")
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("请输入手机无线调试界面显示的 IP:端口")
    endpoint = private_ip(ip)+":"+str(int(port))
    if code and not (code.isascii() and code.isdigit() and len(code)==6):
        raise ValueError("配对码应为六位数字")
    args = [adb.path, "pair" if code else "connect", endpoint]
    result = subprocess.run(args, input=code+"\n", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace", timeout=20,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    msg = result.stdout.replace(code,"******") if code else result.stdout
    if result.returncode or not any(s in msg.lower() for s in ("successfully paired", "connected to")):
        raise ValueError(msg.strip() or "无线调试连接失败")
    return msg.strip()


def digest(token, data):
    return hmac.new(token.encode(), data, hashlib.sha256).hexdigest()


class Bridge:
    def __init__(self, adb, serial, android_agent=None):
        self.adb, self.serial = adb, serial
        self.package = peer_package(android_agent)
        self.external = android_agent is not None
        self.token = secrets.token_hex(32)
        self.usb = self.ip = None
        self.retry = 0
        self.role, self.link = "monitor", "ADB"
        self.error = ""
        self.verified = False
        self.activation = Activation()
        self.last_sensor_ms = self.last_sensor_at = None
        self.mutex = threading.RLock()

    def close(self):
        with self.mutex:
            if self.usb:
                try:
                    self.adb.run(self.serial, "forward", "--remove", "tcp:"+str(self.usb), timeout=2)
                except Exception:
                    pass
            self.usb = self.ip = None
            self.verified = False
            self.activation = Activation()
            self.link = "ADB"

    def connect(self, role="monitor", requested=False):
        if role not in ("monitor", "camera"):
            raise ValueError("无效的手机角色")
        with self.mutex:
            self.close()
            self.role = role
            self.last_sensor_ms = self.last_sensor_at = None
            self.error, self.retry = "", 0
            try:
                if "package:" not in self.adb.shell(self.serial,"pm path "+self.package):
                    self.error = "未安装 "+self.package+"，可使用基础 ADB 采集"
                    return
                self.token = secrets.token_hex(32)
                cmd = ("am start -n "+self.package+"/.PairActivity --es token " +
                       self.token + " --es role " + role)
                if requested:
                    cmd += " --ez requested true"
                reply = self.adb.shell(self.serial, cmd)
                if "Error" in reply or "Exception" in reply:
                    raise RuntimeError("请解锁手机并确认已安装匹配版本")
                self.usb = int(self.adb.run(self.serial, "forward", "tcp:0", "tcp:39861"))
                for attempt in range(10):
                    try:
                        result = self._get("127.0.0.1", self.usb, "/sample", 1)
                        break
                    except Exception:
                        if attempt == 9:
                            raise
                        time.sleep(.25)
                self.link = "ADB 隧道"
                self.verified = True
                try:
                    self.ip = private_ip(result.get("ip"))
                except (ValueError, TypeError):
                    pass
                if self.ip and role=="monitor":
                    self.request("/sample")
            except Exception as e:
                self.close()
                self.error = ("握手失败 · "+str(e)).replace(self.token, "***")[:180]

    def _get(self, host, port, path, timeout):
        nonce = secrets.token_hex(16)
        signature = digest(self.token, (path+"\n"+nonce).encode())
        c = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            c.request("GET", path, headers={"X-Nonce":nonce, "X-Signature":signature,
                                           "Connection":"close"})
            response = c.getresponse()
            body = response.read(800001)
            if len(body) > 800000:
                raise ValueError("手机端返回内容超过 800000 字节")
            wanted = digest(self.token, nonce.encode()+body)
            if not hmac.compare_digest(wanted, response.getheader("X-Signature", "")):
                raise ValueError("消息签名无效")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("手机端响应须为 JSON 对象")
            if response.status != 200 or data.get("ok") is False:
                raise RuntimeError(data.get("error") or "手机端拒绝请求")
            if self.external and path.partition("?")[0] == "/sample":
                check_peer_sample(data, self.role)
            return data
        finally:
            c.close()

    def local_ticket(self):
        with self.mutex:
            if self.external:
                raise RuntimeError("自研模式不启动原版手机采样器")
            if not self.verified or not self.usb or self.role != "monitor":
                raise RuntimeError("请先配对")
            return self._get("127.0.0.1",self.usb,"/local/activate",2)

    def request(self, path):
        with self.mutex:
            if not self.usb:
                raise RuntimeError(self.error or "手机端尚未握手")
            # Camera images stay in the ADB tunnel even on trusted Wi-Fi.
            if self.ip and self.role=="monitor" and time.monotonic() >= self.retry:
                try:
                    data = self._get(self.ip,39862,path,.6)
                    self.link, self.error = "局域网", ""
                    self.verified = True
                    return data
                except Exception:
                    self.retry = time.monotonic()+25
            try:
                data = self._get("127.0.0.1", self.usb, path, 1.8)
            except Exception:
                if path.startswith("/sample"):
                    self.verified = False
                    self.link, self.error = "ADB", "手机监测服务无响应，请在手机启动监测或重新握手"
                raise
            self.verified = True
            if path.startswith("/sample") and data.get("ip") != self.ip:
                try:
                    self.ip = private_ip(data.get("ip"))
                    self.retry = 0
                except (TypeError, ValueError):
                    self.ip = None
            self.link, self.error = "ADB 隧道", ""
            return data

    def enrich(self, p, interval=None):
        p["link"] = "ADB"
        p["current_source"] = "sysfs" if numeric(p.get("current_ma")) else None
        if not self.usb or self.role != "monitor":
            return
        try:
            remote = self.send_metrics(p, interval) if interval else self.send_metrics(p)
        except Exception:
            self.error = "下位机无响应，使用 ADB 数据，请重新握手"
            return
        p["link"] = self.link
        stamp = remote.get("elapsed_ms")
        if numeric(stamp):
            now = time.monotonic()
            if stamp != self.last_sensor_ms:
                self.last_sensor_ms, self.last_sensor_at = stamp, now
            p["sensor_elapsed_ms"] = stamp
            p["sensor_age_s"] = round(now-self.last_sensor_at, 3)
            p["sensor_stale"] = p["sensor_age_s"] > 1.6
            if p["sensor_stale"]:
                return
        adb_status = p.get("battery_status")
        phone_status = remote.get("battery_status")
        if numeric(phone_status) and adb_status != 2:
            p["battery_status"] = phone_status
        for key in ("voltage_mv","battery_pct","battery_c","charge_mah","capacity_mah",
                    "avg_current_ma","remaining_wh","available_mb",
                    "refresh_hz","light_lux","pressure_hpa","accel_ms2","thermal_status",
                    "ambient_c","humidity_pct","gyro_rads","proximity_cm","magnetic_ut"):
            if numeric(remote.get(key)):
                p[key] = remote[key]
        if numeric(remote.get("capacity_mah")):
            p["capacity_source"] = remote.get("capacity_source") or "Android"
        for key in ("rx_kbs","tx_kbs"):
            if not numeric(p.get(key)) and numeric(remote.get(key)):
                p[key] = remote[key]
                p["traffic_source"] = "TrafficStats"
        # If either source detects external power, exclude the point.
        if remote.get("battery_simulated"):
            p["battery_simulated"] = True
        if remote.get("plugged"):
            p["charging"] = True
        if type(remote.get("charging")) is bool and p.get("charging") is not True:
            p["charging"] = remote["charging"]
        # Some ROMs report positive discharge.
        # Re-evaluate the raw value after merging BOTH power sources. Older agents
        # only send current_ma. Never infer unplugged status from the sign alone.
        raw = remote.get("current_raw_ma", remote.get("current_ma"))
        if numeric(raw):
            discharging = (p.get("charging") is False and remote.get("charging") is False
                           and adb_status in (None, 3) and phone_status == 3
                           and not p.get("plugged") and not p.get("battery_simulated"))
            inverted = bool(discharging and .01 <= raw <= 30000)
            p.update(current_source="BatteryManager", current_raw_ma=raw,
                     current_ma=-raw if inverted else raw, current_inverted=inverted)

    def send_metrics(self,p,interval=None):
        overlay = (("fps","fps"),("cpu","cpu_pct"),("ft","frame_ms"),("low","low_1_fps"),
                   ("gpu","gpu_pct"),("appcpu","app_cpu_pct"),("pss","app_mem_mb"),
                   ("brightness","brightness_pct"))
        query = "&".join("%s=%.2f"%(k,p[f]) for k,f in overlay
                         if numeric(p.get(f)))
        path = "/sample?"+(query or "empty=1")
        if interval:
            path += "&hold="+str(min(6500,max(1800,int(interval*1000)+1500)))
        package = p.get("foreground")
        if (isinstance(package, str) and re.fullmatch(r"[A-Za-z][\w.]*", package, re.ASCII)
                and len(path)+5+len(package)<=180):
            path += "&pkg="+package
        return self.request(path)
