"""Optional USB and Wi-Fi iOS bridge. Nothing imports pymobiledevice3 in the desktop process.

The subprocess speaks one bounded JSON object per line. Only pre-paired devices are
used. No IP, device name, UDID, pair record, raw registry or exception leaves here.
"""
import argparse
import asyncio
import contextlib
import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import sys
import threading
import time
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace


REQUIRED = "11.84.0"


def dependencies():
    if version("pymobiledevice3") != REQUIRED:
        raise RuntimeError("version")
    from pymobiledevice3.lockdown import get_mobdev2_lockdowns, create_using_mobdev2, create_using_usbmux
    from pymobiledevice3.usbmux import list_devices
    from pymobiledevice3.services.diagnostics import BatteryInfo, DiagnosticsService
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.graphics import Graphics
    from pymobiledevice3.services.dvt.instruments.device_info import DeviceInfo
    from pymobiledevice3.services.dvt.instruments.sysmontap import Sysmontap
    from pymobiledevice3.services.dvt.instruments.process_control import ProcessControl
    from pymobiledevice3.services.dvt.instruments.network_statistics import NetworkStatistics
    from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel, TunnelProvider
    from pymobiledevice3.remote.tunnel_service import CoreDeviceTunnelProxy
    # -I intentionally excludes the script directory from sys.path. Load only
    # our named sibling and never search other writable locations for plugins.
    spec = importlib.util.spec_from_file_location("ios_metrics", Path(__file__).with_name("ios_metrics.py"))
    metrics = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(metrics)
    return SimpleNamespace(browse=get_mobdev2_lockdowns, connect=create_using_mobdev2,
                           info=DeviceInfo, sysmon=Sysmontap, control=ProcessControl,
                           network=NetworkStatistics, metrics=metrics,
                           usb_list=list_devices, usb_connect=create_using_usbmux,
                           decode=BatteryInfo.from_ioregistry, diagnostics=DiagnosticsService,
                           dvt=DvtProvider, graphics=Graphics, tunnel=UserspaceRsdTunnel,
                           provider=TunnelProvider, proxy=CoreDeviceTunnelProxy.create)


def emit(kind, **fields):
    text = json.dumps(dict(kind=kind, **fields), allow_nan=False, separators=(",", ":"))
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def device_info(client):
    values = client.all_values
    udid = client.udid
    if not client.paired or not udid or values.get("DeviceClass") not in ("iPhone", "iPad"):
        return None
    return dict(id="ios-" + hashlib.sha256(("PulseLab:iOS:" + udid).encode()).hexdigest()[:16],
                model=client.display_name or client.product_type or values["DeviceClass"],
                version=client.product_version, build=client.product_build_version or "")


async def open_usb(api, serial):
    # Never let a missing serial select the first phone or usbmuxd's Wi-Fi entry.
    if not isinstance(serial, str) or not serial:
        raise ValueError("missing USB identifier")
    return await asyncio.wait_for(
        api.usb_connect(serial=serial, connection_type="USB", autopair=False), 4)


async def candidates(api, transport):
    """Yield one connection at a time. An absent network address means wired USB."""
    if transport == "wifi":
        async for address, client in api.browse(only_paired=True, timeout=3):
            if address:
                yield address, client
            else:
                await client.close()
        return
    if transport != "usb":
        raise ValueError("invalid transport")
    for mux in await asyncio.wait_for(api.usb_list(), 4):
        if not mux.is_usb or not mux.serial:
            continue
        try:
            client = await open_usb(api, mux.serial)
        except Exception:
            # A locked or recently disconnected device must not hide the others.
            continue
        if not client.paired or not client.udid or not mux.matches_udid(client.udid):
            await client.close()
            continue
        yield None, client


async def scan(api, transport="wifi"):
    seen = set()
    async for _, client in candidates(api, transport):
        async with client:
            device = device_info(client)
            if device and device["id"] not in seen:
                emit("device", transport=transport, **device)
                seen.add(device["id"])
    emit("done")


def number(value):
    return value if type(value) in (int, float) and -1e13 < value < 1e13 and math.isfinite(value) else None


BATTERY_RANGES = {
    "ma": (-30000, 30000), "mv": (2000, 10000), "level": (0, 100),
    "capacity": (100, 50000), "design": (100, 50000), "temperature": (-30, 100),
}


def battery_payload(api, raw):
    if not isinstance(raw, dict) or not raw:
        return None
    info = api.decode(raw)
    # Do not infer "unplugged" from a missing field. Booleans encoded as
    # 0/1 are also seen in plists. Other encodings must be re-validated.
    def flag(key):
        value = raw.get(key)
        if type(value) in (bool, int) and value in (0, 1):
            return bool(value)
        return None
    packet = dict(updated=number(raw.get("UpdateTime")), ma=number(info.instant_amperage),
                  mv=number(info.voltage), level=number(info.level), charging=flag("IsCharging"),
                  plugged=flag("ExternalConnected"), capacity=number(info.full_charge_capacity),
                  design=number(info.design_capacity), temperature=number(info.temperature))
    # A nonempty registry or UpdateTime alone is not evidence of telemetry.
    for key, (low, high) in BATTERY_RANGES.items():
        if packet[key] is not None and not low <= packet[key] <= high:
            packet[key] = None
    if any(packet[key] is not None for key in (*BATTERY_RANGES, "charging", "plugged")):
        return packet
    return None


async def battery_loop(api, client, latest):
    """Keep power working even if the separate developer service cannot start."""
    try:
        async with api.diagnostics(client) as service:
            while True:
                t0 = time.monotonic()
                raw = await asyncio.wait_for(service.get_battery(), 5)
                packet = battery_payload(api, raw)
                if packet is None:
                    latest["battery_state"] = "missing"
                    return
                latest.update(battery=packet, battery_state="ok", battery_at=time.monotonic())
                await asyncio.sleep(max(.05, 1 - (time.monotonic() - t0)))
    except Exception:
        latest["battery_state"] = "unavailable"


@contextlib.asynccontextmanager
async def dvt_connection(api, client, address):
    """Constrain all developer channels to the chosen device and transport."""
    async def provider():
        # Give the DVT tunnel a separate lockdown channel, so it cannot consume
        # a diagnostics response or close the diagnostics session on teardown.
        if address is None:
            other = await open_usb(api, client.udid)
        else:
            other = await api.connect(hostname=address, udid=client.udid, timeout=4)
        try:
            if not other.paired or other.udid != client.udid:
                raise ValueError("device mismatch")
            return api.provider(await api.proxy(other), other)
        except BaseException:
            await other.close()
            raise

    m = re.match(r"^(\d+)\.(\d+)", client.product_version)
    if not m or tuple(map(int, m.groups())) < (17, 4):
        raise RuntimeError("unsupported")
    async with contextlib.AsyncExitStack() as stack:
        try:
            tunnel = api.tunnel(provider_factory=provider, autopair=False)
            rsd = await asyncio.wait_for(stack.enter_async_context(tunnel), 12)
        except Exception:
            # Wired runs must not silently switch transports when the cable is removed.
            if address is None:
                raise
            # Optional pre-existing network pairing. No USB fallback or auto-pair.
            remote = api.tunnel(serial=client.udid, remotepairing=True, autopair=False)
            rsd = await asyncio.wait_for(stack.enter_async_context(remote), 10)
        if rsd.udid != client.udid:
            raise ValueError("RSD device mismatch")
        yield await asyncio.wait_for(stack.enter_async_context(api.dvt(rsd)), 8)


async def developer_loop(api, client, address, latest, bundle):
    try:
        async with dvt_connection(api, client, address) as dvt:
            await api.metrics.monitor(api, dvt, latest, bundle)
    except Exception:
        latest["frame_state"] = "unavailable"
        latest["system_state"] = "unavailable"
        latest["target_state"] = "unavailable"
    finally:
        if bundle:
            api.metrics.set_target(latest, None, "unavailable")


async def stream(api, client, address, device, stop, bundle=""):
    latest = dict(frame_state="starting", battery_state="starting")
    start = time.monotonic()
    channels = {
        "battery": lambda: battery_loop(api, client, latest),
        "frame": lambda: developer_loop(api, client, address, latest, bundle),
    }
    tasks = {key: asyncio.create_task(connect()) for key, connect in channels.items()}
    attempts = dict.fromkeys(channels, 0)
    retry_at = dict.fromkeys(channels, start + 2)
    try:
        emit("connected", transport="usb" if address is None else "wifi", **device)
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), 1)
                break
            except asyncio.TimeoutError:
                pass
            now = time.monotonic()
            fa = now - latest.get("frame_at", start)
            ba = now - latest.get("battery_at", start)
            # Each new value enters at most one tick, never carry over cached FPS.
            value = latest.pop("fps", None)
            battery = latest.pop("battery", None)
            fresh_frame = fa <= 2.5 and latest["frame_state"] == "ok"
            fresh_battery = ba <= 2.5 and latest["battery_state"] == "ok"
            ra = now - latest.get("resource_at", start)
            received = any(k in latest for k in ("frame_at", "battery_at", "resource_at"))
            fresh_resource = "resource_at" in latest and ra <= 2.5
            # Both channels can fail in the same tick. Keep waiting through the
            # backoff until all retries finish, bounded by the no-data deadline.
            exhausted = all(task.done() and attempts[key] >= 3 for key, task in tasks.items())
            if not (fresh_frame or fresh_battery or fresh_resource) and (
                    exhausted or min(fa, ba, ra) > 42):
                emit("error", reason="lost" if received else "no_channels")
                return
            # Keep a live channel independent. Retry only the lost service, with a bound.
            for key, task in tasks.items():
                if task.done() and attempts[key] < 3 and now >= retry_at[key]:
                    attempts[key] += 1
                    retry_at[key] = now + 2 ** (attempts[key] + 1)
                    latest[key + "_state"] = "starting"
                    tasks[key] = asyncio.create_task(channels[key]())
            if not received:
                continue
            emit("sample", at=round(now-start, 3), fps=value if fresh_frame else None,
                 resources=api.metrics.take(latest, start, now),
                 system_state=latest.get("system_state"), target_state=latest.get("target_state"),
                 frame_state=latest["frame_state"], battery_state=latest["battery_state"],
                 battery=battery if fresh_battery else None,
                 frame_rx=round(now-start-fa, 3) if value is not None and fresh_frame else None,
                 battery_rx=round(now-start-ba, 3) if battery and fresh_battery else None)
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)


async def run(device, api, transport="wifi", bundle=""):
    if device is None:
        await asyncio.wait_for(scan(api, transport), 22)
        return
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()

    def watch_parent():
        # Closing stdin requests a graceful stop; a lost parent also closes this pipe.
        try:
            os.read(0, 1)
            loop.call_soon_threadsafe(stop.set)
        except (OSError, RuntimeError):
            pass
    threading.Thread(target=watch_parent, daemon=True).start()
    async for address, client in candidates(api, transport):
        async with client:
            info = device_info(client)
            if info and info["id"] == device:
                await stream(api, client, address, info, stop, bundle)
                return
    emit("error", reason="usb_offline" if transport == "usb" else "offline")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "scan", "stream"])
    parser.add_argument("device", nargs="?")
    parser.add_argument("--transport", choices=["wifi", "usb"], default="wifi")
    parser.add_argument("--bundle-id", default="")
    args = parser.parse_args()
    if args.bundle_id and (args.action != "stream" or len(args.bundle_id) > 255 or
                           not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*", args.bundle_id)):
        parser.error("invalid bundle identifier")
    if args.action == "stream" and not re.fullmatch("ios-[0-9a-f]{16}", args.device or ""):
        parser.error("select a discovered device")
    logging.disable(logging.CRITICAL)
    try:
        api = dependencies()
    except Exception:
        emit("error", reason="dependencies")
        return 2
    if args.action == "check":
        emit("ready", package=REQUIRED, python=".".join(map(str, sys.version_info[:3])))
        return 0
    try:
        asyncio.run(run(args.device if args.action == "stream" else None, api, args.transport, args.bundle_id))
    except (BrokenPipeError, KeyboardInterrupt):
        return 1
    except asyncio.TimeoutError:
        emit("error", reason="timeout")
        return 3
    except Exception:
        emit("error", reason="usb" if args.transport == "usb" else "network")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
