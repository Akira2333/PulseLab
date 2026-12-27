"""Isolated DVT consumers. A shared tunnel is owned by ios_worker, never by a consumer.

Only system counters and the requested process's numeric counters enter the sample queue.
In particular, no process names, PID lists or raw DVT rows are included in worker IPC.
"""
import asyncio
import contextlib
from datetime import datetime
import time


SYSTEM = ("vmFreeCount", "vmUsedCount", "netBytesIn", "netBytesOut")
PROCESS = ("physFootprint", "memResidentSize", "cpuTotalUser", "cpuTotalSystem",
           "diskBytesRead", "diskBytesWritten")
PROCESS_RATES = ("app_cpu_pct", "ios_read_kbs", "ios_write_kbs")
APP = (*PROCESS_RATES, "ios_footprint_mb", "app_rss_mb", "ios_app_rx_kbs", "ios_app_tx_kbs",
       "ios_app_rx_pps", "ios_app_tx_pps")
GPU = {"Device Utilization %": "gpu_pct", "Renderer Utilization %": "gpu_renderer_pct",
       "Tiler Utilization %": "gpu_tiler_pct"}
MIB = 1024 * 1024
# iOS 17.4+ on modern physical Apple devices; documented as page-based estimates.
PAGE_BYTES = 16384


def valid(value, limit):
    return type(value) in (float, int) and 0 <= value <= limit


def set_target(latest, pid, state):
    """A stale or temporarily missing lookup breaks continuity even for a reused PID."""
    now = time.monotonic()
    if pid != latest.get("pid") or (pid and now - latest.get("pid_at", 0) >= 2.5):
        latest["generation"] = latest.get("generation", 0) + 1
        for key in APP:
            latest.get("resources", {}).pop(key, None)
    latest.update(pid=pid, pid_at=now, target_state=state)


def identity(bundle, latest):
    if not bundle:
        return None, 0
    if latest.get("pid") and time.monotonic() - latest.get("pid_at", 0) >= 2.5:
        set_target(latest, None, "unavailable")
    return latest.get("pid"), latest.get("generation", 0)


def publish(latest, values):
    if values:
        now = time.monotonic()
        latest["resource_at"] = now
        queue = latest.setdefault("resources", {})
        for key, value in values.items():
            queue[key] = (round(value, 4), now)


def take(latest, start, now):
    # Never repeat a previous poll or move it into a later measurement window.
    values = latest.pop("resources", {})
    return {k: [value, round(at - start, 3)] for k, (value, at) in values.items()
            if 0 <= now - at <= 2.5}


def system_cpu(row):
    """Per-core busy percent, or the sum of per-core percentages divided by core count."""
    cores = row.get("CPUCount")
    if type(cores) is not int or not 1 <= cores <= 64:
        return None
    per_core = row.get("PerCPUUsage")
    if isinstance(per_core, list) and len(per_core) == cores:
        values = [c.get("CPU_TotalLoad") for c in per_core if isinstance(c, dict)]
        if len(values) == cores and all(valid(v, 100) for v in values):
            return sum(values) / cores
    usage = row.get("SystemCPUUsage")
    total = usage.get("CPU_TotalLoad") if isinstance(usage, dict) else None
    return total / cores if valid(total, 100 * cores) else None


class Rates:
    """Reject resets, first readings, implausible rates and cross-process deltas."""
    def __init__(self):
        self.previous = {}

    def add(self, result, key, owner, value, clock, scale=1/1024, maximum=1e8):
        previous = self.previous.get(key)
        if not valid(clock, 1e12):
            return
        if previous and previous[0] == owner and clock <= previous[2]:
            return
        if not valid(value, 2**63-1):
            self.previous.pop(key, None)
            return
        self.previous[key] = owner, value, clock
        if previous is None or previous[0] != owner:
            return
        elapsed = clock - previous[2]
        if .2 <= elapsed <= 3:
            rate = (value - previous[1]) * scale / elapsed
            if valid(rate, maximum):
                result[key] = rate


def sample_row(row, system_fields, process_fields, pid, rates, clock, generation=0, clock_source="host"):
    """Read only one matching PID from the transient DVT mapping; never iterate over it."""
    result = {}
    values = row.get("System")
    if isinstance(values, (list, tuple)) and len(values) == len(system_fields):
        fields = dict(zip(system_fields, values))
        free, used = fields.get("vmFreeCount"), fields.get("vmUsedCount")
        for key, count in (("ios_free_mb", free), ("mem_mb", used)):
            if type(count) is int and valid(count, 64000000):
                result[key] = count * PAGE_BYTES / MIB
        if "mem_mb" in result and "ios_free_mb" in result:
            result["mem_total_mb"] = result["mem_mb"] + result["ios_free_mb"]
        rates.add(result, "rx_kbs", clock_source, fields.get("netBytesIn"), clock)
        rates.add(result, "tx_kbs", clock_source, fields.get("netBytesOut"), clock)
    if not pid or not process_fields:
        for key in PROCESS_RATES:
            rates.previous.pop(key, None)
        return result
    processes = row.get("Processes")
    if not isinstance(processes, dict):
        return result
    owner = pid, generation, clock_source
    data = processes.get(pid, processes.get(str(pid)))
    if not isinstance(data, (list, tuple)) or len(data) != len(process_fields):
        for key in PROCESS_RATES:
            rates.add(result, key, owner, None, clock)
        return result
    fields = dict(zip(process_fields, data))
    for field, key in (("physFootprint", "ios_footprint_mb"), ("memResidentSize", "app_rss_mb")):
        value = fields.get(field)
        if valid(value, 1e6 * MIB):
            result[key] = value / MIB
    user, kernel = fields.get("cpuTotalUser"), fields.get("cpuTotalSystem")
    total = user + kernel if valid(user, 2**62) and valid(kernel, 2**62) else None
    rates.add(result, "app_cpu_pct", owner, total, clock, scale=100 / 1e9, maximum=6400)
    rates.add(result, "ios_read_kbs", owner, fields.get("diskBytesRead"), clock)
    rates.add(result, "ios_write_kbs", owner, fields.get("diskBytesWritten"), clock)
    return result


@contextlib.asynccontextmanager
async def service(channel):
    # A partial DTX handshake can stall independently of the other services.
    stack = contextlib.AsyncExitStack()
    try:
        yield await asyncio.wait_for(stack.enter_async_context(channel), 6)
    finally:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(stack.aclose(), 1)


async def next_record(iterator):
    return await asyncio.wait_for(anext(iterator), 8)


async def graphics(api, dvt, latest, bundle):
    # The same initial incomplete dictionary is skipped by Graphics.fps().
    first = True
    async with service(api.graphics(dvt)) as source:
        iterator = aiter(source)
        while True:
            sample = await next_record(iterator)
            if not isinstance(sample, dict):
                continue
            if first:
                first = False
                continue
            fps = sample.get("CoreAnimationFramesPerSecond")
            if valid(fps, 500):
                latest.update(fps=fps, frame_state="ok", frame_at=time.monotonic())
            publish(latest, {key: sample[field] for field, key in GPU.items() if valid(sample.get(field), 100)})


async def sysmon(api, dvt, latest, bundle):
    async with service(api.info(dvt)) as info:
        supported = await asyncio.wait_for(info.sysmon_system_attributes(), 4)
        systems = [key for key in SYSTEM if key in supported]
        processes = []
        if bundle:
            with contextlib.suppress(Exception):
                supported = await asyncio.wait_for(info.sysmon_process_attributes(), 4)
                processes = [key for key in PROCESS if key in supported]
        tick = None
        with contextlib.suppress(Exception):
            values = await asyncio.wait_for(info.mach_time_info(), 3)
            if 0 < values[1] <= 1e9 and 0 < values[2] <= 1e9:
                tick = values[1] / values[2] / 1e9

    first = True
    rates = Rates()
    async with service(api.sysmon(dvt, processes, systems, interval_ms=1000)) as source:
        iterator = aiter(source)
        while True:
            row = await next_record(iterator)
            if not isinstance(row, dict):
                continue
            timestamp = row.get("EndMachAbsTime")
            if tick and valid(timestamp, 2**63-1):
                clock, source_name = timestamp * tick, "mach"
            else:
                clock, source_name = time.monotonic(), "host"
            pid, generation = identity(bundle, latest)
            result = sample_row(row, systems, processes, pid, rates, clock, generation, source_name)
            if "SystemCPUUsage" in row:
                if not first:
                    cpu = system_cpu(row)
                    if cpu is not None:
                        result["cpu_pct"] = cpu
                first = False
            del row
            if result:
                latest["system_state"] = "ok"
            publish(latest, result)


async def target(api, dvt, latest, bundle):
    """Resolve exactly one user-supplied Bundle ID, without enumerating installed apps."""
    async with service(api.control(dvt)) as control:
        while True:
            pid = await asyncio.wait_for(control.process_identifier_for_bundle_identifier(bundle), 2)
            if type(pid) is not int or not 1 <= pid < 2**31:
                pid = None
            set_target(latest, pid, "ok" if pid else "absent")
            await asyncio.sleep(1)


async def network(api, dvt, latest, bundle):
    while True:
        owner = identity(bundle, latest)
        pid = owner[0]
        if not pid:
            await asyncio.sleep(.5)
            continue
        rates = Rates()
        async with service(api.network(dvt, [pid], interval_ms=1000)) as source:
            iterator = aiter(source)
            while identity(bundle, latest) == owner:
                records = await next_record(iterator)
                if identity(bundle, latest) != owner:
                    break
                item = records.get(pid, records.get(str(pid))) if isinstance(records, dict) else None
                if not isinstance(item, dict) or str(item.get("pid", pid)) != str(pid):
                    continue
                timestamp = item.get("time")
                if isinstance(timestamp, datetime):
                    clock, source_name = timestamp.timestamp(), "nsdate"
                else:
                    clock, source_name = time.monotonic(), "host"
                counter_owner = owner, source_name
                result = {}
                for direction in ("rx", "tx"):
                    rates.add(result, "ios_app_" + direction + "_kbs", counter_owner,
                              item.get("net." + direction + ".bytes"), clock)
                    rates.add(result, "ios_app_" + direction + "_pps", counter_owner,
                              item.get("net." + direction + ".packets"), clock, scale=1)
                publish(latest, result)


async def isolated(name, run, api, dvt, latest, bundle):
    # A denied optional service never cancels the remaining channels.
    for delay in (0, 2, 4):
        if delay:
            await asyncio.sleep(delay)
        try:
            await run(api, dvt, latest, bundle)
        except Exception:
            latest[name + "_state"] = "unavailable"
            if name == "target":
                set_target(latest, None, "unavailable")
            if name == "frame":
                latest.pop("fps", None)


async def monitor(api, dvt, latest, bundle):
    channels = {"frame": graphics, "system": sysmon}
    if bundle:
        channels.update(target=target, network=network)
    tasks = {key: asyncio.create_task(isolated(key, run, api, dvt, latest, bundle))
             for key, run in channels.items()}
    try:
        while (not tasks["frame"].done() or not tasks["system"].done()
               or (bundle and not tasks["network"].done() and not tasks["target"].done())):
            await asyncio.sleep(.5)
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
