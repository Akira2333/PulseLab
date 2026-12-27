"""Optional network-only iOS bridge. Nothing imports pymobiledevice3 in the desktop process.

The subprocess speaks one bounded JSON object per line. Only pre-paired devices are
used. No IP, device name, UDID, pair record, raw registry or exception leaves here.
"""
import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import math
import os
import re
import sys
import threading
import time
from importlib.metadata import version
from types import SimpleNamespace


REQUIRED = "11.84.0"


def dependencies():
    if version("pymobiledevice3") != REQUIRED:
        raise RuntimeError("version")
    from pymobiledevice3.lockdown import get_mobdev2_lockdowns, create_using_mobdev2
    from pymobiledevice3.services.diagnostics import BatteryInfo, DiagnosticsService
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.graphics import Graphics
    from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel, TunnelProvider
    from pymobiledevice3.remote.tunnel_service import CoreDeviceTunnelProxy
    return SimpleNamespace(browse=get_mobdev2_lockdowns, connect=create_using_mobdev2,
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


async def scan(api):
    seen = set()
    async for _, client in api.browse(only_paired=True, timeout=3):
        async with client:
            device = device_info(client)
            if device and device["id"] not in seen:
                emit("device", **device)
                seen.add(device["id"])
    emit("done")


def number(value):
    return value if type(value) in (int, float) and -1e13 < value < 1e13 and math.isfinite(value) else None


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
    return dict(updated=number(raw.get("UpdateTime")), ma=number(info.instant_amperage),
                mv=number(info.voltage), level=number(info.level), charging=flag("IsCharging"),
                plugged=flag("ExternalConnected"), capacity=number(info.full_charge_capacity),
                design=number(info.design_capacity), temperature=number(info.temperature))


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
async def graphics_connection(api, client, address):
    """Use only the selected paired Wi-Fi transport, never a default USB device."""
    async def provider():
        # Give the DVT tunnel a separate lockdown channel, so it cannot consume
        # a diagnostics response or close the diagnostics session on teardown.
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
            # Optional pre-existing network pairing. No USB fallback or auto-pair.
            remote = api.tunnel(serial=client.udid, remotepairing=True, autopair=False)
            rsd = await asyncio.wait_for(stack.enter_async_context(remote), 10)
        if rsd.udid != client.udid:
            raise ValueError("RSD device mismatch")
        dvt = await asyncio.wait_for(stack.enter_async_context(api.dvt(rsd)), 8)
        gfx = await asyncio.wait_for(stack.enter_async_context(api.graphics(dvt)), 6)
        yield gfx


async def frames_loop(api, client, address, latest):
    try:
        async with graphics_connection(api, client, address) as graphics:
            # fps() already rejects the incomplete initial report. A real zero is meaningful.
            stream = graphics.fps()
            while True:
                value = number(await asyncio.wait_for(stream.__anext__(), 8))
                if value is not None and 0 <= value <= 500:
                    latest.update(fps=value, frame_state="ok", frame_at=time.monotonic())
    except Exception:
        latest["frame_state"] = "unavailable"


async def stream(api, client, address, device, stop):
    latest = dict(frame_state="starting", battery_state="starting")
    start = time.monotonic()
    channels = {
        "battery": lambda: battery_loop(api, client, latest),
        "frame": lambda: frames_loop(api, client, address, latest),
    }
    tasks = {key: asyncio.create_task(connect()) for key, connect in channels.items()}
    attempts = dict.fromkeys(channels, 0)
    retry_at = dict.fromkeys(channels, start + 2)
    try:
        emit("connected", **device)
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
            if not fresh_frame and not fresh_battery and (
                    all(t.done() for t in tasks.values()) or min(fa, ba) > 42):
                emit("error", reason="lost" if "frame_at" in latest or "battery_at" in latest else "no_channels")
                return
            # Keep a live channel independent. Retry only the lost service, with a bound.
            for key, task in tasks.items():
                if task.done() and attempts[key] < 3 and now >= retry_at[key]:
                    attempts[key] += 1
                    retry_at[key] = now + 2 ** (attempts[key] + 1)
                    latest[key + "_state"] = "starting"
                    tasks[key] = asyncio.create_task(channels[key]())
            if "frame_at" not in latest and "battery_at" not in latest:
                continue
            emit("sample", at=round(now-start, 3), fps=value if fresh_frame else None,
                 frame_state=latest["frame_state"], battery_state=latest["battery_state"],
                 battery=battery if fresh_battery else None,
                 frame_rx=round(now-start-fa, 3) if value is not None and fresh_frame else None,
                 battery_rx=round(now-start-ba, 3) if battery and fresh_battery else None)
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)


async def run(device, api):
    if device is None:
        await asyncio.wait_for(scan(api), 16)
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
    async for address, client in api.browse(only_paired=True, timeout=3):
        async with client:
            info = device_info(client)
            if info and info["id"] == device:
                await stream(api, client, address, info, stop)
                return
    emit("error", reason="offline")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "scan", "stream"])
    parser.add_argument("device", nargs="?")
    args = parser.parse_args()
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
        asyncio.run(run(args.device if args.action == "stream" else None, api))
    except (BrokenPipeError, KeyboardInterrupt):
        return 1
    except Exception:
        emit("error", reason="network")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
