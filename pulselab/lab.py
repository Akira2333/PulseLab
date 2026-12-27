"""Orchestration shared by desktop and local automation API."""
import hashlib
import threading
import time

from .adb import Adb, check_package, check_serial
from .analysis import Optical, CrossCheck, battery_power, bounded, forecast
from .bridge import Bridge, adb_path, wireless, peer_package
from .local_monitor import user_restarted
from .extensions import definitions, initialize, extend
from .insights import RULES, RollingFrames, interval_report, profile, violations
from .ios import IOSMonitor
from . import hardware
from tools import session_report
from .store import Store
from . import gestures, metrics, projects


def worker(fn, *args):
    t = threading.Thread(target=fn, args=args, daemon=True)
    t.start()
    return t


def title(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise ValueError("名称长度应为 1 至 80 个字符")
    return value.strip()


class Camera:
    def __init__(self, bridge, target, threshold):
        self.bridge, self.target, self.threshold = bridge, target, threshold
        self.signal = threading.Event()
        self.optical = Optical()
        self.error, self.reading = "", {}
        self.thread = worker(self.loop)

    def loop(self):
        try:
            self.bridge.connect("camera")
            if not self.bridge.usb:
                raise RuntimeError(self.bridge.error)
            started = False
            while not self.signal.is_set():
                try:
                    if not started:
                        self.bridge.request("/camera/start")
                        started = True
                    self.optical.feed(self.bridge.request("/frame"))
                    self.reading = self.optical.read(self.threshold)
                    self.error = "" if self.reading else "请在监视手机前台授权并开启相机，等待至少 1 秒"
                except Exception as e:
                    self.reading, self.error = {}, str(e)
                    started = False
                self.signal.wait(.4 if started else 1)
        except Exception as e:
            self.error = str(e)
        finally:
            if self.bridge.usb:
                try:
                    self.bridge.request("/camera/stop")
                except Exception:
                    self.error = "未确认相机停止，请在监视手机上关闭"
            self.reading = {}

    def state(self):
        return dict(camera=self.bridge.serial, target=self.target, error=self.error,
                    preview=self.optical.preview if self.reading else None, **self.reading)


class Session:
    def __init__(self, lab, bridge, rid, package, interval, settings):
        self.lab, self.bridge, self.rid = lab, bridge, rid
        self.package, self.interval = package, interval
        self.settings = settings
        self.sample_start = None
        self.probe = None
        self.signal, self.error = threading.Event(), ""
        self.thread = threading.Thread(target=self.loop, daemon=True)

    def loop(self):
        seq, failures = 0, 0
        try:
            sampler = metrics.Sampler(self.lab.adb, self.bridge.serial, self.package)
            sampler.pss_interval = self.settings["pss_interval"]
            check = CrossCheck(self.settings["consecutive"])
            rolling = RollingFrames()
            processors, errors = initialize()
            try:
                info = hardware.describe(self.lab.adb,self.bridge.serial,self.package)
                self.lab.store.hardware(self.rid,info)
            except Exception:
                pass  # Some transports expose samples without a full device profile.
            start = self.sample_start = time.monotonic()
            limit = self.settings["duration"]
            while not self.signal.is_set():
                tick = time.monotonic()
                if limit and tick-start >= limit:
                    break
                try:
                    p = sampler.sample()
                    rolling.update(p)
                    self.bridge.enrich(p, self.interval)
                    failures, self.error = 0, ""
                except Exception as e:
                    failures += 1
                    self.error = str(e)[:300]
                    p = dict(error=self.error,is_foreground=False)
                p.update(seq=seq,t=round(time.monotonic()-start,3))
                if self.package and p.get("foreground") != self.package:
                    p["is_foreground"] = False
                p["power_w"] = battery_power(p)
                cam = self.lab.camera
                if cam and cam.target == self.bridge.serial:
                    p.update(cam.reading)
                    p["optical_threshold"] = cam.threshold
                p.update(check.calculate(p))
                p["warnings"] = violations(p,self.settings)
                if errors:
                    p["processor_errors"] = errors.copy()
                extend(processors, p)
                if self.probe and not self.signal.is_set():
                    self.probe.tick(self, p)
                self.lab.store.append(self.rid, seq, p)
                seq += 1
                if failures >= 5:
                    break
                delay = max(.05, self.interval-(time.monotonic()-tick))
                self.signal.wait(min(delay,max(0,limit+start-time.monotonic())) if limit else delay)
        except Exception as e:
            self.error = str(e)[:300]
        finally:
            if self.bridge.usb and self.bridge.verified and self.bridge.role=="monitor":
                try:
                    self.bridge.request("/sample?hold=0")
                except Exception:
                    pass  # The phone also releases the desktop lease on a short timeout.
            try:
                self.lab.store.finish(self.rid)
            finally:
                with self.lab.lock:
                    self.lab.sessions.pop(self.bridge.serial, None)
                    if self.error:
                        self.lab.notice = self.error
                    if self.lab.playing == self.bridge.serial:
                        self.lab.halt.set()


class Lab:
    def __init__(self, base, home, discover=True, android_serial=None, android_agent=None):
        self.android_agent = peer_package(android_agent) if android_agent is not None else None
        self.android_serial = check_serial(android_serial) if android_serial else None
        self.adb = Adb(adb_path(base))
        self.apk = base/"PulseLab.apk"
        if not self.apk.exists():
            self.apk = base/"dist/PulseLab.apk"
        self.store = Store(home/"pulse.db")
        self.ios = IOSMonitor(base, self.store, enabled=discover)
        from .panel import PanelSweep as Sweep
        self.screen = Sweep(self.adb,home,self.android_agent)
        self.sessions, self.devices, self.bridges = {}, [], {}
        self.units = {}
        self.preferred = {}
        self.lock = threading.RLock()
        self.exit = threading.Event()
        self.camera = self.recorder = None
        self.playing, self.recording, self.notice, self.adb_error = "", "", "", ""
        self.playback_status = "idle"
        self.halt = threading.Event()
        self.discovery = worker(self.scan) if discover else None

    def unique_devices(self, devices):
        # USB and wireless debugging can expose two transports for one phone.
        result, chosen, units = [], {}, {}
        for d in devices:
            serial = d["serial"]
            if d["state"] != "device":
                result.append(d)
                continue
            unit = self.units.get(serial)
            if not unit:
                try:
                    physical = self.adb.shell(serial,"getprop ro.serialno", timeout=2).strip()
                except Exception:
                    physical = ""
                identity = physical if physical.lower() not in ("", "unknown","null","0123456789abcdef") else serial
                unit = hashlib.sha256((d["model"]+"|"+identity).encode()).hexdigest()[:16]
            units[serial] = unit
            if (unit not in chosen or serial==self.preferred.get(unit) or
                    (serial in self.bridges and chosen[unit]["serial"]!=self.preferred.get(unit))):
                chosen[unit] = d
        with self.lock:
            self.units = units
            for device in devices:
                s = device["serial"]
                if s in units and (s in self.sessions or s in (self.playing,self.recording,self.screen.serial)
                        or (self.camera and s in (self.camera.target,self.camera.bridge.serial))):
                    chosen[units[s]]=device
            for unit,device in chosen.items():
                device["endpoints"] = [s for s,u in units.items() if u==unit]
                if self.preferred.get(unit) not in device["endpoints"]:
                    self.preferred.pop(unit,None)
        return result+list(chosen.values())

    def scan(self):
        while not self.exit.is_set():
            try:
                listed = self.adb.devices()
                if self.android_serial:
                    listed = [d for d in listed if d["serial"]==self.android_serial]
                devices = self.unique_devices(listed)
                self.adb_error = ""
                online = {d["serial"] for d in devices if d["state"]=="device"}
                with self.lock:
                    if self.exit.is_set():
                        return
                    self.devices = devices
                    for serial in list(self.bridges):
                        if serial not in online:
                            if serial in self.sessions:
                                self.sessions[serial].signal.set()
                            if serial == self.screen.serial:
                                self.screen.cancel.set()
                            if serial == self.playing:
                                self.halt.set()
                            if self.camera and serial in (self.camera.target,self.camera.bridge.serial):
                                self.camera.signal.set()
                                self.camera.error = "设备已断开，请停止后重连"
                            worker(self.bridges.pop(serial).close)
                    for serial in online - self.bridges.keys():
                        bridge = self.bridges[serial] = Bridge(self.adb, serial, self.android_agent)
                        worker(self.attach, bridge)
            except Exception as e:
                self.adb_error = str(e)[:300]
            self.exit.wait(3)

    def attach(self, bridge):
        bridge.connect()
        if self.bridges.get(bridge.serial) is not bridge:
            bridge.close()
            return
        self.preview(bridge)

    def preview(self, bridge):
        """Drive the Android readout when it is visible. Never create or store a session."""
        serial=bridge.serial
        def idle():
            return (serial not in self.sessions and self.screen.serial!=serial
                    and not self.camera and serial not in (self.recording,self.playing)
                    and bridge.role=="monitor")
        def free():
            return idle() and bridge.usb
        sampler=None
        retry_at=0
        while not self.exit.is_set() and self.bridges.get(serial) is bridge:
            tick=time.monotonic()
            seconds=1.5
            try:
                if free():
                    remote=bridge.request("/sample")
                    local = (remote.get("local_connected") is True or "local_capable" in remote)
                    if getattr(bridge,"external",False) is True:
                        # A custom APK may show the PC stream, but never receives a
                        # bundled collector or a command to run its own code as shell.
                        local = False
                        bridge.activation.message = "自研 APP · "+bridge.package
                    elif local and free():
                        local = bridge.activation.observe(remote,self.adb,serial,self.apk,bridge.local_ticket)
                    if not local and remote.get("wants_preview") is True and free():
                        delay=remote.get("preview_ms")
                        seconds=delay/1000 if delay in (500,1000,2000,5000) else 1
                        if sampler is None:
                            sampler=metrics.Sampler(self.adb,serial,"")
                        p=sampler.sample(preview=True)
                        if free() and self.bridges.get(serial) is bridge:
                            bridge.send_metrics(p)
                    else:
                        sampler=None
                else:
                    sampler=None
                    if idle() and bridge.verified is False and not bridge.usb:
                        raise RuntimeError("等待手机启动监测")
            except Exception:
                sampler=None
                seconds=3
                if idle() and bridge.verified is False and tick>=retry_at:
                    retry_at=tick+6
                    try:
                        if user_restarted(self.adb, serial, bridge.package):
                            with bridge.mutex:
                                if (idle() and not self.exit.is_set()
                                        and self.bridges.get(serial) is bridge and not bridge.verified):
                                    bridge.connect()
                    except Exception:
                        pass
            self.exit.wait(max(.1,seconds-(time.monotonic()-tick)))

    def state(self):
        with self.lock:
            agent = getattr(self, "android_agent", None)
            devices = []
            for d in self.devices:
                b = self.bridges.get(d["serial"])
                devices.append(dict(d,link=b.link if b else "", error=b.error if b else "",
                                    paired=bool(b and b.usb and b.verified), role=b.role if b else "",
                                    monitor=b.activation.message if b and b.verified else ""))
            return dict(devices=devices,adb=self.adb.path,adb_error=self.adb_error,
                        apk=not agent and self.apk.exists(), android_agent=agent,
                        sessions={s:dict(id=r.rid,error=r.error,stopping=r.signal.is_set())
                                  for s,r in self.sessions.items()},
                        camera=self.camera.state() if self.camera else None,
                        recording=self.recording, playing=self.playing, notice=self.notice,
                        playback_status=self.playback_status,
                        ios=self.ios.state(),screen=self.screen.state(),runs=self.store.runs())

    def close(self):
        with self.lock:
            self.exit.set()
            self.halt.set()
            sessions = list(self.sessions.values())
        self.ios.close()
        self.screen.close()
        if self.discovery:
            self.discovery.join(3)
        if self.recorder:
            try:
                self.recorder.stop()
            except Exception:
                pass
        for run in sessions:
            run.signal.set()
        if self.camera:
            self.camera.signal.set()
            self.camera.thread.join(6)
        for run in sessions:
            run.thread.join(12)
        for bridge in list(self.bridges.values()):
            bridge.close()

    def playback(self, serial, actions, count, package):
        try:
            for i in range(count):
                if self.halt.is_set():
                    break
                gestures.play(self.adb,serial,actions,self.halt,package)
            self.notice = "回放已停止" if self.halt.is_set() else "回放完成"
            self.playback_status = "stopped" if self.halt.is_set() else "completed"
        except Exception as exc:
            self.notice = "回放中断 · "+str(exc)
            self.playback_status = "failed"
        finally:
            self.playing = ""

    def handle(self, op, d):
        if op=="display-meter":
            if self.screen.serial: raise ValueError("采集中请勿切换仪器")
            from .meter import status
            return status()
        if op=="display-nit":
            return self.screen.submit(d)
        if op=="display-export":
            from .panel_export import export
            return export(d)
        if op=="display-match":
            from .panel import comparison
            return comparison(d)
        if op=="display-review":
            from . import panel
            if d.get("schema")==panel.SCHEMA:
                return panel.review(d)
            from .display import review
            return review(d)
        if op=="display-data":
            return self.screen.state(True)
        if op=="display-stop":
            self.screen.cancel.set()
            return True
        if op in ("ios-scan", "ios-start", "ios-stop"):
            return self.ios.handle(op, d)
        if op.startswith("quality-"):
            from . import quality
            return quality.handle(self.store, op, d)
        if op=="project-import":
            return projects.import_project(self.store,d)
        if op=="project-export":
            return projects.export_project(self.store,int(d["id"]))
        if op=="project":
            return projects.project(self.store,int(d["id"]))
        if op=="edit":
            return projects.edit(self.store,int(d["id"]),d)
        if op=="schema":
            return dict(metrics=definitions(),rules=RULES,previous=self.store.last_profile())
        if op=="html":
            return session_report.render(session_report.read_session(
                self.store.db,int(d["id"]),d.get("start",0),d.get("end")))
        if op in ("context","report"):
            rid = int(d["id"])
            r,ctx,points = self.store.report_inputs(rid,with_points=op=="report")
            ctx["profile"] = profile(ctx["profile"])
            if op=="context":
                return ctx
            out = interval_report(points,ctx["profile"],r["interval"],
                                  d.get("start",0),d.get("end"))
            out.update(revision=r["revision"], hardware=ctx["hardware"], exclusions=ctx.get("exclusions", []), marks=[m for m in ctx["marks"] if
                       d.get("start",0)<=m["t"] and (d.get("end") is None or d["end"]>=m["t"])],
                       run={k:r[k] for k in ("name","model","id","demo","package","interval","started")
                            +projects.VIEW_FIELDS})
            out.update({k:r[k] for k in projects.VIEW_FIELDS})
            return out
        if op=="mark":
            return self.store.annotate(int(d["id"]),d["t"],title(d["label"]),d.get("revision"))
        if op=="state":
            return self.state()
        if op=="points":
            return self.store.points(int(d["id"]), int(d.get("after",-1)))
        if op=="scripts":
            return self.store.scripts()
        if op=="save":
            self.store.save(title(d["name"]), gestures.validate(d["actions"]))
            return True
        if op=="delete":
            self.store.delete(int(d["id"]))
            return True
        if op=="forecast":
            scenes = self.store.forecast_scenes(d["scenes"])
            if any(r["has_simulated"] for r,_ in scenes):
                raise ValueError("含模拟样本的会话不能用于续航预测，请先撤销模拟补齐")
            return forecast(scenes,d.get("capacity"),d["voltage"],d["usable"])
        if op=="wireless":
            return wireless(self.adb,d["address"],str(d.get("code","")))
        if op=="halt":
            self.halt.set()
            return True
        if op=="stop":
            with self.lock:
                run = self.sessions.get(d["serial"])
                if run:
                    if "id" in d and (type(d["id"]) is not int or d["id"]!=run.rid):
                        raise ValueError("会话已变化，未停止新会话")
                    run.signal.set()
                    if self.playing==d["serial"]:
                        self.halt.set()
            return True
        if op=="record-stop":
            with self.lock:
                if not self.recorder:
                    raise ValueError("尚未录制")
                try:
                    return self.recorder.stop()
                finally:
                    self.recording, self.recorder = "", None
        if op=="camera-stop":
            with self.lock:
                c = self.camera
                if c:
                    c.signal.set()
            if c:
                c.thread.join(8)
                if c.thread.is_alive():
                    raise RuntimeError("监视端仍在停止，请稍后重试并检查手机")
                if c.bridge.usb:
                    c.bridge.connect()
                with self.lock:
                    self.camera = None
                if "未确认" in c.error:
                    raise RuntimeError(c.error)
            return True
        serial = check_serial(d["serial"])
        b = self.bridges.get(serial)
        if not b:
            raise ValueError("请先连接并授权 Android 设备")
        if op=="display-start":
            with self.lock:
                if self.exit.is_set() or self.camera or self.playing or self.recording or serial in self.sessions:
                    raise ValueError("请先结束该机监测、相机与回放")
                model = next((k["model"] for k in self.devices if k["serial"]==serial),None)
                if not model:
                    raise ValueError("设备已断开")
                return self.screen.start(serial,model,d)
        if self.screen.serial==serial and op not in ("packages","foreground","hardware"):
            raise ValueError("该设备正在进行全白功耗测试")
        if op=="packages":
            return self.adb.packages(serial)
        if op=="foreground":
            return metrics.read_foreground(self.adb, serial)
        if op=="hardware":
            return hardware.describe(self.adb,serial,check_package(d["package"]) if d.get("package") else "")
        if op=="transport":
            with self.lock:
                endpoint = check_serial(d["endpoint"])
                unit = self.units.get(serial)
                if not unit or self.units.get(endpoint)!=unit or self.bridges.get(serial) is not b:
                    raise ValueError("该设备没有此连接方式，请刷新")
                if serial in self.sessions or serial in (self.playing,self.recording) or self.camera:
                    raise ValueError("请先结束该机采集、回放及相机监视")
                self.preferred[unit] = endpoint
                return True
        if op=="capture":
            with self.lock:
                run = self.sessions.get(serial)
                if (not run or type(d.get("id")) is not int or run.rid!=d["id"]
                        or run.signal.is_set() or not run.package):
                    raise ValueError("截图需要先启动指定目标包的测试")
            begin = time.monotonic()
            png = hardware.capture(self.adb,serial,run.package)
            finish = time.monotonic()
            if d.get("library") is True:
                from . import quality
                with self.lock:
                    if self.sessions.get(serial) is not run or run.signal.is_set():
                        raise ValueError("会话已结束，已放弃本次留存")
                info=self.store.meta(run.rid)
                return quality.save(self.store,run.rid,info["model"][:80],run.package[:80],png,
                                    "android",round((begin+finish)/2-run.sample_start,3) if run.sample_start and begin>=run.sample_start else None)
            return png
        if self.camera and self.camera.bridge.serial == serial:
            raise ValueError("该手机正在用作监视端，请先结束相机")
        if op in ("install", "pair"):
            if op=="install":
                if getattr(self,"android_agent",None):
                    raise ValueError("自研模式不安装或覆盖手机端，请用自己的签名安装后点重新握手")
                if not self.apk.exists():
                    raise ValueError("请将 PulseLab.apk 放在程序目录")
                reply = self.adb.run(serial,"install","-r",str(self.apk),timeout=120)
                if "Success" not in reply:
                    raise RuntimeError(reply[-300:])
            b.connect(requested=True)
            if b.error:
                raise RuntimeError(b.error)
            return b.link
        with self.lock:
            if self.exit.is_set() or self.bridges.get(serial) is not b or serial==self.screen.serial:
                raise ValueError("设备连接已变化，请刷新后重试")
            if self.camera and self.camera.bridge.serial == serial:
                raise ValueError("该手机正在用作监视端，请先结束相机")
            if op=="camera":
                target = check_serial(d["target"])
                if (self.camera or serial==target or target==self.screen.serial or target not in self.bridges or
                        serial in self.sessions or serial in (self.playing,self.recording)):
                    raise ValueError("请选择空闲的第二台设备，并先停止已有相机任务")
                if not bounded(d.get("threshold"),.1,100):
                    raise ValueError("亮度阈值范围 0.1 至 100")
                self.camera = Camera(b,target,d["threshold"])
                return True
            package = check_package(d["package"]) if d.get("package") else ""
            if op=="start":
                if d.get("quality_auto") is True and not package:
                    raise ValueError("随机取样必须指定前台应用包名")
                if serial in self.sessions:
                    raise ValueError("该设备已在采集")
                interval = d.get("interval",1)
                if type(interval) is not int or interval not in (1,2,3,5):
                    raise ValueError("无效采样间隔")
                model = next(k["model"] for k in self.devices if k["serial"]==serial)
                unit = self.units[serial]
                settings = profile(d.get("profile"))
                rid = self.store.start(title(d["name"]),model,unit,package,interval,profile=settings)
                run = self.sessions[serial] = Session(self,b,rid,package,interval,settings)
                if d.get("quality_auto") is True:
                    from .quality import Probe
                    run.probe = Probe(model)
                run.thread.start()
                return rid
            if op in ("play","record"):
                if self.playing or self.recorder:
                    raise ValueError("请先结束已有录制或回放")
                self.notice = ""
                if op=="record":
                    rec = gestures.Recorder(self.adb,serial)
                    rec.start()
                    self.recorder, self.recording = rec, serial
                else:
                    count = d.get("count",1)
                    if type(count)!=int or not 1 <= count <= 1000:
                        raise ValueError("循环次数应为 1 至 1000")
                    actions = gestures.validate(d["actions"])
                    if not package:
                        raise ValueError("回放前请指定目标应用包名")
                    self.halt = threading.Event()
                    self.playback_status = "playing"
                    self.playing = serial
                    worker(self.playback,serial,actions,count,package)
                return True
        raise ValueError("未知操作")
