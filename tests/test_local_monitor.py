"""Offline checks for desktop monitor activation and handover.

All device, transport, clock and filesystem inputs are fixtures. Do not create
Lab or Adb instances here. Neither a server nor a discovery thread is needed.
"""
import hashlib
import shlex
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from pulselab import local_monitor
from pulselab.bridge import Bridge
from pulselab.insights import profile
from pulselab.lab import Lab, Session


SERIAL = "OFFLINE"
PACKAGE = "io.pulselab.agent"
APK_PATH = "/data/app/~~abcd-ef_==/io.pulselab.agent-F_42-AA==/base.apk"
APK_BYTES = b"local monitor fixture"
DIGEST = hashlib.sha256(APK_BYTES).hexdigest()
TOKEN = "a"*64
GRANT = dict(port=41523,token=TOKEN)
READY = dict(local_enabled=True, local_capable=True, local_connected=False,
             wants_preview=True, preview_ms=1000)
RESTART = "PULSESTATS fps=NA wants_preview=1 wire=0 online=0 overlay=1"


def fake_apk():
    apk = Mock(spec=["is_file","read_bytes","exists"])
    apk.is_file.return_value = apk.exists.return_value = True
    apk.read_bytes.return_value = APK_BYTES
    return apk


class ActivationTests(unittest.TestCase):
    def test_activation_uses_exact_installed_path_and_ticket_over_stdin(self):
        for path,port in ((APK_PATH,1024), ("/data/app/io.pulselab.agent-a41/base.apk",65535)):
            with self.subTest(path=path):
                adb = Mock()
                adb.shell.side_effect = ["package:"+path, DIGEST+"  "+path]
                ticket = Mock(return_value=dict(GRANT,port=port))
                local_monitor.start_collector(adb,SERIAL,fake_apk(),ticket)
                calls = adb.shell.call_args_list
                self.assertEqual(len(calls),2)
                self.assertTrue(all(call.args[0]==SERIAL for call in calls))
                self.assertEqual(calls[0].args[1],"pm path "+PACKAGE)
                self.assertEqual(shlex.split(calls[1].args[1]),["sha256sum",path])
                ticket.assert_called_once_with()
                adb.shell_input.assert_called_once()
                serial,command,stdin = adb.shell_input.call_args.args
                self.assertEqual(serial,SERIAL)
                self.assertEqual(stdin,TOKEN+"\n")
                self.assertEqual(adb.shell_input.call_args.kwargs,dict(timeout=5))
                self.assertNotIn(TOKEN,command)
                self.assertIn("CLASSPATH="+path,shlex.split(command))
                self.assertIn("app_process /system/bin io.pulselab.agent.LocalCollector "+str(port)+" ",command)
                self.assertIn(">/dev/null",command)
                adb.run.assert_not_called()

    def test_partial_or_untrusted_identity_does_not_start(self):
        valid_path = "package:"+APK_PATH
        for outputs in [
            [], [""], ["package:/data/app/other.app-ab/base.apk"],
            [valid_path+" extra"], [valid_path,"unavailable"],
            [valid_path,"0"*64+"  "+APK_PATH],
        ]:
            with self.subTest(outputs=outputs):
                adb,apk,ticket = Mock(),fake_apk(),Mock()
                apk.is_file.return_value = bool(outputs)
                adb.shell.side_effect = outputs
                with self.assertRaises(ValueError):
                    local_monitor.start_collector(adb,SERIAL,apk,ticket)
                self.assertEqual(len(adb.shell.call_args_list),len(outputs))
                adb.shell_input.assert_not_called()
                ticket.assert_not_called()

    def test_invalid_ticket_cannot_spawn_collector(self):
        grants = [{}]
        grants.extend(dict(GRANT,port=p) for p in (0,1023,65536,31000.0,"31000",None,False))
        grants.extend(dict(GRANT,token=t) for t in ("",None,True,TOKEN[:63],TOKEN+"a",
                                                   TOKEN.upper(),"g"*64,TOKEN+"\n"))
        for grant in grants:
            with self.subTest(grant=grant):
                adb = Mock()
                adb.shell.side_effect = ["package:"+APK_PATH, DIGEST+"  "+APK_PATH]
                with self.assertRaises(ValueError):
                    local_monitor.start_collector(adb,SERIAL,fake_apk(),lambda:grant)
                adb.shell_input.assert_not_called()

    def test_activation_requires_visible_enabled_service_and_supported_protocol(self):
        with patch.object(local_monitor,"start_collector") as spawn:
            for changes in (dict(local_enabled=False),dict(wants_preview=False),
                            dict(local_capable=False),dict(wants_preview="true")):
                state = local_monitor.Activation()
                self.assertFalse(state.observe(dict(READY,**changes),Mock(),SERIAL,fake_apk(),Mock()))
            self.assertFalse(state.observe({"wants_preview":True},Mock(),SERIAL,fake_apk(),Mock()))
            self.assertTrue(state.observe(dict(READY,local_connected=True),Mock(),SERIAL,fake_apk(),Mock()))
            self.assertTrue(state.observe(dict(READY,local_connected=True,wants_preview=False),
                                          Mock(),SERIAL,fake_apk(),Mock()))
            spawn.assert_not_called()

    def test_backoff_and_success_reset(self):
        state,adb,apk,ticket = local_monitor.Activation(),Mock(),fake_apk(),Mock()
        with patch.object(local_monitor,"start_collector") as spawn, patch.object(local_monitor,"time") as clock:
            spawn.side_effect = [ValueError("请更新手机端"),RuntimeError("transient"),None,None]
            for second,want in [(1,1),(9,1),(11,2),(70,2),(71,3)]:
                clock.monotonic.return_value = second
                self.assertFalse(state.observe(READY,adb,SERIAL,apk,ticket))
                self.assertEqual(spawn.call_count,want)
                self.assertNotIn("transient",state.message)
            self.assertTrue(state.observe(dict(READY,local_connected=True),adb,SERIAL,apk,ticket))
            self.assertEqual(state.attempts,0)
            self.assertFalse(state.observe(READY,adb,SERIAL,apk,ticket))
            self.assertEqual(spawn.call_count,4)

    def test_recovery_requires_running_visible_and_unpaired_service(self):
        for line,ok in [(RESTART,True),("",False),("PULSESTATS",False),
                        ("\n    "+RESTART+"\r\n",True),("other "+RESTART,False),
                        (RESTART+"\n"+RESTART,False),
                        ("PULSESTATS wants_preview=1 wire=1 online=1\n"
                         "PULSESTATS wants_preview=0 wire=0 online=0",False),
                        (RESTART.replace("wire=0","wire=1"),False),
                        (RESTART.replace("online=0","online=1"),False),
                        (RESTART.replace("wants_preview=1","wants_preview=0"),False)]:
            with self.subTest(line=line):
                adb = Mock()
                adb.shell.return_value = line
                self.assertIs(local_monitor.user_restarted(adb,SERIAL),ok)
                self.assertEqual(adb.shell.call_count,1)
                self.assertIn("dumpsys activity service",adb.shell.call_args.args[1])


class PreviewClock:
    """One loop per supplied instant, with no waits or background threads."""
    def __init__(self, instants):
        self.instants = list(instants)

    def is_set(self):
        return not self.instants

    def wait(self, delay):
        self.instants.pop(0)
        return self.is_set()

    def monotonic(self):
        return self.instants[0]


def fake_lab(wire):
    return SimpleNamespace(adb=wire.adb,apk=fake_apk(),lock=threading.RLock(),
        sessions={},bridges={SERIAL:wire},screen=SimpleNamespace(serial=None,state=lambda:{}),
        camera=None,recording="",playing="",devices=[dict(serial=SERIAL,state="device")],
        adb_error="",notice="",playback_status="idle",store=Mock(),ios=Mock())


def preview(lab,wire,instants=(10,),sampler=None):
    lab.exit = PreviewClock(instants)
    if sampler is None:
        sampler = Mock()
        sampler.sample.return_value = dict(fps=60,cpu_pct=33)
    with patch("pulselab.lab.time",lab.exit), patch("pulselab.lab.metrics.Sampler",return_value=sampler):
        Lab.preview(lab,wire)
    return sampler


class TransportTests(unittest.TestCase):
    def test_local_ticket_uses_only_paired_adb_monitor(self):
        wire = Bridge(Mock(),SERIAL)
        wire.ip = "192.0.2.111"
        wire._get = Mock(return_value=GRANT)
        for case in ((False,23456,"monitor"),(True,None,"monitor"),(True,23456,"camera")):
            wire.verified,wire.usb,wire.role = case
            with self.assertRaises(RuntimeError):
                wire.local_ticket()
        wire._get.assert_not_called()
        wire.verified,wire.usb,wire.role = True,23456,"monitor"
        self.assertEqual(wire.local_ticket(),GRANT)
        wire._get.assert_called_once_with("127.0.0.1",23456,"/local/activate",2)
        self.assertNotIn(TOKEN,repr(Lab.state(fake_lab(wire))))

    def test_only_verified_transport_counts_as_paired(self):
        wire = Bridge(Mock(),SERIAL)
        lab = fake_lab(wire)
        wire.adb.shell.side_effect = ["package:"+APK_PATH,"ok"]
        wire.adb.run.return_value = "23456"
        wire._get = Mock(return_value=dict(ok=True,elapsed_ms=100))
        wire.connect()
        self.assertTrue(Lab.state(lab)["devices"][0]["paired"])
        wire._get.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            wire.request("/sample")
        self.assertTrue(wire.usb)
        self.assertFalse(Lab.state(lab)["devices"][0]["paired"])
        wire._get.side_effect = None
        wire.request("/sample")
        self.assertTrue(Lab.state(lab)["devices"][0]["paired"])
        wire.close()
        self.assertFalse(Lab.state(lab)["devices"][0]["paired"])

    def test_failed_pair_cleans_forward_and_redacts_diagnostic(self):
        wire = Bridge(Mock(),SERIAL)
        wire.adb.shell.side_effect = ["package:"+APK_PATH,"ok"]
        wire.adb.run.return_value = "23456"
        wire._get = Mock(side_effect=RuntimeError("unavailable "+TOKEN))
        with patch("pulselab.bridge.time.sleep"),patch("pulselab.bridge.secrets.token_hex",return_value=TOKEN):
            wire.connect()
        self.assertFalse(wire.verified)
        self.assertFalse(wire.usb)
        self.assertNotIn(TOKEN,wire.error)
        self.assertNotIn(TOKEN,repr(Lab.state(fake_lab(wire))))
        wire.adb.run.assert_called_with(SERIAL,"forward","--remove","tcp:23456",timeout=2)
        with self.assertRaises(RuntimeError):
            wire.local_ticket()

    def test_phone_preview_metrics_do_not_change_desktop_records(self):
        wire = Bridge(Mock(),SERIAL)
        wire.usb,wire.verified = 23456,True
        wire._get = Mock(return_value=dict(elapsed_ms=1000,local_connected=True,
                                          fps=120,ft=8.33,low=80,cpu=50,appcpu=10,pss=1300))
        sample = dict(foreground="com.example.player",fps=60,frame_ms=16.67,low_1_fps=None,
                      cpu_pct=40,app_cpu_pct=5,app_mem_mb=800)
        initial = sample.copy()
        wire.enrich(sample)
        self.assertEqual(initial,{key:sample[key] for key in initial})
        self.assertEqual(sample["sensor_elapsed_ms"],1000)

    def test_only_recording_claims_a_bounded_window_for_desktop_metrics(self):
        wire = Bridge(Mock(),SERIAL)
        wire.usb,wire.verified = 23456,True
        wire.request = Mock(return_value=dict(elapsed_ms=1000))
        for interval,hold in ((None,None),(.1,1800),(1,2500),(5,6500),(30,6500)):
            with self.subTest(interval=interval):
                wire.enrich(dict(foreground="com.example.player",fps=60),interval)
                path = wire.request.call_args.args[0]
                fields = parse_qs(urlsplit(path).query)
                self.assertLessEqual(len(path),180)
                self.assertEqual(fields.get("hold"),[str(hold)] if hold else None)
                self.assertEqual(fields["pkg"],["com.example.player"])

    def test_lan_failure_uses_verified_adb_transport(self):
        wire = Bridge(Mock(),SERIAL)
        wire.usb,wire.ip = 23456,"192.0.2.111"
        wire._get = Mock(side_effect=[TimeoutError(),dict(ok=True,ip=wire.ip)])
        self.assertTrue(wire.request("/sample")["ok"])
        self.assertTrue(wire.verified)
        self.assertEqual(wire._get.call_count,2)
        self.assertEqual(wire._get.call_args.args[0],"127.0.0.1")
        self.assertTrue(wire.retry>0)

    def test_package_hint_never_replaces_missing_values(self):
        wire = Bridge(Mock(),SERIAL)
        wire.request = Mock()
        for name in ["com.example.player","com.app&fps=999","org."+"a"*180,None]:
            wire.send_metrics(dict(foreground=name,fps=None,cpu_pct=0))
            url = wire.request.call_args.args[0]
            fields = parse_qs(urlsplit(url).query)
            self.assertLessEqual(len(url),180)
            self.assertNotIn("fps",fields)
            self.assertEqual(float(fields["cpu"][0]),0)
            if name=="com.example.player":
                self.assertEqual(fields["pkg"],[name])
            else:
                self.assertNotIn("pkg",fields)


class SessionHandoverTests(unittest.TestCase):
    def test_session_releases_capture_ownership_on_exit_even_if_reply_is_lost(self):
        for reply in (dict(elapsed_ms=2000),TimeoutError()):
            with self.subTest(reply=reply):
                wire = Bridge(Mock(),SERIAL)
                wire.usb,wire.verified = 23456,True
                wire.request = Mock(side_effect=[dict(elapsed_ms=1000),reply])
                lab = fake_lab(wire)
                session = Session(lab,wire,42,"com.example.player",1,profile({}))
                lab.sessions[SERIAL] = session
                with patch("pulselab.lab.hardware.describe",return_value={}), \
                        patch("pulselab.lab.initialize",return_value=([],[])), \
                        patch("pulselab.lab.metrics.Sampler") as factory, \
                        patch.object(session.signal,"wait",side_effect=lambda _:session.signal.set()):
                    factory.return_value.sample.return_value = dict(
                        fps=60,foreground="com.example.player",is_foreground=True)
                    session.loop()
                self.assertEqual(session.error,"")
                self.assertEqual(wire.request.call_count,2)
                self.assertIn("&hold=2500",wire.request.call_args_list[0].args[0])
                wire.request.assert_called_with("/sample?hold=0")
                self.assertNotIn(SERIAL,lab.sessions)
                lab.store.finish.assert_called_once_with(42)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.wire = Bridge(Mock(),SERIAL)
        self.wire.usb = 23456
        self.wire.verified = True
        self.wire.request = Mock(return_value=dict(READY))
        self.wire.send_metrics = Mock()
        self.wire.connect = Mock()
        self.lab = fake_lab(self.wire)
        activation = patch.object(local_monitor,"start_collector")
        self.spawn = activation.start()
        self.addCleanup(activation.stop)

    def test_attach_serializes_initial_pair_and_preview(self):
        called = []
        self.wire.connect.side_effect = lambda:called.append("paired")
        self.lab.preview = lambda wire:called.append("preview")
        Lab.attach(self.lab,self.wire)
        self.assertEqual(called,["paired","preview"])

    def test_detached_during_initial_pair_does_not_start_preview(self):
        self.wire.connect.side_effect = lambda:self.lab.bridges.pop(SERIAL)
        self.wire.close = Mock()
        self.lab.preview = Mock()
        Lab.attach(self.lab,self.wire)
        self.wire.close.assert_called_once_with()
        self.lab.preview.assert_not_called()

    def test_pc_fallback_stops_after_local_connection(self):
        self.wire.request.side_effect = [dict(READY),dict(READY,local_connected=True),
                                         dict(READY,local_connected=True)]
        sampler = preview(self.lab,self.wire,(10,12,14))
        self.spawn.assert_called_once_with(self.lab.adb,SERIAL,self.lab.apk,self.wire.local_ticket)
        sampler.sample.assert_called_once_with(preview=True)
        self.wire.send_metrics.assert_called_once_with(dict(fps=60,cpu_pct=33))
        self.assertEqual(self.lab.store.mock_calls,[])

    def test_local_disconnect_resumes_preview_and_reactivation(self):
        self.wire.request.side_effect = [dict(READY,local_connected=True),dict(READY),
                                         dict(READY,local_connected=True)]
        sampler = preview(self.lab,self.wire,(10,12,14))
        self.spawn.assert_called_once()
        sampler.sample.assert_called_once_with(preview=True)
        self.wire.send_metrics.assert_called_once()
        self.assertEqual(self.wire.activation.attempts,0)

    def test_empty_heartbeat_uses_pc_until_local_metrics_resume(self):
        self.wire.request.side_effect = [dict(READY,local_connected=True,local_empty=True),
                                         dict(READY,local_connected=True,local_empty=False)]
        sampler = preview(self.lab,self.wire,(10,11))
        self.spawn.assert_not_called()
        sampler.sample.assert_called_once_with(preview=True)
        self.wire.send_metrics.assert_called_once()

    def test_previous_apk_or_disabled_local_mode_still_supports_pc_preview(self):
        self.wire.request.side_effect = [dict(wants_preview=True),
                                         dict(READY,local_enabled=False),
                                         dict(READY,local_capable=False)]
        sampler = preview(self.lab,self.wire,(10,11,12))
        self.spawn.assert_not_called()
        self.assertEqual(sampler.sample.call_count,3)
        self.assertEqual(self.wire.send_metrics.call_count,3)

    def test_activation_failure_keeps_current_preview_available(self):
        self.spawn.side_effect = ValueError("请更新手机端")
        sampler = preview(self.lab,self.wire)
        sampler.sample.assert_called_once_with(preview=True)
        self.wire.send_metrics.assert_called_once()
        self.assertTrue(self.wire.verified)
        self.assertIn("请更新手机端",self.wire.activation.message)

    def test_hidden_service_does_not_activate(self):
        self.wire.request.return_value = dict(READY,wants_preview=False)
        sampler = preview(self.lab,self.wire)
        self.spawn.assert_not_called()
        sampler.sample.assert_not_called()
        self.wire.send_metrics.assert_not_called()

    def test_conflicting_owner_prevents_activation_and_preview(self):
        for owner in ("session","camera","display","recording","playback","camera-role"):
            with self.subTest(owner=owner):
                lab = fake_lab(self.wire)
                self.wire.role = "monitor"
                if owner=="session":
                    lab.sessions[SERIAL] = object()
                elif owner=="camera":
                    lab.camera = object()
                elif owner=="display":
                    lab.screen.serial = SERIAL
                elif owner=="recording":
                    lab.recording = SERIAL
                elif owner=="playback":
                    lab.playing = SERIAL
                else:
                    self.wire.role = "camera"
                sampler = preview(lab,self.wire)
                sampler.sample.assert_not_called()
                self.spawn.assert_not_called()
                self.wire.send_metrics.assert_not_called()

    def test_session_started_while_polling_prevents_local_process_spawn(self):
        def on_request(path):
            self.lab.sessions[SERIAL] = object()
            return dict(READY)
        self.wire.request.side_effect = on_request
        sampler = preview(self.lab,self.wire)
        self.spawn.assert_not_called()
        sampler.sample.assert_not_called()
        self.wire.send_metrics.assert_not_called()

    def test_inflight_sample_does_not_overwrite_a_new_session(self):
        def takeover(preview):
            self.lab.sessions[SERIAL] = object()
            return dict(fps=123)
        sampler = Mock()
        sampler.sample.side_effect = takeover
        self.wire.request.return_value = dict(wants_preview=True)
        preview(self.lab,self.wire,sampler=sampler)
        sampler.sample.assert_called_once_with(preview=True)
        self.wire.send_metrics.assert_not_called()

    def test_restart_is_rate_limited_and_requires_visible_running_service(self):
        self.wire.verified = False
        self.wire.request.side_effect = TimeoutError()
        self.lab.adb.shell.side_effect = ["",RESTART]
        sampler = preview(self.lab,self.wire,(10,13,16))
        self.assertEqual(self.lab.adb.shell.call_count,2)
        self.wire.connect.assert_called_once()
        self.spawn.assert_not_called()
        sampler.sample.assert_not_called()

    def test_missing_forward_can_recover_only_after_phone_service_restarts(self):
        self.wire.verified = False
        self.wire.usb = None
        self.lab.adb.shell.side_effect = ["",RESTART]
        sampler = preview(self.lab,self.wire,(10,13,16))
        self.assertEqual(self.lab.adb.shell.call_count,2)
        self.wire.connect.assert_called_once_with()
        self.wire.request.assert_not_called()
        self.spawn.assert_not_called()
        sampler.sample.assert_not_called()

    def test_stopped_service_and_a_different_pairing_are_left_alone(self):
        self.wire.verified = False
        self.wire.request.side_effect = TimeoutError()
        self.lab.adb.shell.side_effect = ["",RESTART.replace("wire=0","wire=1"),
                                         RESTART.replace("online=0","online=1")]
        preview(self.lab,self.wire,(10,20,30))
        self.wire.connect.assert_not_called()
        self.spawn.assert_not_called()

    def test_bridge_replaced_during_restart_is_not_reactivated(self):
        def swapped(*args,**kwargs):
            self.lab.bridges[SERIAL] = object()
            return RESTART
        self.wire.verified = False
        self.wire.request.side_effect = TimeoutError()
        self.lab.adb.shell.side_effect = swapped
        preview(self.lab,self.wire)
        self.lab.adb.shell.assert_called_once()
        self.wire.connect.assert_not_called()
        self.spawn.assert_not_called()

    def test_inflight_restart_abandoned_on_camera_takeover(self):
        def camera_started(*args,**kwargs):
            self.wire.role = "camera"
            return RESTART
        self.wire.verified = False
        self.wire.usb = None
        self.lab.adb.shell.side_effect = camera_started
        sampler = preview(self.lab,self.wire)
        self.lab.adb.shell.assert_called_once()
        self.wire.connect.assert_not_called()
        self.spawn.assert_not_called()
        sampler.sample.assert_not_called()


if __name__=="__main__":
    unittest.main()
