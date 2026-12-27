"""Small ADB transport shared by discovery, measurements and touch replay."""

import os
import re
import subprocess


def check_serial(serial):
    # Include TCP/IP, IPv6 and mDNS identifiers, but never command switches.
    if not isinstance(serial, str) or not re.fullmatch(
            r"[a-zA-Z0-9_\[][a-zA-Z0-9_.:\[\]%-]{0,254}", serial):
        raise ValueError("ADB 设备标识无效")
    return serial


def check_package(package):
    if not isinstance(package, str) or len(package) > 255 or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)*", package):
        raise ValueError("Android 包名无效")
    return package


def parse_devices(output):
    devices = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[1] not in (
                "device", "offline", "unauthorized", "authorizing", "recovery",
                "sideload", "bootloader", "rescue", "connecting"):
            continue
        try:
            serial = check_serial(fields[0])
        except ValueError:
            continue
        model = next((x[6:].replace("_", " ") for x in fields[2:]
                      if x.startswith("model:")), serial)
        devices.append(dict(serial=serial, state=fields[1], model=model))
    return devices


class AdbError(RuntimeError):
    pass


class Adb:
    def __init__(self, path):
        self.path = os.fspath(path)

    @staticmethod
    def _options():
        return dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    encoding="utf-8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _execute(self, args, timeout):
        try:
            result = subprocess.run([self.path, *args], timeout=timeout, **self._options())
        except subprocess.TimeoutExpired:
            raise AdbError("ADB 命令超时，请检查连接和设备状态") from None
        except OSError as exc:
            raise AdbError("无法启动 ADB，请检查平台工具路径和权限") from exc
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            raise AdbError(detail[-500:] or "ADB 命令执行失败")
        return result.stdout.strip()

    def devices(self):
        return parse_devices(self._execute(["devices", "-l"], 8))

    def run(self, serial, *args, timeout=8):
        return self._execute(["-s", check_serial(serial), *args], timeout)

    def shell(self, serial, command, timeout=8):
        """For trusted scripts only. Validate all interpolated arguments first."""
        return self.run(serial, "shell", command, timeout=timeout)

    def shell_input(self, serial, command, value, timeout=8):
        """Supply a one-time bootstrap over stdin, absent from arguments and diagnostics."""
        options = self._options()
        for key in ("stdin", "encoding", "errors"):
            del options[key]
        try:
            result = subprocess.run([self.path, "-s", check_serial(serial), "shell", "-T", command],
                                    input=value.encode("ascii"), timeout=timeout, **options)
        except (OSError, subprocess.TimeoutExpired):
            raise AdbError("ADB 本地通道启动失败") from None
        if result.returncode:
            raise AdbError("设备无法启动采集进程")

    def packages(self, serial):
        output = self.shell(serial, "pm list packages")
        names = set()
        for name in re.findall(r"^package:(\S+)", output, re.M):
            try:
                names.add(check_package(name))
            except ValueError:
                continue
        return sorted(names, key=str.casefold)

    def stream(self, serial, command):
        """Open a long-running shell stream. The caller owns its lifetime."""
        options = self._options()
        options["stderr"] = subprocess.STDOUT
        try:
            return subprocess.Popen([self.path, "-s", check_serial(serial),
                                     "shell", command], **options)
        except OSError as exc:
            raise AdbError("无法启动 ADB，请检查平台工具路径和权限") from exc
