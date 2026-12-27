"""Offline MK550T unit tests. Never connect to USB or make an exposure."""
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock

from pulselab import meter


A="mk-0123456789abcdef"
B="mk-fedcba9876543210"
LINE="PORT\t"+A+"\r\n"
SECOND="PORT\t"+B+"\n"


def xyz(y="350.123",x="330",z="344",name="MK550T",key=A):
    return "\t".join(("XYZ",key,name,x,y,z))+"\r\n"


class MeterProtocol(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{"PULSELAB_MK550T_ID":""})
        env.start()
        self.addCleanup(env.stop)
        self.calls=[]
        self.listing=LINE
        self.reading=xyz()
        self.device=meter.Meter(invoke=self.invoke)
        self.addCleanup(self.device.close)

    def invoke(self,action,serial):
        self.calls.append((action,serial))
        if action=="list":
            return self.listing
        if action=="read":
            return self.reading
        raise AssertionError("unexpected action")

    def test_lazy_enumeration_and_fresh_xyz_each_time(self):
        self.assertEqual(self.calls,[])
        status=self.device.status()
        self.assertEqual(self.calls,[("list","")])
        self.assertTrue(status["available"])
        self.assertEqual(status["serial"],A)
        self.assertEqual(status["count"],1)
        self.assertAlmostEqual(self.device.measure(),350.123)
        self.reading=xyz(y="4.32E1")
        self.assertAlmostEqual(self.device.measure(),43.2)
        self.assertEqual(self.calls,[("list",""),("read",A),("read",A)])

    def test_unique_device_required_no_default_to_first(self):
        for response in ("",LINE+SECOND,LINE+LINE,"PORT\tRAW-SERIAL-ID\n","XYZ\tbackup",None,"X"*8193):
            with self.subTest(response=str(response)[:48]):
                self.listing=response
                self.assertFalse(self.device.status()["available"])
                with self.assertRaises(meter.MeterError):
                    self.device.measure()
        self.assertTrue(all(action=="list" for action,_ in self.calls))

    def test_explicit_device_and_replacement(self):
        self.listing=SECOND+LINE
        selected=meter.Meter(invoke=self.invoke,serial=A)
        self.addCleanup(selected.close)
        self.assertTrue(selected.status()["available"])
        self.assertAlmostEqual(selected.measure(),350.123)
        self.listing=SECOND
        self.assertFalse(selected.status()["available"])
        with self.assertRaisesRegex(meter.MeterError,"离线"):
            selected.measure()

    def test_reject_stale_or_malformed_data_after_success(self):
        self.assertAlmostEqual(self.device.measure(),350.123)
        for bad in ("",None,"TIMEOUT",xyz(key=B),xyz(name="MK350"),xyz()+xyz(),xyz()+"EXTRA",xyz(x="-3"),
                    xyz(z="NaN"),xyz(y="nan"),xyz(y="Infinity"),xyz(y="1e800"),xyz(y="0"),xyz(y="-1"),
                    xyz(y="5000.1"),xyz(y="0.0009"),xyz(y="3,500"),xyz(y="1_000"),xyz(z="1E40")):
            self.reading=bad
            with self.subTest(row=bad),self.assertRaises(meter.MeterError):
                self.device.measure()

    def test_luminance_range_edges(self):
        self.reading=xyz(y=".001")
        self.assertEqual(self.device.measure(),.001)
        self.reading=xyz(y="5000")
        self.assertEqual(self.device.measure(),5000.)

    def test_no_raw_host_exception_or_identifier_in_messages(self):
        def failed(*args):
            raise RuntimeError("secret instrument optical serial 1234567")
        device=meter.Meter(invoke=failed)
        s=device.status()
        self.assertFalse(s["available"])
        self.assertNotIn("1234567",str(s))
        with self.assertRaises(meter.MeterError) as err:
            device.measure()
        self.assertNotIn("1234567",str(err.exception))
        device.close()

    def test_software_close_and_inflight_cancellation(self):
        started,release=threading.Event(),threading.Event()
        def blocked(op,serial):
            if op=="read":
                started.set()
                release.wait(3)
            return self.invoke(op,serial)
        first=meter.Meter(invoke=blocked)
        failures=[]
        def run():
            try:
                first.measure()
            except meter.MeterError as err:
                failures.append(str(err))
        worker=threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            self.assertFalse(self.device.status()["available"])
            with self.assertRaisesRegex(meter.MeterError,"正在使用"):
                self.device.measure()
        finally:
            first.close()
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(failures),1)
        self.assertIn("结束",failures[0])
        self.assertFalse(first.status()["available"])
        self.assertTrue(self.device.status()["available"])

    def test_module_level_lifecycle_reuses_pinned_identity_until_close(self):
        meter.close()
        with patch.object(meter,"_default",self.device):
            self.assertTrue(meter.status()["available"])
            self.assertAlmostEqual(meter.measure(),350.123)
            meter.close()
            self.assertFalse(self.device.status()["available"])
            self.assertIsNone(meter._default)

    def test_sdk_unavailable_never_starts_child(self):
        with patch.object(meter,"_paths",side_effect=meter.MeterError("运行库缺失")), \
                patch.object(meter.subprocess,"Popen") as spawn:
            device=meter.Meter()
            self.assertFalse(device.status()["sdk"])
            with self.assertRaisesRegex(meter.MeterError,"运行库缺失"):
                device.measure()
            spawn.assert_not_called()
            device.close()

    def test_isolated_subprocess_errors_timeouts_and_token_filter(self):
        host=meter._Host()
        fake=MagicMock()
        fake.returncode=1
        fake.communicate.return_value=(b"",b"capture-0\r\n")
        with patch.dict(os.environ,{"SYSTEMROOT":"mock-system","PULSELAB_TOKEN":"SENSITIVE"}), \
                patch.object(meter.subprocess,"Popen",return_value=fake) as spawn:
            with self.assertRaisesRegex(meter.MeterError,"曝光"):
                host._run(["never-launched"],Path("fixture"),1)
            self.assertNotIn("PULSELAB_TOKEN",spawn.call_args.kwargs["env"])
            self.assertFalse(spawn.call_args.kwargs["shell"])
            fake.communicate.side_effect=[subprocess.TimeoutExpired("child",1),(b"",b"")]
            with self.assertRaisesRegex(meter.MeterError,"超时"):
                host._run(["never-launched"],Path("fixture"),1)
            fake.kill.assert_called_once()
        self.assertIsNone(host.process)

    @unittest.skipUnless(os.name=="nt","The native helper only supports Windows")
    def test_compile_x86_and_refuse_missing_library_without_falling_back_to_path(self):
        # Never point the helper at an installed SDK during an automated test.
        compiler=Path(os.environ["SYSTEMROOT"])/"Microsoft.NET"/"Framework"/"v4.0.30319"/"csc.exe"
        if not compiler.is_file():
            self.skipTest("No 32-bit .NET Framework compiler")
        source=Path(__file__).resolve().parents[1]/"tools"/"mk550_host.cs"
        self.assertTrue(source.is_file(), "Missing tools/mk550_host.cs")
        host=meter._Host()
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            exe=folder/"meter.exe"
            host._run([compiler,"/nologo","/noconfig","/r:System.dll","/platform:x86","/target:exe",
                       "/optimize+","/out:"+str(exe),source],folder,10,building=True)
            self.assertTrue(exe.is_file())
            with self.assertRaisesRegex(meter.MeterError,"无法加载"):
                host._run([exe,folder/"absent-SDK","list"],folder,7)
            self.assertIsNone(host.process)
