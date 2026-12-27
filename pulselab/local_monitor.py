"""Activate only the exact bundled Android collector, once per active phone service."""
import hashlib
import re
import shlex
import time
from .adb import check_package

PACKAGE = "io.pulselab.agent"


def start_collector(adb, serial, apk, ticket):
    """No uploaded commands or external JAR. Run the verified installed base APK."""
    if not apk.is_file():
        raise ValueError("程序目录缺少 PulseLab.apk")
    lines = adb.shell(serial, "pm path "+PACKAGE).splitlines()
    if not lines or not re.fullmatch(
            r"package:/data/app/(?:[a-zA-Z0-9_=~-]+/)?io\.pulselab\.agent-[a-zA-Z0-9_=~-]+/base\.apk", lines[0]):
        raise ValueError("手机安装路径异常")
    path = shlex.quote(lines[0][8:])
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    if adb.shell(serial, "sha256sum "+path).split()[:1] != [digest]:
        raise ValueError("版本或签名不一致，请更新手机端")
    grant = ticket()
    port, token = grant.get("port"), grant.get("token")
    if (type(port) is not int or not 1024 <= port <= 65535 or
            not isinstance(token,str) or not re.fullmatch("[0-9a-f]{64}",token)):
        raise ValueError("本机采集尚未就绪")
    # No secret in the process list or shell script. The child has a private stdin pipe.
    adb.shell_input(serial, 'read -r key || exit 1; echo "$key" | CLASSPATH='+path+
                    " nohup app_process /system/bin io.pulselab.agent.LocalCollector "+
                    str(port)+" >/dev/null 2>&1 &", token+"\n", timeout=5)


def user_restarted(adb, serial, package=PACKAGE):
    """Re-pair only an already-running monitor with no active wire. Never start a stopped service."""
    status = adb.shell(serial, "dumpsys activity service "+check_package(package)+"/.AgentService"
                       " | grep PULSESTATS || true", timeout=3).splitlines()
    lines = [line.split() for line in status if line.strip().startswith("PULSESTATS ")]
    return len(lines)==1 and {"wants_preview=1", "wire=0", "online=0"}.issubset(lines[0])


class Activation:
    """One state machine per ADB transport. Failure leaves the legacy PC sampler available."""
    def __init__(self):
        self.retry = 0
        self.attempts = 0
        self.message = ""

    def observe(self, remote, adb, serial, apk, ticket):
        if remote.get("local_enabled") is False:
            self.message = "手机已停用本地采集"
            self.retry = self.attempts = 0
            return False
        if remote.get("local_connected") is True:
            if remote.get("local_empty") is True:
                self.message = "本机暂缺数据 · 电脑回传"
                return False
            self.message = "本机采集中" if remote.get("wants_preview") is True else "本机采集待命"
            self.retry = self.attempts = 0
            return True
        if remote.get("local_capable") is not True:
            self.message = "电脑回传 · "+("建议更新手机端" if "local_capable" not in remote
                                        else "本机采集未就绪")
            return False
        if remote.get("wants_preview") is not True:
            self.message = "请在手机上打开监测页或悬浮窗"
            return False
        now = time.monotonic()
        if now >= self.retry:
            self.attempts += 1
            self.retry = now + (10 if self.attempts == 1 else 60)
            try:
                start_collector(adb, serial, apk, ticket)
                self.message = ("正在启用本机采集" if self.attempts==1
                                else "本机采集尚未响应 · 电脑回传")
            except ValueError as e:
                self.message = "电脑回传 · "+str(e)
            except Exception:
                self.message = "电脑回传 · 本机采集启动失败，请检查 ADB"
        return False
