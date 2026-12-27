"""Single-contact gesture recording and bounded, cancellable ADB input replay."""

import math
import re
import subprocess
import threading

from .adb import AdbError, check_package, check_serial
from .metrics import read_foreground


MAX_ACTIONS = 10000
MAX_WAIT = 3600000
MAX_SWIPE = 10000
_DISPLAY = ("wm size; dumpsys -t 1 input | grep -m1 'SurfaceOrientation:'; "
            "dumpsys -t 1 window displays | grep -m1 'mRotation='; true")


def validate(actions):
    """Validate the entire timeline before any interaction with a device."""
    if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
        raise ValueError("操作列表应包含 1 至 10000 个动作")
    result = []
    for index, row in enumerate(actions, 1):
        kind = row.get("type") if isinstance(row, dict) else None
        if kind not in ("wait", "tap", "swipe"):
            raise ValueError("第 %d 步仅支持 tap、swipe、wait" % index)
        action = {"type": kind}
        if kind != "tap":
            ms = row.get("ms")
            limit = MAX_WAIT if kind == "wait" else MAX_SWIPE
            if type(ms) is not int or not 1 <= ms <= limit:
                raise ValueError("第 %d 步时长应为 1 至 %d 毫秒的整数" % (index, limit))
            action["ms"] = ms
        if kind != "wait":
            for key in ("x", "y") if kind == "tap" else ("x", "y", "x2", "y2"):
                n = row.get(key)
                if type(n) not in (int, float) or not (0 <= n <= 1):
                    raise ValueError("第 %d 步坐标 %s 应在 0 至 1 之间" % (index, key))
                action[key] = n
        if set(row) != set(action):
            raise ValueError("第 %d 步含未支持的参数" % index)
        result.append(action)
    return result


def display_info(text):
    sizes = re.findall(r"(?:Override|Physical) size:\s*(\d+)x(\d+)", text)
    if not sizes:
        raise AdbError("无法读取手机分辨率")
    width, height = map(int, sizes[-1])
    if not 2 <= min(width, height) <= max(width, height) <= 65536:
        raise AdbError("手机分辨率异常")
    match = re.search(r"SurfaceOrientation:\s*([0-3])\b", text)
    if match:
        rotation = int(match[1])
    else:
        m = re.search(r"mRotation=(?:ROTATION_)?(270|180|90|[0-3])\b", text)
        if not m:
            raise AdbError("无法确认屏幕旋转方向，请检查 dumpsys input 或窗口服务权限")
        degrees = int(m[1])
        rotation = degrees if degrees < 4 else degrees // 90
    if rotation in (1, 3):
        width, height = height, width
    return width, height, rotation


def touch_info(text):
    candidates = []
    for block in re.split(r"(?=add device \d+: )", text):
        path = re.match(r"add device \d+: (/dev/input/event\d+)\s", block)
        if not path:
            continue
        axes = [re.search("ABS_MT_POSITION_" + axis + r"\s*:.*?min (-?\d+), max (-?\d+)",
                          block) for axis in "XY"]
        if all(axes) and "ABS_MT_TRACKING_ID" in block:
            ranges = [tuple(map(int, m.groups())) for m in axes]
            if all(a < b for a, b in ranges):
                priority = int("INPUT_PROP_DIRECT" in block) * 2 + int("touch" in block.lower())
                candidates.append((priority, path[1], ranges))
    if not candidates:
        raise AdbError("无法识别触摸屏，系统可能限制 getevent。可以手动编写操作列表。")
    _, path, ranges = max(candidates)
    return path, ranges


_EVENT = re.compile(r"\[\s*(\d+\.\d+)\].*?\s(ABS_MT_\w+|SYN_REPORT)\s+([0-9a-fA-F]+)\s*$")


class TouchStream:
    """Translate Linux type B input. Drop an entire contact cluster if multi-touch."""

    def __init__(self, ranges, rotation):
        self.ranges, self.rotation = ranges, rotation
        self.actions = []
        self.slot = 0
        self.active = set()
        self.coords = {}
        self.first = self.started = self.ended = None
        self.multi = False

    def point(self):
        xy = self.coords.get(self.slot, [None, None])
        if None in xy:
            return None
        x, y = (min(1.0, max(0.0, (v - lo) / (hi - lo)))
                for v, (lo, hi) in zip(xy, self.ranges))
        pair = ((x, y), (y, 1 - x), (1 - x, 1 - y), (1 - y, x))[self.rotation]
        return tuple(round(z, 6) for z in pair)

    def feed(self, line):
        m = _EVENT.search(line)
        if not m:
            return
        t, key, value = float(m[1]), m[2], int(m[3], 16)
        if key == "ABS_MT_SLOT":
            self.slot = value
        elif key == "ABS_MT_TRACKING_ID":
            if value == 0xffffffff:
                if self.slot not in self.active:
                    return
                self.active.remove(self.slot)
                if not self.active:
                    self._finish(t)
                    self.first = self.started = None
                    self.multi = False
            else:
                if self.active:
                    self.multi = True
                else:
                    self.started = t
                self.active.add(self.slot)
        elif key in ("ABS_MT_POSITION_X", "ABS_MT_POSITION_Y"):
            xy = self.coords.setdefault(self.slot, [None, None])
            xy[int(key.endswith("Y"))] = value
        elif key == "SYN_REPORT" and self.slot in self.active and self.first is None:
            self.first = self.point()

    def _finish(self, t):
        end = self.point()
        if self.multi or self.first is None or end is None or self.started is None:
            return
        ms = max(1, round((t - self.started) * 1000))
        if ms > MAX_SWIPE:
            raise AdbError("录制单次触摸超过 10 秒，无法准确回放")
        if self.ended is not None:
            wait = round((self.started - self.ended) * 1000)
            if wait > MAX_WAIT:
                raise AdbError("录制间隔超过 1 小时，请拆分为多个场景")
            if wait > 0:
                self.actions.append(dict(type="wait", ms=wait))
        x, y = self.first
        x2, y2 = end
        tap = ms < 400 and math.hypot(x2 - x, y2 - y) < 0.015
        if tap:
            self.actions.append(dict(type="tap", x=x, y=y))
        else:
            self.actions.append(dict(type="swipe", x=x, y=y, x2=x2, y2=y2, ms=ms))
        self.ended = self.started if tap else t
        if len(self.actions) > MAX_ACTIONS:
            raise AdbError("已超过 10000 步上限，请拆分录制")


class Recorder:
    def __init__(self, adb, serial):
        self.adb, self.serial = adb, check_serial(serial)
        self.process = self.worker = self.error = None
        self.finishing = threading.Event()

    def start(self):
        if self.process:
            raise ValueError("录制已开始")
        path, axes = touch_info(self.adb.shell(self.serial, "getevent -lp"))
        _, _, rotation = display_info(self.adb.shell(self.serial, _DISPLAY))
        self.parser = TouchStream(axes, rotation)
        self.process = self.adb.stream(self.serial, "exec getevent -lt " + path)
        self.worker = threading.Thread(target=self._read, daemon=True, name="PulseLab-touch")
        self.worker.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                if "permission denied" in line.lower():
                    raise AdbError("系统拒绝读取触屏事件，可改用手动输入")
                self.parser.feed(line)
            if not self.finishing.is_set():
                self.error = "设备断开或 getevent 读取中断"
        except Exception as exc:
            self.error = str(exc)
        finally:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.stdout.close()

    def stop(self):
        if self.process is None:
            raise ValueError("录制尚未开始")
        self.finishing.set()
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=2)
        self.worker.join(timeout=2)
        if self.worker.is_alive():
            raise AdbError("等待触摸录制结束超时")
        if self.error:
            raise AdbError(self.error)
        if not self.parser.actions:
            raise AdbError("未收到完整单指手势，请检查触屏事件权限或使用手动输入")
        return validate(self.parser.actions)


def play(adb, serial, actions, stop_event, package=""):
    actions = validate(actions)
    check_serial(serial)
    if package:
        check_package(package)
    if stop_event.is_set():
        return
    width, height, rotation = display_info(adb.shell(serial, _DISPLAY))
    for row in actions:
        if stop_event.is_set():
            break
        if row["type"] == "wait":
            if stop_event.wait(row["ms"] / 1000):
                break
            continue
        if package and read_foreground(adb, serial) != package:
            raise AdbError("前台应用与目标包不一致，已停止回放")
        if stop_event.is_set():
            break
        x = round(row["x"] * (width - 1))
        y = round(row["y"] * (height - 1))
        if row["type"] == "tap":
            command = "input tap %d %d" % (x, y)
            timeout = 4
        else:
            x2 = round(row["x2"] * (width - 1))
            y2 = round(row["y2"] * (height - 1))
            command = "input swipe %d %d %d %d %d" % (x, y, x2, y2, row["ms"])
            timeout = 4 + row["ms"] / 1000
        reply = adb.shell(serial, command, timeout=timeout)
        if re.search(r"(error|exception|denied|failed)", reply, re.I):
            raise AdbError("系统拒绝模拟触控，请检查 USB 调试和输入权限")
