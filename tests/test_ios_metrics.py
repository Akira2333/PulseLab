"""Offline DVT contract tests. No USB, pairing, application launch or network I/O."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from pulselab.ios import IOSMonitor, SampleBuilder
from pulselab.projects import export_project, import_project
from pulselab.store import Store
from tools import ios_metrics as metrics


def system_row(end=1000, used=256, free=128):
    return {"System": [free, used, end * 1024, end * 2048],
            "CPUCount": 2, "SystemCPUUsage": {"CPU_TotalLoad": 125}}


def app_row(pid, user, kernel, read=None, written=None):
    return {"Processes": {pid: [20 * metrics.MIB, 31 * metrics.MIB, user, kernel, read, written]}}


class Conversion(unittest.TestCase):
    def test_cpu_scope_rejects_unknown_units_and_sentinels(self):
        info = system_row()
        self.assertEqual(metrics.system_cpu(info), 62.5)
        info["PerCPUUsage"] = [{"CPU_TotalLoad": 92}, {"CPU_TotalLoad": 8}]
        self.assertEqual(metrics.system_cpu(info), 50)
        for value in (False, -1, float("nan"), 201, "120"):
            self.assertIsNone(metrics.system_cpu(dict(system_row(), SystemCPUUsage={"CPU_TotalLoad": value})))
        self.assertIsNone(metrics.system_cpu(dict(system_row(), CPUCount=0)))

    def test_counter_derivatives_reject_discontinuity_and_reset(self):
        rates = metrics.Rates()

        def read(clock, count):
            return metrics.sample_row(system_row(count), metrics.SYSTEM, [], None, rates, clock)

        first = read(10, 100)
        self.assertEqual((first["mem_mb"], first["ios_free_mb"], first["mem_total_mb"]), (4, 2, 6))
        self.assertNotIn("rx_kbs", first)
        second = read(12, 105)
        self.assertEqual((second["rx_kbs"], second["tx_kbs"]), (2.5, 5))
        self.assertNotIn("tx_kbs", read(13, 2))
        self.assertNotIn("rx_kbs", read(18, 8))
        self.assertEqual(read(19, 8)["rx_kbs"], 0)
        self.assertNotIn("rx_kbs", read(19, 20))

    def test_rates_ignore_delayed_and_duplicate_packets_without_corrupting_baseline(self):
        rates = metrics.Rates()
        result = {}
        rates.add(result, "rx_kbs", None, 1024, 5)
        rates.add(result, "rx_kbs", None, 12000, 5)
        rates.add(result, "rx_kbs", None, 6000, 4)
        rates.add(result, "rx_kbs", None, None, 3)
        self.assertEqual(result, {})
        rates.add(result, "rx_kbs", None, 4096, 6)
        self.assertEqual(result, {"rx_kbs": 3})

    def test_clock_source_changes_are_new_baselines_in_both_directions(self):
        rates = metrics.Rates()
        def read(index, clock, source):
            row = dict(system_row(index), **app_row(7, index * 100000000, 0, 4096 * index, 1024 * index))
            return metrics.sample_row(row, metrics.SYSTEM, metrics.PROCESS, 7, rates, clock, 1, source)
        for i, (stamp, source) in enumerate(((100, "mach"), (90000, "host"), (102, "mach"))):
            p = read(i, stamp, source)
            self.assertFalse({"rx_kbs", "tx_kbs", *metrics.PROCESS_RATES} & p.keys())
        p = read(3, 103, "mach")
        self.assertEqual((p["rx_kbs"], p["app_cpu_pct"], p["ios_read_kbs"]), (1, 10, 4))

    def test_target_temporary_loss_and_reuse_break_cpu_and_disk_deltas(self):
        rates = metrics.Rates()
        latest = {}
        def row(t):
            pid, generation = metrics.identity("org.reader", latest)
            data = app_row(42, t * 100000000, 0, 1024 * t, 4096 * t)
            return metrics.sample_row(data, [], metrics.PROCESS, pid, rates, t, generation)
        metrics.set_target(latest, 42, "ok")
        self.assertNotIn("ios_read_kbs", row(1))
        second = row(2)
        self.assertEqual([second[k] for k in metrics.PROCESS_RATES], [10, 1, 4])
        metrics.publish(latest, second)
        # Lose and regain the same PID before the next Sysmon row arrives.
        previous = metrics.identity("org.reader", latest)
        metrics.set_target(latest, None, "absent")
        metrics.set_target(latest, 42, "ok")
        self.assertNotEqual(previous, metrics.identity("org.reader", latest))
        self.assertFalse(set(row(3)) & set(metrics.PROCESS_RATES))
        self.assertNotIn("ios_read_kbs", latest["resources"])
        self.assertEqual(row(4)["ios_write_kbs"], 4)
        latest["pid_at"] -= 3
        self.assertFalse(row(5))
        metrics.set_target(latest, 42, "ok")
        self.assertFalse(set(row(6)) & set(metrics.PROCESS_RATES))

    def test_only_target_numbers_are_read_and_relaunch_resets_cpu(self):
        class NoIteration(dict):
            def items(self):
                raise AssertionError("do not enumerate processes")
            def __iter__(self):
                raise AssertionError("do not enumerate processes")

        rates = metrics.Rates()
        def read(pid, t, user, kernel):
            row = app_row(str(pid), user, kernel)
            row["Processes"] = NoIteration(row["Processes"], other=["PRIVATE", 1])
            return metrics.sample_row(row, [], metrics.PROCESS, pid, rates, t)
        self.assertNotIn("app_cpu_pct", read(123, 1, 0, 0))
        second = read(123, 2, 1200000000, 300000000)
        self.assertEqual(second, dict(ios_footprint_mb=20, app_rss_mb=31, app_cpu_pct=150))
        self.assertNotIn("app_cpu_pct", read(124, 3, 1250000000, 320000000))
        self.assertNotIn("app_cpu_pct", read(124, 4, 1, 0))
        self.assertEqual(metrics.sample_row(app_row(123, 9, 8), [], metrics.PROCESS, None, rates, 5), {})

    def test_host_allows_fresh_bounded_numbers_only(self):
        event = dict(at=9, resources={"cpu_pct": [18, 9], "gpu_pct": [101, 9],
                                     "app_cpu_pct": [180, 9], "ios_footprint_mb": [42, 9],
                                     "ios_app_rx_kbs": [4, 3], "app_rss_mb": [2, 10],
                                     "tx_kbs": [True, 9], "raw": ["SECRET", 9]})
        host = SampleBuilder()
        p = host.sample(event, 0)
        self.assertEqual(host.resources, {"cpu_pct":18})
        self.assertTrue(p["is_foreground"])
        self.assertIsNone(p["fps"])
        target = SampleBuilder("usb", "org.example.Reader")
        q = target.sample(event, 0)
        self.assertEqual(target.resources, {"cpu_pct":18, "app_cpu_pct":180, "ios_footprint_mb":42})
        self.assertNotIn("SECRET", str(q))
        event["at"] = 10
        event["resources"].pop("app_rss_mb")
        self.assertIn("error", target.sample(event, 1))
        self.assertEqual(target.resources, {})

    def test_pending_queue_cannot_reemit_or_reuse_expired_measurements(self):
        latest = {}
        with patch.object(metrics.time, "monotonic", return_value=20):
            metrics.publish(latest, {"cpu_pct": 12})
        with patch.object(metrics.time, "monotonic", return_value=23):
            metrics.publish(latest, {"gpu_pct": 3})
        self.assertEqual(metrics.take(latest, 15, 23), {"gpu_pct":[3, 8]})
        self.assertEqual(metrics.take(latest, 15, 24), {})


@asynccontextmanager
async def one_stream(records):
    async def stream():
        for record in records:
            yield record
    yield stream()


class Services(unittest.IsolatedAsyncioTestCase):
    async def test_graphics_rejects_first_and_keeps_real_zero_without_inventing_timings(self):
        records = [{"CoreAnimationFramesPerSecond": 120, "Device Utilization %": 100},
                   {"CoreAnimationFramesPerSecond": 0, "Device Utilization %": 17.5,
                    "Renderer Utilization %": 89, "Tiler Utilization %": 91}]
        api = SimpleNamespace(graphics=lambda _: one_stream(records))
        latest = {}
        with self.assertRaises(StopAsyncIteration):
            await metrics.graphics(api, None, latest, "")
        self.assertEqual(latest["fps"], 0)
        self.assertEqual(set(latest["resources"]), {"gpu_pct", "gpu_renderer_pct", "gpu_tiler_pct"})
        self.assertEqual(latest["resources"]["gpu_renderer_pct"][0], 89)
        self.assertEqual(latest["resources"]["gpu_tiler_pct"][0], 91)
        self.assertEqual(latest["resources"]["gpu_pct"][0], 17.5)
        self.assertNotIn("frame_intervals_ms", latest)

    async def test_renderer_and_tiler_cannot_substitute_for_device_utilization(self):
        entries = [{}, {"Renderer Utilization %": 0, "Tiler Utilization %": 128}]
        api = SimpleNamespace(graphics=lambda _: one_stream(entries))
        latest = {}
        with self.assertRaises(StopAsyncIteration):
            await metrics.graphics(api, None, latest, "")
        self.assertEqual(set(latest["resources"]), {"gpu_renderer_pct"})
        self.assertEqual(latest["resources"]["gpu_renderer_pct"][0], 0)
        self.assertNotIn("fps", latest)

    async def test_sysmon_only_requests_supported_numeric_attributes(self):
        class Info:
            async def sysmon_process_attributes(self):
                return [*metrics.PROCESS, "name", "pid"]
            async def sysmon_system_attributes(self):
                return [*metrics.SYSTEM, "threadCount"]
            async def mach_time_info(self):
                return [0, 1, 1]
        @asynccontextmanager
        async def info(_):
            yield Info()
        for bundle in ("org.example.App", ""):
            def sysmon(dvt, processes, systems, interval_ms):
                self.assertEqual(interval_ms, 1000)
                self.assertEqual(processes, list(metrics.PROCESS) if bundle else [])
                self.assertEqual(systems, list(metrics.SYSTEM))
                return one_stream([dict(system_row(1), EndMachAbsTime=1000000000),
                                   dict(system_row(3), EndMachAbsTime=2000000000)])
            latest = {}
            with self.assertRaises(StopAsyncIteration):
                await metrics.sysmon(SimpleNamespace(info=info, sysmon=sysmon), None, latest, bundle)
            self.assertEqual(latest["resources"]["cpu_pct"][0], 62.5)
            self.assertEqual(latest["resources"]["rx_kbs"][0], 2)

    async def test_target_replaced_and_malformed_reply_cannot_keep_a_pid(self):
        calls = []
        ready = asyncio.Event()
        class Control:
            async def process_identifier_for_bundle_identifier(self, bundle):
                calls.append(bundle)
                ready.set()
                return -1

        @asynccontextmanager
        async def control(_):
            yield Control()
        latest = dict(pid=99, pid_at=time.monotonic(), resources={"app_cpu_pct": (99, 10), "cpu_pct": (20, 10)})
        task = asyncio.create_task(metrics.target(SimpleNamespace(control=control), None, latest, "org.demo"))
        try:
            await asyncio.wait_for(ready.wait(), 1)
            for _ in range(10):
                if latest.get("target_state") == "absent":
                    break
                await asyncio.sleep(0)
            self.assertEqual(calls, ["org.demo"])
            self.assertIsNone(latest["pid"])
            self.assertEqual(latest["resources"], {"cpu_pct": (20, 10)})
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_failed_graphics_does_not_cancel_system_stream(self):
        started = asyncio.Event()
        finished = asyncio.Event()

        async def rejected(*args):
            raise OSError("denied")

        async def healthy(api, dvt, latest, bundle):
            metrics.publish(latest, {"cpu_pct": 25})
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                finished.set()
        latest = {}
        with patch.object(metrics, "graphics", rejected), patch.object(metrics, "sysmon", healthy):
            task = asyncio.create_task(metrics.monitor(None, None, latest, ""))
            try:
                await asyncio.wait_for(started.wait(), 1)
                self.assertEqual(latest["frame_state"], "unavailable")
                self.assertEqual(latest["resources"]["cpu_pct"][0], 25)
                self.assertFalse(task.done())
                self.assertFalse(finished.is_set())
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(finished.is_set())

    async def test_target_network_missing_nsdate_reestablishes_baseline(self):
        from datetime import datetime, timezone
        snapshots = []
        latest = {"pid":7, "pid_at":time.monotonic()}
        @asynccontextmanager
        async def network(*args, **kwargs):
            async def records():
                for i, stamp in enumerate((100, None, 102, 103)):
                    dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp is not None else None
                    yield {7: {"time":dt, "net.rx.bytes":i*4096, "net.tx.packets":i*17}}
                    snapshots.append(latest.pop("resources", {}))
            yield records()
        with self.assertRaises(StopAsyncIteration):
            await metrics.network(SimpleNamespace(network=network), None, latest, "org.demo")
        self.assertEqual(snapshots[:3], [{}, {}, {}])
        self.assertEqual(snapshots[3]["ios_app_rx_kbs"][0], 4)
        self.assertEqual(snapshots[3]["ios_app_tx_pps"][0], 17)

    async def test_target_network_does_not_mix_other_pids(self):
        observed = []
        def network(_, pids, interval_ms):
            observed.append((pids, interval_ms))
            return one_stream([{7: {"net.rx.bytes": 100, "net.tx.bytes": 300,
                                   "net.rx.packets": 12, "net.tx.packets": 40}},
                               {9: {"net.rx.bytes": 10485760, "net.tx.bytes": 999}},
                               {7: {"net.rx.bytes": 2148, "net.tx.bytes": 4396,
                                   "net.rx.packets": 32, "net.tx.packets": 82}}])
        latest = {"pid": 7, "pid_at": time.monotonic()}
        from datetime import datetime, timezone
        def dated(_, pids, interval_ms):
            @asynccontextmanager
            async def records():
                async with network(_, pids, interval_ms) as rows:
                    async def dated_rows():
                        t = 1
                        async for row in rows:
                            for item in row.values():
                                item["time"] = datetime.fromtimestamp(t, timezone.utc)
                            t += 1
                            yield row
                    yield dated_rows()
            return records()
        with self.assertRaises(StopAsyncIteration):
            await metrics.network(SimpleNamespace(network=dated), None, latest, "org.example.App")
        self.assertEqual(observed, [([7], 1000)])
        self.assertEqual(latest["resources"]["ios_app_rx_kbs"][0], 1)
        self.assertEqual(latest["resources"]["ios_app_tx_kbs"][0], 2)
        self.assertEqual(latest["resources"]["ios_app_rx_pps"][0], 10)
        self.assertEqual(latest["resources"]["ios_app_tx_pps"][0], 21)


class TargetSession(unittest.TestCase):
    def test_profile_and_target_survive_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory)/"lab.db")
            ios = IOSMonitor(directory, store)
            first = threading.Event()
            device = dict(id="ios-0123456789abcdef", model="Test Phone", version="18.4.1",
                          build="DEMO01", transport="wifi")
            ios.devices[device["id"]] = device
            args = dict(device=device["id"], bundle_id="com.example.Example-1", profile={"target_fps":30})

            def events(python, script, stop, device_id, transport, bundle_id):
                self.assertEqual(bundle_id, args["bundle_id"])
                yield dict(kind="connected", **device)
                for n in (1, 2):
                    yield dict(kind="sample", at=n, fps=30, frame_rx=n, resources={"app_cpu_pct":[155,n]})
                first.set()
                stop.wait(3)

            with (patch("pulselab.ios.locate", return_value=(Path(__file__), Path(__file__))),
                  patch("pulselab.ios._events", events)):
                for wrong in (dict(bundle_id="com..example"), dict(bundle_id=None),
                              dict(profile={"target_fps":0}), dict(profile={"duration":30}),
                              dict(profile={"target_fps":30, "fps_floor":45})):
                    with self.assertRaises(ValueError):
                        ios.handle("ios-start", dict(args, **wrong))
                self.assertFalse(store.runs())
                try:
                    rid = ios.handle("ios-start", args)
                    self.assertTrue(first.wait(3), ios.state()["error"])
                    self.assertEqual(ios.state()["resources"], {"app_cpu_pct":155})
                    self.assertEqual(ios.state()["bundle_id"], args["bundle_id"])
                    ios.handle("ios-stop", {"id":rid})
                finally:
                    ios.close()
            copied = import_project(store, export_project(store, rid))
            self.assertEqual(store.meta(copied)["package"], args["bundle_id"])
            self.assertEqual(store.context(copied)["profile"]["target_fps"], 30)
            self.assertEqual(store.context(copied)["profile"]["fps_floor"], 30)
            self.assertEqual(store.points(copied)[0]["app_cpu_pct"], 155)
