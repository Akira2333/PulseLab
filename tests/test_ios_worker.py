"""Contract tests for the isolated worker. No network probing, USB calls or device pairing."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from pulselab.ios import _events, ERRORS
from tools import ios_worker as worker


class Client:
    product_version = "18.3"
    product_build_version = "DEMO01"
    display_name = "Test Phone"
    product_type = "TestPhone1,1"
    paired = True

    def __init__(self, udid="NOT-A-REAL-UDID", device="iPhone"):
        self.udid = udid
        self.all_values = dict(DeviceClass=device, DeviceName="PRIVATE", SerialNumber="SECRET")
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        self.closed = True


class TickClock:
    """Advance the worker clock independently of the real asyncio scheduler."""
    def __init__(self):
        self.now = 0
        self.stopped = False

    def monotonic(self):
        return self.now

    def is_set(self):
        return self.stopped

    async def wait(self):
        await asyncio.sleep(0)
        self.now += 1
        raise asyncio.TimeoutError


class WirelessPath(unittest.IsolatedAsyncioTestCase):
    async def test_scan_emits_only_paired_supported_hashes(self):
        clients=[Client(),Client(),Client("other","AppleTV"),Client("unpaired"),Client("tablet","iPad")]
        clients[3].paired=False

        async def browse(**options):
            self.assertEqual(options,dict(only_paired=True,timeout=3))
            for c in clients:
                yield "address-not-for-output",c

        with patch.object(worker,"emit") as emit:
            await worker.scan(SimpleNamespace(browse=browse))
        self.assertTrue(all(c.closed for c in clients))
        self.assertEqual([c.args for c in emit.call_args_list],[("device",),("device",),("done",)])
        serialized=str(emit.call_args_list)
        for private in ("NOT-A-REAL-UDID","PRIVATE","SECRET","address-not-for-output"):
            self.assertNotIn(private,serialized)
        for call in emit.call_args_list[:2]:
            self.assertEqual(set(call.kwargs),{"id","model","version","build","transport"})
            self.assertEqual(call.kwargs["transport"], "wifi")
            self.assertRegex(call.kwargs["id"],"^ios-[0-9a-f]{16}$")

    async def test_wifi_dvt_path_remote_fallback_and_target_validation(self):
        for mode in ("direct","remote","mismatch","unpaired"):
            with self.subTest(mode=mode):
                client,second=Client(),Client()
                second.paired=mode!="unpaired"
                calls=[]

                async def connect(**options):
                    calls.append(("connect",options))
                    return second

                async def proxy(connection):
                    calls.append(("proxy",connection))
                    return "service"

                @asynccontextmanager
                async def tunnel(**options):
                    self.assertFalse(options["autopair"])
                    if "provider_factory" in options:
                        provider=await options["provider_factory"]()
                        self.assertEqual(provider,("service",second))
                        await second.close()
                        if mode=="remote":
                            raise OSError
                    else:
                        calls.append(("remote",options))
                        if mode=="unpaired":
                            raise OSError
                    yield SimpleNamespace(udid="other" if mode=="mismatch" else client.udid)

                @asynccontextmanager
                async def dvt(rsd):
                    calls.append(("dvt",rsd.udid))
                    yield "DVT"

                @asynccontextmanager
                async def graphics(server):
                    self.assertEqual(server,"DVT")
                    yield "graphics"

                api=SimpleNamespace(connect=connect,proxy=proxy,provider=lambda *args:args,
                                    tunnel=tunnel,dvt=dvt,graphics=graphics)
                if mode in ("mismatch","unpaired"):
                    with self.assertRaises((ValueError,OSError)):
                        async with worker.dvt_connection(api,client,"selected-address"):
                            self.fail("wrong target")
                    self.assertNotIn("dvt",[x[0] for x in calls])
                else:
                    async with worker.dvt_connection(api,client,"selected-address") as stream:
                        self.assertEqual(stream,"DVT")
                self.assertEqual(calls[0],("connect",dict(hostname="selected-address",udid=client.udid,timeout=4)))
                if mode in ("remote","unpaired"):
                    self.assertIn(("remote",dict(serial=client.udid,remotepairing=True,autopair=False)),calls)
                self.assertTrue(second.closed)
                self.assertFalse(client.closed)

    async def test_older_os_cannot_initiate_unsupported_tunnel(self):
        client=Client()
        client.product_version="17.3.1"
        with self.assertRaisesRegex(RuntimeError,"unsupported"):
            async with worker.dvt_connection(None,client,"unavailable"):
                self.fail("Unsupported OS")

    async def test_failure_of_both_channels_ends_stream_after_all_retries(self):
        clock = TickClock()
        with (patch.object(worker, "emit") as emit, patch.object(worker, "time", clock),
              patch.object(worker, "battery_loop", return_value=None) as battery,
              patch.object(worker, "developer_loop", return_value=None) as developer):
            await asyncio.wait_for(worker.stream(SimpleNamespace(), Client(), "local", {}, clock), 3)
        self.assertEqual((battery.await_count, developer.await_count), (4, 4))
        self.assertEqual([x.args[0] for x in emit.call_args_list], ["connected", "error"])
        self.assertEqual(emit.call_args.kwargs["reason"], "no_channels")
        self.assertLessEqual(clock.now, 43)

    async def test_both_channels_can_recover_during_backoff(self):
        clock = TickClock()
        attempts = []
        packets = []
        def emit(kind, **fields):
            packets.append((kind, fields))
            if kind == "sample":
                clock.stopped = True
        async def developer(api, client, address, latest, bundle):
            attempts.append(clock.now)
            if len(attempts) == 2:
                latest.update(fps=60, frame_at=clock.now, frame_state="ok")
        api = SimpleNamespace(metrics=SimpleNamespace(take=lambda *_: {}))
        with (patch.object(worker, "emit", emit), patch.object(worker, "time", clock),
              patch.object(worker, "battery_loop", return_value=None),
              patch.object(worker, "developer_loop", developer)):
            await asyncio.wait_for(worker.stream(api, Client(), "local", {}, clock), 3)
        self.assertEqual([kind for kind, _ in packets], ["connected", "sample"])
        self.assertEqual(packets[-1][1]["fps"], 60)
        self.assertEqual(len(attempts), 2)

    async def test_hung_channels_end_at_no_data_deadline(self):
        clock = TickClock()
        async def hang(*_):
            await asyncio.sleep(60)
        with (patch.object(worker, "emit") as emit, patch.object(worker, "time", clock),
              patch.object(worker, "battery_loop", hang), patch.object(worker, "developer_loop", hang)):
            await asyncio.wait_for(worker.stream(SimpleNamespace(), Client(), "local", {}, clock), 3)
        self.assertEqual(emit.call_args.kwargs["reason"], "no_channels")
        self.assertEqual(clock.now, 43)

    async def test_unknown_registry_and_timestamp_alone_are_not_measurements(self):
        info = SimpleNamespace(instant_amperage=None, voltage=None, level=None, full_charge_capacity=None,
                               design_capacity=None, temperature=None)
        api = SimpleNamespace(decode=lambda raw: info)
        for raw in ({"Unknown": 5}, {"UpdateTime": 123}, {"IsCharging": "no"}):
            self.assertIsNone(worker.battery_payload(api, raw))
        info.voltage = -1
        self.assertIsNone(worker.battery_payload(api, {"Voltage": -1}))
        self.assertIs(worker.battery_payload(api, {"IsCharging": 0})["charging"], False)
        info.level = 0
        self.assertEqual(worker.battery_payload(api, {"CurrentCapacity": 0})["level"], 0)

    async def test_battery_boolean_and_unsigned_encoding_preserve_unknowns(self):
        info=SimpleNamespace(instant_amperage=2**64-700,voltage=3900,level=64,full_charge_capacity=None,
                             design_capacity=4100,temperature=37)
        api=SimpleNamespace(decode=lambda raw:info)
        packet=worker.battery_payload(api,dict(UpdateTime=123,IsCharging=0,ExternalConnected="0"))
        self.assertIsNone(packet["ma"])
        self.assertIs(packet["charging"],False)
        self.assertIsNone(packet["plugged"])
        self.assertIsNone(worker.battery_payload(api,{}))


class USBPath(unittest.IsolatedAsyncioTestCase):
    async def test_only_previously_paired_usb_devices_are_eligible(self):
        clients = [Client("unpaired"), Client("wrong"), Client("private"), Client("private")]
        clients[0].paired = False
        calls = []

        async def usb_list():
            def mux(key, usb=True):
                return SimpleNamespace(serial=key, is_usb=usb, matches_udid=lambda udid: udid == key)
            return [mux("network", False), mux(""), mux("locked"), mux("unpaired"),
                    mux("different"), mux("private"), mux("private")]

        async def connect(**options):
            calls.append(options)
            if options["serial"] == "locked":
                raise OSError("not accessible")
            return clients[len(calls)-2]

        with patch.object(worker, "emit") as emit:
            await worker.scan(SimpleNamespace(usb_list=usb_list, usb_connect=connect), "usb")
        self.assertTrue(all(c.closed for c in clients))
        self.assertEqual([c["serial"] for c in calls], ["locked","unpaired","different","private","private"])
        self.assertTrue(all(c["connection_type"] == "USB" and not c["autopair"] for c in calls))
        self.assertEqual([c.args[0] for c in emit.call_args_list], ["device", "done"])
        self.assertEqual(emit.call_args_list[0].kwargs["transport"], "usb")
        self.assertNotIn("private", str(emit.call_args_list))
        self.assertEqual(emit.call_args_list[0].kwargs["id"], worker.device_info(clients[-1])["id"])

    async def test_graphics_must_use_only_the_same_usb_target(self):
        for mode in ("ok", "no_service", "identity_change"):
            with self.subTest(mode=mode):
                first, other = Client(), Client()
                if mode == "identity_change":
                    other.udid = "different"
                calls = []

                async def connect(**opts):
                    calls.append(opts)
                    return other

                async def proxy(c):
                    self.assertIs(c, other)
                    if mode == "no_service":
                        raise OSError
                    return "service"

                @asynccontextmanager
                async def tunnel(**kwargs):
                    calls.append(("tunnel", sorted(kwargs)))
                    _, connection = await kwargs["provider_factory"]()
                    try:
                        yield SimpleNamespace(udid=first.udid)
                    finally:
                        await connection.close()

                @asynccontextmanager
                async def service(c):
                    yield "graphics"

                api = SimpleNamespace(usb_connect=connect, proxy=proxy, provider=lambda *a:a,
                                      tunnel=tunnel, dvt=service, graphics=service)
                if mode == "ok":
                    async with worker.dvt_connection(api, first, None) as graphics:
                        self.assertEqual(graphics, "graphics")
                else:
                    with self.assertRaises((ValueError, OSError)):
                        async with worker.dvt_connection(api, first, None):
                            self.fail("unexpected transport fallback")
                self.assertEqual(calls, [("tunnel", ["autopair", "provider_factory"]),
                                         dict(serial=first.udid, connection_type="USB", autopair=False)])
                self.assertTrue(other.closed)
                self.assertFalse(first.closed)


class WorkerProcess(unittest.TestCase):
    def invoke(self,body,transport='wifi'):
        with tempfile.TemporaryDirectory() as directory:
            script=Path(directory)/"offline_worker.py"
            script.write_text(body,encoding="utf-8")
            with patch.dict("os.environ",{"PULSELAB_TOKEN":"secret-not-to-leak"}):
                return list(_events(sys.executable,script,threading.Event(),"",transport))

    def test_explicit_transport_reaches_isolated_worker(self):
        for mode in ("wifi", "usb"):
            result = self.invoke("import json,sys\nprint(json.dumps(dict(kind='device',argv=sys.argv[1:])))\n"
                                 "print(json.dumps(dict(kind='done')))\n", mode)
            self.assertEqual(result[0]["argv"], ["scan", "--transport", mode])

    def test_isolated_child_sees_no_desktop_api_token(self):
        packets=self.invoke("import json,os,sys\n"
                            "print(json.dumps(dict(kind='device',token=os.environ.get('PULSELAB_TOKEN'),"
                            "isolated=sys.flags.isolated,action=sys.argv[1])))\n"
                            "print(json.dumps(dict(kind='done')))\n")
        self.assertEqual(packets,[dict(kind="device",token=None,isolated=1,action="scan")])

    def test_unstructured_or_oversize_ipc_is_not_parsed(self):
        for body in ("print('not json')", "print('x'*17000)", "print('[1]')"):
            with self.assertRaisesRegex(RuntimeError,ERRORS["network"]):
                self.invoke(body)

    def test_worker_error_propagates_only_known_reason(self):
        packet=dict(kind="error",reason="dependencies",details="PRIVATE")
        with self.assertRaises(RuntimeError) as e:
            self.invoke("print(%r)" % json.dumps(packet))
        self.assertEqual(str(e.exception),ERRORS["dependencies"])
