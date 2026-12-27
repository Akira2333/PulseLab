"""Read UPRtek MK550T luminance via a short-lived, x86-only Windows SDK process."""
import contextlib
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading


# Only the reviewed, local SDK revision. The application never downloads or redistributes DLLs.
SDK_FILES = {
    "mkusb.dll": "88e9b70909d153945ce420ca0f76f91f1bd319e7d5b090458d812cf1679bc1dd",
    "SiUSBXp.dll": "4cb634e37c2622afbcddf706868f4e992db59b7bbb6f99820ec636307f833c32",
    "libusb-1.0.dll": "c855e5864de224cfdb4babe28a692440836feeaf200ce86786b313409a84653e",
    "vcruntime140.dll": "a9d7732a3c3de09f0601a7fa2555093dcb49f08e2fc62a86091461f0f38393ed",
}
ID_PATTERN = re.compile(r"mk-[0-9a-f]{16}")
_ACCESS = threading.Lock()
MESSAGES = {
    "init": "仪表 SDK 初始化失败，请确认 USBXpress 驱动和仪器 PC 模式",
    "scan": "光谱仪枚举不完整，请重新连接设备",
    "serial": "无法获取可靠的光学序列号",
    "offline": "已选 MK550T 离线或已更换，请重新连接",
    "changed": "光学序列号变化或读取失败，已拒绝本次读数",
    "model": "未确认亮度型 MK550T，无法将结果作为屏幕亮度",
    "open": "无法打开仪表，请关闭其他测量软件后重试",
    "capture": "MK550T 自动曝光失败，请检查测量距离、遮光和 PC 模式",
    "channel": "MK550T 未返回完整的 XYZ 读数",
    "library": "无法加载 MK550T x86 SDK 或依赖运行库",
    "duplicate": "设备标识重复，请只连接一台 MK550T",
    "native": "MK550T 原生采集进程异常，请检查 SDK 和 USB 驱动",
}


class MeterError(RuntimeError):
    """User-safe error. Never forward raw native stdout or stderr to the UI."""


def _paths():
    if os.name != "nt":
        raise MeterError("MK550T 采集仅支持 Windows")
    directory = os.environ.get("PULSELAB_MK550T_SDK")
    if not directory:
        raise MeterError("请设置 PULSELAB_MK550T_SDK 指向本机 MeterSDK 的绝对目录")
    sdk = Path(directory)
    if not sdk.is_absolute() or str(sdk).startswith("\\\\"):
        raise MeterError("请使用本机 MeterSDK 的绝对目录")
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
        # Prefer the bundled source to a same-name file next to the executable.
        candidates = [Path(getattr(sys, "_MEIPASS", root)),root]
        if root.name.lower() == "dist":
            candidates.append(root.parent)
    else:
        candidates = [Path(__file__).resolve().parents[1]]
    source = next((p/"tools"/"mk550_host.cs" for p in candidates if (p/"tools"/"mk550_host.cs").is_file()),None)
    if not source:
        raise MeterError("缺少 tools/mk550_host.cs，请保留完整的 PulseLab 安装目录")
    compiler = Path(os.environ["SYSTEMROOT"])/"Microsoft.NET"/"Framework"/"v4.0.30319"/"csc.exe"
    if not compiler.is_file():
        raise MeterError("缺少 Windows .NET Framework 4.x 的 32 位 C# 编译器")
    for name, fingerprint in SDK_FILES.items():
        f = sdk/name
        if not f.is_file():
            raise MeterError("缺少 MK550T 依赖 "+name+"，请设置 PULSELAB_MK550T_SDK 指向现有 MeterSDK 目录")
        if f.stat().st_size > 8*1024*1024 or hashlib.sha256(f.read_bytes()).hexdigest() != fingerprint:
            raise MeterError("MK550T 运行库版本与已核验版本不一致，请使用 CalWoman 0.5.0 的原始 MeterSDK")
    return sdk, source, compiler


class _Host:
    """Per-call process lifetime. No vendor code or calibration state enters Python."""
    def __init__(self):
        self.process = None
        self.guard = threading.Lock()
        self.cancelled = False
        self.sdk = False

    def close(self):
        with self.guard:
            self.cancelled = True
            if self.process is not None and self.process.poll() is None:
                with contextlib.suppress(OSError):
                    self.process.kill()

    def _run(self,args,folder,deadline,building=False):
        env = {k:v for k,v in os.environ.items() if k.upper() in (
            "SYSTEMROOT","WINDIR","USERPROFILE","LOCALAPPDATA","APPDATA","PROGRAMDATA","PROGRAMFILES",
            "PROGRAMFILES(X86)","PROCESSOR_ARCHITECTURE","SYSTEMDRIVE")}
        root = os.environ["SYSTEMROOT"]
        env.update(TEMP=str(folder),TMP=str(folder),PATH=os.pathsep.join((str(Path(root)/"System32"),root)))
        with self.guard:
            if self.cancelled:
                raise MeterError("仪表会话已结束")
            self.process = process = subprocess.Popen(
                list(map(str,args)), shell=False, cwd=str(folder), env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            with process:
                try:
                    stdout,stderr = process.communicate(timeout=deadline)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                    raise MeterError("MK550T 采集超时，已停止独立进程")
        finally:
            with self.guard:
                self.process = None
        if self.cancelled:
            raise MeterError("仪表会话已结束")
        if process.returncode or stderr.strip():
            if building:
                raise MeterError("无法准备 MK550T 隔离程序，请检查 .NET Framework 4.x 及目录写入权限")
            code = stderr[:48].decode("ascii","ignore").strip()
            key = code.partition("-")[0] if re.fullmatch(r"[a-z]+(?:-[0-9]+){0,2}",code) else ""
            raise MeterError(MESSAGES.get(key,MESSAGES["native"]))
        if len(stdout)>8192:
            raise MeterError("MK550T 返回内容超出限制")
        return "" if building else stdout.decode("ascii")

    def __call__(self,action,serial):
        self.sdk = False
        sdk,source,compiler = _paths()
        self.sdk = True
        # Compile project-owned code only. Keep generated executables out of the SDK.
        with tempfile.TemporaryDirectory(prefix="pulselab-mk550-") as directory:
            folder=Path(directory)
            exe=folder/"mk550_host.exe"
            self._run([compiler,"/nologo","/noconfig","/r:System.dll","/platform:x86","/target:exe",
                       "/optimize+","/out:"+str(exe),source],folder,10,building=True)
            args=[exe,sdk,action]
            if action!="list":
                args.append(serial)
            return self._run(args,folder,20 if action=="read" else 7)


def _ports(text):
    found=[]
    for line in text.splitlines():
        tag,sep,key=line.partition("\t")
        if tag!="PORT" or not sep or not ID_PATTERN.fullmatch(key) or key in found or len(found)>=64:
            raise MeterError("MK550T 设备列表无效，请检查 USB 连接和 SDK 版本")
        found.append(key)
    return found


def _nits(text,serial):
    lines=text.splitlines()
    fields=lines[0].split("\t") if len(lines)==1 else []
    if len(fields)!=6 or fields[:3]!=["XYZ",serial,"MK550T"] or not ID_PATTERN.fullmatch(serial):
        raise MeterError("MK550T 读数格式错误或仪表身份变化")
    if any(not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?",v) for v in fields[3:]):
        raise MeterError("MK550T 返回无效的 XYZ 数值")
    x,y,z=map(float,fields[3:])
    if not all(math.isfinite(v) and 0<=v<=100000 for v in (x,y,z)) or not .001<=y<=5000:
        raise MeterError("XYZ 无效或亮度超出 MK550T 的 0.001 至 5000 cd/m² 量程")
    return y


class Meter:
    """One measurement series, locked to the optical identity selected at enumeration."""
    def __init__(self,invoke=None,serial=None):
        self._invoke=invoke if invoke is not None else _Host()
        self._serial=serial or os.environ.get("PULSELAB_MK550T_ID","")
        self._ports=[]
        self._closed=False

    def _call(self,action,serial=""):
        if self._closed:
            raise MeterError("仪表会话已结束")
        try:
            text=self._invoke(action,serial)
        except MeterError:
            raise
        except Exception:
            raise MeterError(MESSAGES["native"]) from None
        if self._closed:
            raise MeterError("仪表会话已结束")
        if not isinstance(text,str) or len(text)>8192:
            raise MeterError("仪表返回数据无效")
        return text

    def _choose(self):
        self._ports=[]
        self._ports=_ports(self._call("list"))
        if not self._ports:
            raise MeterError("未检测到 MK550T，请检查 USB 数据线、PC 模式及 USBXpress 驱动")
        if self._serial:
            if self._serial not in self._ports:
                raise MeterError(MESSAGES["offline"])
        elif len(self._ports)>1:
            raise MeterError("发现多台仪表，请仅连接一台或指定 PULSELAB_MK550T_ID")
        else:
            self._serial=self._ports[0]

    def status(self):
        ok=False
        if not _ACCESS.acquire(blocking=False):
            message="仪表正在使用，请等待当前读数完成"
        else:
            try:
                self._choose()
                ok=True
                message="已找到光谱仪，读取时将核对 MK550T 型号与光学标识"
            except MeterError as exc:
                message=str(exc)
            finally:
                _ACCESS.release()
        return dict(available=ok,message=message,sdk=getattr(self._invoke,"sdk",True),
                    serial=self._serial if ok else "",count=len(self._ports),serials=list(self._ports))

    def measure(self):
        if not _ACCESS.acquire(blocking=False):
            raise MeterError("仪表正在使用，请等待当前读数完成")
        try:
            if not self._serial or self._serial not in self._ports:
                self._choose()
            return _nits(self._call("read",self._serial),self._serial)
        finally:
            _ACCESS.release()

    def close(self):
        self._closed=True
        if isinstance(self._invoke,_Host):
            self._invoke.close()


_default=None
_default_lock=threading.Lock()


def _instance():
    global _default
    with _default_lock:
        if _default is None:
            _default=Meter()
        return _default


def status():
    return _instance().status()


def measure():
    return _instance().measure()


def close():
    global _default
    with _default_lock:
        if _default is not None:
            _default.close()
            _default=None
