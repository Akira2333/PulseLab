"""Bounded, uncompressed Android FrameTimeline capture and per-layer inspection.

The field numbers follow AOSP TracePacket (76) / FrameTimelineEvent (4).
Only the surface start records are counted. Other Perfetto data stays opaque.
"""
from collections import Counter
import re
import subprocess

from .adb import check_package, check_serial

MAX_BYTES = 32 * 1024 * 1024


def _varint(data, pos):
    result = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            break
        byte = data[pos]
        pos += 1
        result |= (byte & 127) << shift
        if byte < 128:
            return result, pos
    raise ValueError("Perfetto 字段损坏或截断")


def _fields(data):
    pos = 0
    while pos < len(data):
        tag, pos = _varint(data, pos)
        key, wire = divmod(tag, 8)
        if not key or wire not in (0, 1, 2, 5):
            raise ValueError("无效的 Perfetto 数据")
        if wire == 0:
            value, pos = _varint(data, pos)
        else:
            if wire == 2:
                length, pos = _varint(data, pos)
            else:
                length = 8 if wire == 1 else 4
            end = pos + length
            if end > len(data):
                raise ValueError("Perfetto 消息截断")
            value = data[pos:end]
            pos = end
        yield key, value


def inspect(raw, package):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("请选择 32 MiB 以内的原始 FrameTimeline 跟踪")
    pattern = re.compile(r"(?<![\w.])" + re.escape(check_package(package)) + r"(?![\w.])")
    layers = {}
    for key, packet in _fields(memoryview(raw)):
        if key != 1:
            continue
        for field, event in _fields(packet):
            if field != 76:
                continue
            for kind, payload in _fields(event):
                if kind != 4:
                    continue
                fields = dict(_fields(payload))
                name = fields.get(5)
                if not isinstance(name, memoryview) or len(name) > 2048:
                    continue
                layer = bytes(name).decode("utf8", errors="replace")
                if not pattern.search(layer):
                    continue
                if len(layers) >= 4096 and layer not in layers:
                    raise ValueError("图层数量过多")
                counts = layers.setdefault(layer, Counter())
                counts["surface_events"] += 1
                present = fields.get(6)
                counts["late"] += int(present == 2)
                counts["dropped"] += int(present == 4)
                flags = fields.get(9, 0)
                counts["app_deadline_missed"] += int(bool(flags & 64))
                counts["sf_deadline_missed"] += int(bool(flags & (16 | 32)))
    return {"package": package, "bytes": len(raw), "matched": bool(layers),
            "layers": [dict(layer=name, **counts) for name, counts in layers.items()]}


def record(adb, serial, seconds):
    if type(seconds) is not int or not 1 <= seconds <= 120:
        raise ValueError("跟踪时长应在 1 到 120 秒之间")
    if "android.surfaceflinger.frametimeline" not in adb.shell(serial, "perfetto --query", timeout=10):
        raise ValueError("此设备没有可用的 FrameTimeline 数据源")
    config = ('buffers { size_kb: 16384 fill_policy: RING_BUFFER }\n'
              'data_sources { config { name: "android.surfaceflinger.frametimeline" } }\n'
              f'duration_ms: {seconds * 1000}\n')
    result = subprocess.run(
        [adb.path, "-s", check_serial(serial), "shell", "-T", "perfetto", "--txt",
         "-c", "-", "-o", "-"], input=config.encode("ascii"), capture_output=True,
        timeout=seconds + 20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    # Windows adb shell can expand every LF, including protobuf field tags.
    raw = result.stdout
    if raw.startswith(b"\r\n"):
        raw = raw.replace(b"\r\n", b"\n")
    if result.returncode or not raw.startswith(b"\x0a"):
        raise ValueError("未收到 Perfetto 跟踪，请检查系统跟踪支持和调试权限")
    return raw
