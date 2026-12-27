"""Read-only device profile and explicit, foreground-guarded screen capture."""
import base64
from collections import Counter
import re
import struct
import subprocess
import threading
import zlib

from .adb import AdbError, check_package, check_serial
from .metrics import read_foreground


# Deliberately list individual build properties. Do not collect a device-wide
# property dump, an Android ID, a serial number or a full package listing.
_PROFILE = r"""
exec 2>/dev/null
for prop in ro.product.marketname ro.product.vendor.marketname ro.product.odm.marketname \
    ro.product.system.marketname ro.product.product.marketname ro.product.model \
    ro.product.brand ro.build.version.release ro.build.version.sdk \
    ro.mi.os.version.incremental ro.build.version.incremental ro.build.display.id \
    ro.soc.model ro.vendor.qti.soc_model ro.hardware.chipname ro.board.platform \
    ro.product.cpu.abi ro.opengles.version; do
  printf '%s=%s\n' "$prop" "$(getprop "$prop")"
done
if read -r present < /sys/devices/system/cpu/present; then
  printf 'present=%s\n' "$present"
fi
printf 'configured=%s\n' "$(getconf _NPROCESSORS_CONF)"
for d in /sys/devices/system/cpu/cpu[0-9]*; do
  if read -r khz < "$d/cpufreq/cpuinfo_max_freq"; then
    printf '%s=%s\n' "${d##*/}" "$khz"
  fi
done
grep -E '^(MemTotal|SwapTotal):' /proc/meminfo
wm size
wm density
dumpsys -t 2 SurfaceFlinger | grep -im1 '^[[:space:]]*GLES:'
"""


def _text(value):
    value = " ".join(value.split())[:180]
    if not value or value.lower() in ("unknown", "null", "none", "n/a", "undefined"):
        return None
    return value


def _uint(value, limit):
    if value and re.fullmatch(r"[0-9]{1,10}", value) and 0 < int(value) <= limit:
        return int(value)
    return None


def _memory(output, name):
    match = re.search(r"^" + name + r":\s*([0-9]{1,12})\s+kB\b", output, re.M)
    return round(int(match[1]) / (1024 * 1024), 2) if match else None


def _cpu_ids(value):
    """Linux cpulist, possibly containing holes, e.g. '0-3,6,8-9'."""
    result = set()
    for part in value.split(","):
        match = re.fullmatch(r"([0-9]{1,3})(?:-([0-9]{1,3}))?", part)
        if not match:
            return set()
        start, end = int(match[1]), int(match[2] or match[1])
        if not start <= end < 256:
            return set()
        result.update(range(start, end + 1))
    return result


def _parse(output):
    values = {}
    clocks = {}
    for line in output.splitlines():
        name, _, raw = line.strip().partition("=")
        if name.startswith("ro.") or name in ("versionName", "present", "configured"):
            values[name] = _text(raw)
        elif re.fullmatch(r"cpu[0-9]{1,3}", name):
            khz = _uint(raw, 10000000)
            if khz and khz >= 100000:
                clocks[int(name[3:])] = khz

    def pick(*keys):
        return next((values[k] for k in keys if values.get(k)), None)

    ids = _cpu_ids(pick("present") or "")
    cores = len(ids) or _uint(pick("configured"), 256)
    # Group by nominal maximum clock, not the instantaneous frequency or a
    # thermally limited scaling_max_freq. Incomplete topology is not inferred.
    clusters = None
    if clocks and len(clocks) == cores and (not ids or ids == set(clocks)):
        clusters = " + ".join("%d × %.2f GHz" % (count, khz / 1e6)
                              for khz, count in sorted(Counter(clocks.values()).items()))

    # Android reports an optional logical override after the physical value.
    sizes = re.findall(r"^(?:Physical|Override) size:\s*([0-9]{2,5})x([0-9]{2,5})", output, re.M)
    densities = re.findall(r"^(?:Physical|Override) density:\s*([0-9]{1,5})", output, re.M)
    gpu = gl = None
    match = re.search(r"^[ \t]*GLES:[ \t]*(.+)$", output, re.I | re.M)
    if match:
        parts = match[1].split(",", 2)
        if len(parts) >= 2:
            gpu = _text(parts[1])
        if len(parts) == 3:
            ver = re.search(r"OpenGL ES(?:-CM)?\s+\d+\.\d+", parts[2], re.I)
            gl = ver[0] if ver else _text(parts[2])
    encoded = _uint(pick("ro.opengles.version"), 0xffffffff)
    if not gl and encoded and 1 <= encoded >> 16 <= 9 and (encoded & 65535) <= 9:
        gl = "OpenGL ES %d.%d" % (encoded >> 16, encoded & 65535)

    return dict(
        market_name=pick("ro.product.marketname", "ro.product.vendor.marketname",
                         "ro.product.odm.marketname", "ro.product.system.marketname",
                         "ro.product.product.marketname"),
        model=pick("ro.product.model"), brand=pick("ro.product.brand"),
        android=pick("ro.build.version.release"), api=_uint(pick("ro.build.version.sdk"), 999),
        rom=pick("ro.mi.os.version.incremental", "ro.build.version.incremental",
                 "ro.build.display.id"),
        soc=pick("ro.soc.model", "ro.vendor.qti.soc_model", "ro.hardware.chipname",
                 "ro.board.platform"),
        abi=pick("ro.product.cpu.abi"), cores=cores, clusters=clusters, gpu=gpu, opengl=gl,
        resolution="×".join(sizes[-1]) if sizes else None,
        density=_uint(densities[-1], 10000) if densities else None,
        ram_gb=_memory(output, "MemTotal"), swap_gb=_memory(output, "SwapTotal"),
        app_version=pick("versionName"),
    )


def describe(adb, serial, package=""):
    """One ADB round trip. ram_gb and swap_gb are in GiB. Missing values are None."""
    check_serial(serial)
    script = _PROFILE
    if package != "":
        script += ("dumpsys -t 2 package " + check_package(package) +
                   " | grep -m1 '^[[:space:]]*versionName='\n")
    return _parse(adb.shell(serial, script + "true\n", timeout=8))


_CAPTURE_LIMIT = 20 * 1024 * 1024
_CAPTURE_TIMEOUT = 8
_PNG = b"\x89PNG\r\n\x1a\n"


def _valid_png(data):
    """Check the chunk envelope without decoding any compressed image data."""
    if not data.startswith(_PNG):
        return False
    view = memoryview(data)
    offset = len(_PNG)
    has_pixels = False
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", view, offset)
        end = offset + size + 12
        if end > len(data):
            return False
        if zlib.crc32(view[offset + 4:end - 4]) != struct.unpack_from(">I", view, end - 4)[0]:
            return False
        if offset == len(_PNG):
            if kind != b"IHDR" or size != 13:
                return False
            w, h = struct.unpack_from(">II", view, offset + 8)
            if not 0 < w * h <= 32_000_000 or max(w, h) > 16384:
                return False
        elif kind == b"IHDR":
            return False
        if kind == b"IDAT" and size:
            has_pixels = True
        if kind == b"IEND":
            return not size and end == len(data) and has_pixels
        offset = end
    return False


def _screencap(adb, serial):
    # Bound the output at the pipe itself. No temporary PNGs are written.
    command = [adb.path, "-s", serial, "exec-out", "screencap", "-p"]
    try:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            expired = threading.Event()

            def abort():
                expired.set()
                try:
                    proc.kill()
                except OSError:
                    pass

            timer = threading.Timer(_CAPTURE_TIMEOUT, abort)
            timer.start()
            try:
                image = proc.stdout.read(_CAPTURE_LIMIT + 1)
                if len(image) > _CAPTURE_LIMIT:
                    proc.kill()
                    raise AdbError("截图超过 20 MiB 限制")
                code = proc.wait()
            finally:
                timer.cancel()
                timer.join()
            if expired.is_set():
                raise AdbError("截图超时，请检查设备连接")
            if code != 0:
                raise AdbError("手机拒绝截屏或设备已断开")
            return image
    except OSError as exc:
        raise AdbError("无法读取 ADB 截图") from exc


def capture(adb, serial, package):
    """Explicit use only. Reject empty targets and discard data on focus changes."""
    check_serial(serial)
    check_package(package)
    if read_foreground(adb, serial) != package:
        raise AdbError("目标应用未在前台，已取消截图")
    image = _screencap(adb, serial)
    if read_foreground(adb, serial) != package:
        raise AdbError("截图期间前台应用发生变化，已丢弃截图")
    if not _valid_png(image):
        raise AdbError("未收到完整、有效的 PNG 截图")
    return base64.b64encode(image).decode("ascii")
