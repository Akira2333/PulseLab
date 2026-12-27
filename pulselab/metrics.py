"""Batched non-root Android sampling. One sampler per device and session."""

import re
import shlex
import time

from .adb import AdbError, check_package, check_serial
from .surface import Frames, LayerTracker, focus_window, parse_focus, select_layer


_FOCUS = "dumpsys -t 1 window | grep -E 'mCurrentFocus=|mFocusedApp='"


def read_foreground(adb, serial):
    return parse_focus(adb.shell(serial, _FOCUS + " || true", timeout=3))


# One remote round trip. Shell builtins avoid forking per tiny sysfs node.
_SYSTEM = r"""
exec 2>/dev/null
mark() { printf '\n@@PL:%s\n' "$1"; }
node() {
  [ -r "$2" ] && IFS= read -r val < "$2" && printf '%s=%s\n' "$1" "$val"
}
mark clock
read -r uptime_s idle_s < /proc/uptime && printf '%s\n' "$uptime_s"
mark cpu
grep '^cpu' /proc/stat
mark ram
grep -E '^(MemTotal|MemAvailable):' /proc/meminfo
mark network
cat /proc/net/dev
mark battery
dumpsys -t 1 battery
mark hw
for key in current_now voltage_now charge_counter charge_full charge_full_design capacity temp status; do
  node "$key" "/sys/class/power_supply/battery/$key"
done
grep -H -E '^[0-9]+$' /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_max_freq
thermal=$(dumpsys -t 1 thermalservice | sed -n '/Current temperatures from HAL:/,/Current cooling devices from HAL:/p')
case "$thermal" in
  *mType=0,*|*mType=1,*) printf '%s\n' "$thermal" ;;
  *)
    for d in /sys/class/thermal/thermal_zone*; do
      if read -r kind < "$d/type"; then
        case "$kind" in
          *cpu*|*CPU*|*gpu*|*GPU*|*cluster*|*soc-thermal*) node "thermal:$kind" "$d/temp" ;;
        esac
      fi
    done ;;
esac
dumpsys -t 1 display | grep -m1 -E '^[[:space:]]*mScreenBrightness='
for d in /sys/class/devfreq/*gpu* /sys/class/devfreq/*mali* /sys/class/kgsl/kgsl-3d0/devfreq; do
  node freq_hz "$d/cur_freq"
  node load "$d/load"
done
node freq_hz /sys/class/kgsl/kgsl-3d0/gpuclk
node busy_pct /sys/class/kgsl/kgsl-3d0/gpu_busy_percentage
node gpubusy /sys/class/kgsl/kgsl-3d0/gpubusy
mark focus
""" + _FOCUS + "\n"


_PREVIEW = (_SYSTEM.split("mark ram")[0] + "mark hw\n" +
            _SYSTEM[_SYSTEM.index("for d in /sys/class/devfreq/"):])

def build_script(package, layer, list_layers, learn, read_pss=True, preview=False, alternate=None):
    script = _PREVIEW if preview else _SYSTEM
    if package:
        script += "pkg=" + check_package(package) + "\n" + r"""
mark proc
set -- $(pidof "$pkg")
if [ "$#" = 1 ]; then
  cat "/proc/$1/stat"
  mark status
  grep '^Threads:' "/proc/$1/status"
  mark gfx
  dumpsys -t 1 gfxinfo "$pkg" | grep -m1 "Total frames rendered:"
fi
"""
    if list_layers:
        script += "mark layers\ndumpsys -t 1 SurfaceFlinger --list\n"
    if layer:
        # Layer names are untrusted device output, not shell syntax.
        script += "mark sfclock\nread -r uptime_s idle_s < /proc/uptime && printf '%s\\n' \"$uptime_s\"\n"
        script += "mark sf\ndumpsys -t 1 SurfaceFlinger --latency " + shlex.quote(layer) + "\n"
        if alternate:
            script += "mark alternate\ndumpsys -t 1 SurfaceFlinger --latency " + shlex.quote(alternate) + "\n"
    if package and read_pss:
        # Slow accounting queries come after frame and CPU counters.
        script += r"""
if [ "$#" = 1 ]; then
  mark pss
  dumpsys -t 1 meminfo --local -s "$1"
fi
"""
    if learn:
        script += ('mark learned\ndumpsys -t 4 batterystats --charged | '
                   'grep -im1 "last learned battery capacity:"\n')
    return script + "mark done\n"


def split_output(output):
    parts = re.split(r"^@@PL:([a-z]+)\s*$", output, flags=re.M)
    result = dict(zip(parts[1::2], parts[2::2]))
    if len(result) != len(parts[1::2]) or len(parts) < 3 or parts[-2] != "done":
        raise AdbError("ADB 返回的采样数据不完整")
    return result


def _number(text, expression):
    match = re.search(expression, text, re.I | re.M)
    return int(match[1]) if match else None


def _scaled(raw, divisor, low, high):
    if raw is not None and low * divisor <= raw <= high * divisor:
        return round(raw / divisor, 3)
    return None


def parse_battery(dump, hw, learned=""):
    def system(key):
        return _number(dump, r"^\s*" + key + r":\s*(-?\d+)\s*$")

    def node(key):
        return _number(hw, "^" + key + r"=(-?\d+)\s*$")

    powers = dict((k.lower(), v.lower() == "true") for k, v in re.findall(
        r"^\s*(AC|Wireless|USB|Dock) powered:\s*(true|false)\s*$", dump, re.I | re.M))
    plugged = True if any(powers.values()) else (
        False if {"ac", "usb", "wireless"}.issubset(powers) else None)
    status = system("status")
    # Android status 2=charging, 3=discharging. Vendors may invert current_now.
    raw = _scaled(node("current_now"), 1000, -30000, 30000)
    current = None
    if raw is not None:
        if status == 3 or (status is None and re.search(r"^status=Discharging$", hw, re.M)):
            current = -abs(raw)
        elif status == 2 or (status is None and re.search(r"^status=Charging$", hw, re.M)):
            current = abs(raw)
        elif raw == 0:
            current = 0.0
    if status == 2 and plugged is False:
        plugged = None
    simulated = "updates stopped" in dump.lower()
    if simulated:
        current, plugged = None, None

    voltage = _scaled(system("voltage"), 1, 2000, 12000)
    if voltage is None:
        voltage = _scaled(node("voltage_now"), 1000, 2000, 12000)
    temp = _scaled(system("temperature"), 10, -40, 120)
    if temp is None:
        temp = _scaled(node("temp"), 10, -40, 120)
    pct = _scaled(system("level"), 1, 0, 100)
    if pct is None:
        pct = _scaled(node("capacity"), 1, 0, 100)
    remaining = _scaled(system("Charge counter"), 1000, 0.001, 100000)
    if remaining is None:
        remaining = _scaled(node("charge_counter"), 1000, 0.001, 100000)
    full = _scaled(node("charge_full"), 1000, 100, 100000)
    design = _scaled(node("charge_full_design"), 1000, 100, 100000)
    source = "charge_full" if full else None
    if full and remaining and remaining > full * 1.05:
        full, source = None, None
    if full is None:
        full = _scaled(_number(learned, r"last learned battery capacity:\s*(\d+)\s*mAh"),
                       1, 100, 100000)
        if full and remaining and remaining > full * 1.05:
            full = None
        if full:
            source = "batterystats"
    return dict(charging=plugged, battery_simulated=simulated, battery_status=status, current_ma=current,
                current_raw_ma=raw, voltage_mv=voltage, battery_pct=pct, battery_c=temp,
                charge_mah=remaining, capacity_mah=full, capacity_source=source, design_mah=design)


def parse_hardware(hw):
    cores, limits, cpu_c, gpu_c, skin_c = {}, {}, [], [], []
    brightness = None
    for line in hw.splitlines():
        core = re.search(r"(?:^|/)cpu(\d{1,2})(?:=|/cpufreq/scaling_(?:cur|max)_freq:)(\d+)$", line)
        if core:
            target = limits if "scaling_max_freq:" in line or line.startswith("max:") else cores
            target[int(core[1])] = _scaled(int(core[2]), 1000, 1, 10000)
        elif line.lstrip().startswith("mScreenBrightness="):
            raw = line.strip().partition("=")[2]
            if re.fullmatch(r"\d{1,3}(?:\.\d+)?", raw) and 0 <= float(raw) <= 1:
                brightness = round(float(raw)*100, 2)
        elif "Temperature{" in line:
            m = re.search(r"Temperature\{mValue=(-?\d+(?:\.\d+)?),\s*mType=([013]),", line)
            if m and -40 <= float(m[1]) <= 150:
                {"0":cpu_c, "1":gpu_c, "3":skin_c}[m[2]].append(round(float(m[1]), 3))
        elif line.startswith("thermal:"):
            name, _, raw = line[8:].lower().partition("=")
            if re.search("trip|threshold|limit|critical", name) or not re.fullmatch(r"-?\d+", raw):
                continue
            # thermal_zone/temp is in thousandths of a degree Celsius.
            temp = _scaled(int(raw), 1000, 1, 150)
            if temp is not None:
                if "gpu" in name:
                    gpu_c.append(temp)
                elif any(s in name for s in ("cpu", "cluster", "soc-thermal")):
                    cpu_c.append(temp)
    freqs = [cores.get(i) for i in range(max(cores, default=-1) + 1)]
    freq = _scaled(_number(hw, r"^freq_hz=(\d+)"), 1000000, 1, 5000)
    load = _scaled(_number(hw, r"^busy_pct=\s*(\d+)"), 1, 0, 100)
    if load is None:
        load = _scaled(_number(hw, r"^load=\s*(\d+)\s*(?:%|@|$)"), 1, 0, 100)
    if load is None:
        m = re.search(r"^gpubusy=\s*(\d+)\s+(\d+)", hw, re.M)
        if m and 0 <= int(m[1]) <= int(m[2]) and int(m[2]):
            load = round(100 * int(m[1]) / int(m[2]), 2)
    return dict(cpu_cores_mhz=freqs, cpu_mhz=max(filter(None, freqs), default=None),
                cpu_limits_mhz=[limits.get(i) for i in range(max(limits, default=-1)+1)],
                brightness_pct=brightness, skin_c=max(skin_c, default=None),
                gpu_pct=load, gpu_mhz=freq, cpu_c=max(cpu_c, default=None),
                gpu_c=max(gpu_c, default=None))


def parse_memory(ram, pss):
    total = _number(ram, r"^MemTotal:\s+(\d+)")
    free = _number(ram, r"^MemAvailable:\s+(\d+)")
    app = _number(pss, r"^\s*TOTAL(?:\s+PSS:)?\s+(\d+)")
    used = total - free if total and free is not None else None
    values = dict(mem_mb=_scaled(used, 1024, 0, 1000000),
                  mem_total_mb=_scaled(total, 1024, 0, 1000000),
                  app_mem_mb=_scaled(app, 1024, 0, 1000000))
    for key, label in (("java", "Java Heap"), ("native", "Native Heap"),
                       ("graphics", "Graphics"), ("rss", "TOTAL RSS"),
                       ("swap", "TOTAL SWAP(?: PSS)?")):
        raw = _number(pss, r"\b" + label + r":\s*(\d+)")
        values["app_" + key + "_mb"] = _scaled(raw, 1024, 0, 1000000)
    return values


def _cpu_counts(cpu):
    result = {}
    for line in cpu.splitlines():
        fields = line.split()
        if len(fields) >= 5 and re.fullmatch(r"cpu\d{0,2}", fields[0]):
            if all(x.isdigit() for x in fields[1:9]):
                times = [int(x) for x in fields[1:9]]
                result[fields[0]] = sum(times), sum(times[3:5])
    return result


def _utilization(old, new, key):
    if key in new and key in old:
        ticks = new[key][0] - old[key][0]
        idle = new[key][1] - old[key][1]
        if ticks > 0 and 0 <= idle <= ticks:
            return round(100 * (ticks - idle) / ticks, 2)


def _process_counts(proc):
    # /proc/PID/stat entries 14, 15, 22. comm may contain spaces and ")".
    m = re.match(r"(\d+) \(.*\) (.*)", proc.strip())
    if m:
        fields = m[2].split()
        if len(fields) > 19 and all(fields[i].isdigit() for i in (11, 12, 19)):
            return (m[1], fields[19]), int(fields[11]) + int(fields[12])


def _traffic(network):
    counts = {}
    for line in network.splitlines():
        interface, _, tail = line.strip().partition(":")
        fields = tail.split()
        if re.fullmatch(r"(?:wlan|eth|rmnet|ccmni|pdp|wwan|usb|rndis)[\w.-]*", interface):
            if len(fields) >= 9 and fields[0].isdigit() and fields[8].isdigit():
                counts[interface] = (int(fields[0]), int(fields[8]))
    return counts


class Counters:
    def __init__(self):
        self.previous = None

    def sample(self, parts, now):
        cpu = _cpu_counts(parts.get("cpu", ""))
        proc = _process_counts(parts.get("proc", ""))
        gfx = _number(parts.get("gfx", ""), r"Total frames rendered:\s*(\d+)")
        net = _traffic(parts.get("network", ""))
        prev, self.previous = self.previous, (now, cpu, proc, gfx, net)
        data = dict(cpu_pct=None, cpu_cores_pct=None, app_cpu_pct=None,
                    gfx_fps=None, rx_kbs=None, tx_kbs=None)
        if not prev or now <= prev[0]:
            return data
        then, old_cpu, old_proc, old_gfx, old_net = prev
        elapsed = now - then
        same_process = proc and old_proc and proc[0] == old_proc[0]
        data["cpu_pct"] = _utilization(old_cpu, cpu, "cpu")
        last_core = max((int(k[3:]) for k in cpu if k != "cpu"), default=-1)
        if last_core >= 0:
            data["cpu_cores_pct"] = [_utilization(old_cpu, cpu, "cpu%d" % n)
                                     for n in range(last_core + 1)]
        if "cpu" in cpu and "cpu" in old_cpu and cpu["cpu"][0] > old_cpu["cpu"][0]:
            ticks = cpu["cpu"][0] - old_cpu["cpu"][0]
            if same_process and 0 <= proc[1] - old_proc[1] <= ticks:
                data["app_cpu_pct"] = round(100 * (proc[1] - old_proc[1]) / ticks, 2)
        if gfx is not None and old_gfx is not None and gfx >= old_gfx:
            if same_process or (not proc and not old_proc):
                data["gfx_fps"] = round((gfx - old_gfx) / elapsed, 2)
        if net and net.keys() == old_net.keys():
            for index, field in enumerate(("rx_kbs", "tx_kbs")):
                diffs = [value[index] - old_net[name][index] for name, value in net.items()]
                if min(diffs) >= 0:
                    data[field] = round(sum(diffs) / elapsed / 1024, 3)
        return data


class Sampler:
    def __init__(self, adb, serial, package):
        self.adb = adb
        self.serial = check_serial(serial)
        self.package = check_package(package) if package else ""
        self.target = self.package
        self.surface = LayerTracker()
        self.counters = Counters()
        self.learned = None
        self.pss_interval = 5
        self._pss = None

    def _memory(self, parts, start, read_pss):
        """Reuse PSS only while PID and process start time match the previous sample."""
        proc = _process_counts(parts.get("proc", ""))
        identity = proc[0] if proc else None
        if not identity or (self._pss and self._pss[0] != identity):
            self._pss = None
        age, raw = None, parts.get("pss", "")
        if read_pss:
            self._pss = None
            if raw:
                age = 0
                if identity:
                    self._pss = identity, start, raw
        elif self._pss:
            _, stamp, raw = self._pss
            age = round(start - stamp, 3)
        result = parse_memory(parts.get("ram", ""), raw)
        if result["app_mem_mb"] is None:
            self._pss, age = None, None
        result.update(app_mem_age_s=age, app_mem_cached=bool(age))
        return result

    def sample(self, preview=False):
        start = time.monotonic()
        scan = self.surface.scan_due(start)
        read_pss = not self._pss or self.pss_interval <= 1 or start - self._pss[1] >= self.pss_interval
        script = build_script(self.target, self.surface.layer, scan, not preview and self.learned is None,
                              read_pss and not preview, preview, self.surface.candidate)
        parts = split_output(self.adb.shell(self.serial, script, timeout=8))
        # Initial capacity lookup and occasional PSS reads can dominate round trip
        # time. Use the phone's uptime at counter acquisition, not the midpoint.
        stamp = parts.get("clock", "").strip()
        now = float(stamp) if re.fullmatch(r"\d{1,12}(?:\.\d+)?", stamp) else start
        focus, component = focus_window(parts.get("focus", ""))
        active = bool(focus and (not self.package or self.package == focus))
        target = self.package or focus
        if self.target != target or not active:
            for key in ("pss", "proc", "status", "gfx", "sf"):
                parts.pop(key, None)
            self.surface = LayerTracker()
            self.target = target
        elif self.surface.component and component and self.surface.component != component:
            self.surface = LayerTracker()
            parts.pop("sf", None)
        self.learned = parts.get("learned", self.learned or "")
        hw = parts.get("hw", "")
        result = dict(foreground=focus, is_foreground=active)
        result["app_threads"] = _number(parts.get("status", ""), r"^Threads:\s*(\d+)")
        result.update(parse_battery(parts.get("battery", ""), hw, self.learned))
        result.update(parse_hardware(hw))
        result.update(self._memory(parts, start, read_pss))
        result.update(self.counters.sample(parts, now))
        result.update(self.surface.sample(parts, target if active else None, component, start))
        if not active:
            result["sf_note"] = "目标不在前台" if focus else "无法确认前台应用"
        return result
