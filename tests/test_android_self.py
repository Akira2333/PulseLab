"""Offline build and interface checks. Never start ADB, Android, or a network client.

Set PULSELAB_SELF_APK to require a particular built APK. A source-only checkout
can run the dependency, manifest and source checks before the APK exists.
"""
import hashlib
import io
import os
from pathlib import Path
import re
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from pulselab.bridge import Bridge
from pulselab.lab import Lab


ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"
DEPS = ANDROID / "deps"
SRC = ANDROID / "src/io/pulselab/agent"
ATTR = "{http://schemas.android.com/apk/res/android}"
CLASSES = {
    "libadb.aar": "io/github/muntashirakon/adb/AbsAdbConnectionManager",
    "conscrypt.aar": "org/conscrypt/Conscrypt",
    "spake2.aar": "io/github/muntashirakon/crypto/spake2/Spake2Context",
    "bcprov.jar": "org/bouncycastle/x509/X509V3CertificateGenerator",
}
NATIVE = {"conscrypt.aar": "libconscrypt_jni.so", "spake2.aar": "libspake2.so"}
ABIS = {"arm64-v8a": (2,183), "armeabi-v7a": (1,40), "x86": (1,3), "x86_64": (2,62)}


def source(name):
    return (SRC / (name + ".java")).read_text(encoding="utf-8-sig")


def native_files():
    for aar, library in NATIVE.items():
        with ZipFile(DEPS / aar) as package:
            for abi in ABIS:
                name = abi + "/" + library
                yield abi, name, package.read("jni/" + name)


def dex_definitions(data):
    """Read defined class descriptors, excluding references to absent classes."""
    if not data.startswith(b"dex\n"):
        raise ValueError("Unrecognized dex")

    def word(offset):
        return struct.unpack_from("<I", data, offset)[0]

    strings, types = word(60), word(68)
    count, classes = word(96), word(100)
    for i in range(count):
        type_index = word(classes + i * 32)
        name_index = word(types + type_index * 4)
        start = word(strings + name_index * 4)
        # DEX strings begin with the variable-length UTF-16 size.
        while data[start] & 0x80:
            start += 1
        start += 1
        yield data[start:data.index(b"\0", start)]


class DependencyTests(unittest.TestCase):
    def test_exact_runtime_dependencies_are_pinned_and_verified(self):
        entries = {}
        for line in (DEPS / "checksums.txt").read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r"([0-9a-f]{64})  ([a-z0-9-]+\.(?:aar|jar))", line)
            self.assertIsNotNone(match, line)
            digest, name = match.groups()
            self.assertIn(name, CLASSES)
            self.assertNotIn(name, entries)
            entries[name] = digest
            self.assertEqual(hashlib.sha256((DEPS / name).read_bytes()).hexdigest(), digest, name)
        self.assertEqual(set(entries), set(CLASSES))
        script = (ANDROID / "build.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("checksums.txt", script)
        self.assertLess(script.index("Get-FileHash $artifact -Algorithm SHA256"),
                        script.index("OpenRead($artifact)"))
        self.assertRegex(script, r"(?m)com\.android\.tools\.r8\.D8 .+@jars")
        self.assertIn("-C $native lib", script)

    def test_aar_classes_and_native_payloads_are_complete(self):
        for name, cls in CLASSES.items():
            with self.subTest(name=name), ZipFile(DEPS / name) as package:
                self.assertIsNone(package.testzip())
                if name.endswith(".jar"):
                    self.assertIn(cls + ".class", package.namelist())
                    continue
                self.assertEqual(package.namelist().count("classes.jar"), 1)
                with ZipFile(io.BytesIO(package.read("classes.jar"))) as classes:
                    self.assertIn(cls + ".class", classes.namelist())
                    self.assertIsNone(classes.testzip())
                libs = sorted(n for n in package.namelist() if n.endswith(".so"))
                expected = ["jni/" + abi + "/" + NATIVE[name] for abi in ABIS] if name in NATIVE else []
                self.assertEqual(libs, sorted(expected))
                manifest = ET.fromstring(package.read("AndroidManifest.xml"))
                self.assertEqual(list(manifest.findall("application/*")), [])

    def test_native_architecture_and_64_bit_load_alignment(self):
        for abi, name, data in native_files():
            with self.subTest(library=name):
                self.assertEqual(data[:4], b"\x7fELF")
                self.assertEqual(data[5], 1)  # little endian
                self.assertEqual((data[4],struct.unpack_from("<H", data, 18)[0]), ABIS[abi])
                if data[4] != 2:
                    continue
                start = struct.unpack_from("<Q", data, 32)[0]
                size, count = struct.unpack_from("<HH", data, 54)
                self.assertGreaterEqual(size, 56)
                loads = []
                for i in range(count):
                    kind, _, offset, vaddr, _, _, _, alignment = struct.unpack_from(
                        "<IIQQQQQQ", data, start + i * size)
                    if kind == 1:
                        self.assertEqual((vaddr - offset) % 16384, 0)
                        loads.append(alignment)
                self.assertTrue(loads)
                self.assertGreaterEqual(min(loads), 16384)


class SelfBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.manifest = ET.parse(ANDROID / "AndroidManifest.xml").getroot()
        self.app = self.manifest.find("application")

    def test_only_wireless_worker_in_private_process(self):
        components = [node for node in self.app if node.get(ATTR + "process") == ":wireless"]
        self.assertEqual(len(components), 1)
        service = components[0]
        self.assertEqual(service.tag, "service")
        self.assertEqual(service.get(ATTR + "name"), ".SelfWorker")
        self.assertEqual(service.get(ATTR + "exported"), "false")
        self.assertIsNone(service.find("intent-filter"))
        self.assertIn('getPackageName()+":wireless"', re.sub(r"\s+", "", source("SelfWorker")))
        for file in SRC.glob("*.java"):
            if file.stem not in {"SelfIdentity", "SelfWorker"}:
                self.assertNotRegex(source(file.stem), r"import (io\.github\.muntashirakon|org\.conscrypt|org\.bouncycastle)\.")

    def test_no_new_public_component_or_powerful_permission(self):
        self.assertEqual(self.app.get(ATTR + "allowBackup"), "false")
        self.assertEqual(self.app.get(ATTR + "usesCleartextTraffic"), "false")
        for node in self.app:
            if node.get(ATTR + "exported") == "false":
                continue
            name = node.get(ATTR + "name")
            self.assertEqual(node.tag, "activity")
            if name != ".MainActivity":
                self.assertEqual(node.get(ATTR + "permission"), "android.permission.DUMP", name)
        allowed = {"CAMERA","INTERNET","ACCESS_NETWORK_STATE","CHANGE_NETWORK_STATE",
                   "SYSTEM_ALERT_WINDOW","POST_NOTIFICATIONS","FOREGROUND_SERVICE",
                   "FOREGROUND_SERVICE_CONNECTED_DEVICE"}
        for node in self.manifest:
            if node.tag.startswith("uses-permission"):
                self.assertIn(node.get(ATTR + "name"), {"android.permission." + p for p in allowed})

    def test_only_own_phone_can_be_addressed(self):
        discovery = source("SelfDiscovery")
        for service in ("_adb-tls-connect._tcp.", "_adb-tls-pairing._tcp."):
            self.assertIn(service, discovery)
        self.assertIn("ownAddress(cm, source,", discovery)
        self.assertIn("stopServiceDiscovery(", discovery)
        worker = source("SelfWorker")
        self.assertRegex(worker, r'\bDEVICE\s*=\s*"127\.0\.0\.1"')
        calls = re.findall(r"\bclient\.(?:connect|pair)\(\s*([^,]+),", worker)
        self.assertEqual(calls, ["DEVICE", "DEVICE"])

    def test_no_general_command_or_host_argument(self):
        code = "\n".join(source(f.stem) for f in SRC.glob("Self*.java"))
        self.assertNotRegex(code, r"Runtime\.getRuntime|ProcessBuilder|\.exec\s*\(")
        self.assertEqual(code.count("shell:"), 1)
        self.assertEqual(re.findall(r"\.openStream\((.*?)\)", code), ["cmd"])
        worker = source("SelfWorker")
        fields = set(re.findall(r'\bb\.get\w*\("([^"]+)"', worker))
        self.assertEqual(fields, {"port","code","previous","sink","session"})
        self.assertIn("getApplicationInfo().sourceDir", worker)
        self.assertIn("path.matches(", worker)
        self.assertIn("io.pulselab.agent.LocalCollector", worker)
        command = worker.split("String cmd", 1)[1].split("try (AdbStream", 1)[0]
        variables = re.sub(r'"(?:\\.|[^"\\])*"', "", command)
        self.assertEqual(set(re.findall(r"\b\w+\b", variables)), {"sink","path"})
        self.assertIn("stream.write(", worker)

    def test_identity_and_code_are_not_user_preferences_or_log_fields(self):
        identity = source("SelfIdentity")
        self.assertIn("getNoBackupFilesDir()", identity)
        self.assertIn("AndroidKeyStore", identity)
        self.assertIn("file.finishWrite(", identity)
        self.assertNotIn("getSharedPreferences(", identity)
        coordinator = source("SelfActivation")
        self.assertNotRegex(coordinator, r"\.edit\(\)[^;]*\.putString\(")
        for file in SRC.glob("Self*.java"):
            self.assertNotRegex(source(file.stem), r"\bLog\.\w+\(|printStackTrace\(|System\.(?:out|err)\.")
        panel = source("SelfPanel")
        self.assertIn("FLAG_SECURE", panel)
        self.assertIn("Arrays.fill(digits,", panel)
        self.assertIn("isKeyguardLocked()", panel)

    def test_service_ownership_and_cleanup_guards(self):
        coordinator = source("SelfActivation")
        for check in ("localDemand()", "localEnabled()", "isCameraMode()", "isOnline()"):
            self.assertIn(check, coordinator)
        self.assertIn("unbindService(", coordinator)
        self.assertIn("onBindingDied(", coordinator)
        self.assertIn("onServiceDisconnected(", coordinator)
        self.assertIn("onNullBinding(", coordinator)
        self.assertIn("SelfActivation.stop(this)", source("AgentService"))
        self.assertIn("self.destroy()", source("MainActivity"))
        self.assertIn("windows.removeViewImmediate(", source("SelfPanel"))

    def test_forget_blocks_reuse_until_worker_ack_and_keeps_retry_available(self):
        coordinator = re.sub(r"\s+", "", source("SelfActivation"))
        forget = coordinator.split("staticvoidforget(", 1)[1].split("staticvoidbegin(", 1)[0]
        self.assertLess(forget.index('putBoolean("erasing",true)'), forget.index("begin(c,SelfWorker.FORGET"))
        self.assertNotIn(".clear()", forget)
        self.assertIn('op!=SelfWorker.FORGET&&prefs(c).getBoolean("erasing",false)', coordinator)
        self.assertIn('prefs(agent).getBoolean("erasing",false)', coordinator)
        self.assertIn("if(pending==task)task.bind()", coordinator)
        result = coordinator.split("booleanresult(Message", 1)[1]
        self.assertLess(result.index("pending!=this"),result.index("if(op==SelfWorker.FORGET)"))
        self.assertLess(result.index("m.arg1!=1"),result.index("if(op==SelfWorker.FORGET)"))
        self.assertIn("if(op==SelfWorker.FORGET){prefs(context).edit().clear()", result)
        self.assertIn("forget.setEnabled(true)", source("SelfPanel"))

    def test_manual_stop_blocks_automatic_pair_and_activity_resume(self):
        pair = re.sub(r"\s+", "", source("PairActivity"))
        main = re.sub(r"\s+", "", source("MainActivity"))
        service = re.sub(r"\s+", "", source("AgentService"))
        self.assertLess(main.index("putBoolean(AgentService.STOPPED,true)"),main.index("stopService("))
        self.assertLess(service.index("putBoolean(STOPPED,true)"),service.index("stopSelf()"))
        self.assertIn("!prefs.getBoolean(AgentService.STOPPED,false)",main)
        guard = 'getBoolean(AgentService.STOPPED,false)&&!getIntent().getBooleanExtra("requested",false))return;'
        self.assertLess(pair.index(guard),pair.index("startForegroundService("))

    def test_port_limits_are_consistent_in_ui_and_service(self):
        panel = source("SelfPanel")
        self.assertIn("value >= 1024 && value <= 65535", panel)
        self.assertNotIn("1 至 65535", panel)
        for name in ("SelfWorker","SelfDiscovery","SelfActivation"):
            self.assertIn("port<1024||port>65535", re.sub(r"\s+", "", source(name)))


class DesktopConsentTests(unittest.TestCase):
    def test_default_connection_does_not_request_override(self):
        for manual in (False,True):
            with self.subTest(manual=manual):
                adb = Mock()
                adb.shell.side_effect = ["package:/data/app/mock/base.apk", "ok"]
                adb.run.return_value = "23456"
                wire = Bridge(adb,"OFFLINE")
                wire._get = Mock(return_value=dict(elapsed_ms=1))
                if manual:
                    wire.connect(requested=True)
                else:
                    wire.connect()
                self.assertTrue(wire.verified)
                cmd = adb.shell.call_args.args[1]
                self.assertIn(".PairActivity",cmd)
                self.assertEqual("--ez requested true" in cmd,manual)

    def test_only_successful_user_pair_or_install_requests_override(self):
        wire = Mock(serial="OFFLINE",error="",link="paired")
        lab = SimpleNamespace(bridges={wire.serial:wire},camera=None,apk=Mock(),adb=Mock(),
                              screen=SimpleNamespace(serial=None),preview=Mock())
        Lab.attach(lab,wire)
        wire.connect.assert_called_once_with()
        args = {"serial":wire.serial}
        for operation in ("install","pair"):
            wire.connect.reset_mock()
            lab.adb.run.return_value = "Success"
            self.assertEqual(Lab.handle(lab,operation,args),"paired")
            wire.connect.assert_called_once_with(requested=True)
        wire.connect.reset_mock()
        lab.adb.run.return_value = "Failed"
        with self.assertRaises(RuntimeError):
            Lab.handle(lab,"install",args)
        wire.connect.assert_not_called()


class ApkChecks(unittest.TestCase):
    def test_packaged_libraries_and_dex_when_apk_is_built(self):
        path = Path(os.environ.get("PULSELAB_SELF_APK", ROOT / "dist/PulseLab.apk"))
        required = "PULSELAB_SELF_APK" in os.environ
        if not required and not path.is_file():
            self.skipTest("Build the APK to check the final archive")
        with ZipFile(path) as apk:
            manifest = apk.read("AndroidManifest.xml")
            version = (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip()
            if not any(version.encode(enc) in manifest for enc in ("utf-8","utf-16-le")):
                if required:
                    self.fail("The supplied APK is from a different PulseLab version")
                self.skipTest("Rebuild the APK for the current source version")
            native = list(native_files())
            self.assertEqual(len(apk.namelist()), len(set(apk.namelist())))
            self.assertFalse(any(n.endswith((".aar",".jar",".pem",".p12","monitor-adb.bin"))
                                 for n in apk.namelist()))
            self.assertEqual(sorted(n for n in apk.namelist() if n.endswith(".so")),
                             sorted("lib/" + name for _,name,_ in native))
            for _, name, data in native:
                self.assertTrue(apk.read("lib/" + name) == data, name)
            classes = set()
            for name in apk.namelist():
                if re.fullmatch(r"classes\d*\.dex", name):
                    classes.update(dex_definitions(apk.read(name)))
            markers = list(CLASSES.values()) + ["io/pulselab/agent/" + cls for cls in
                        ("SelfWorker","SelfDiscovery","SelfIdentity","SelfActivation","SelfPanel","LocalCollector")]
            for cls in markers:
                self.assertTrue(("L" + cls + ";").encode() in classes, cls)


if __name__ == "__main__":
    unittest.main()
