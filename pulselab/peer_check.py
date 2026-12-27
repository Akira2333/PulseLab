"""Explicit, single-device Android integration check. Never installs or starts a collector."""
import json
import time

from .adb import Adb, check_serial
from .analysis import numeric
from .bridge import Bridge, adb_path, peer_package


def probe(adb, serial, package, wait=time.sleep):
    if not package:
        raise ValueError("需要 --android-agent")
    wire = Bridge(adb, check_serial(serial), peer_package(package))
    report = dict(package=wire.package, ok=False, protocol=1, role="monitor",
                  signed=False, query_supported=False, clock_advanced=False)
    try:
        wire.connect(requested=True)
        if not wire.verified:
            # Avoid persisting untrusted shell or HTTP error text.
            report["error"] = ("找不到指定包，请核对 applicationId" if wire.error.startswith("未安装") else
                               "握手失败。核对 PairActivity、前台服务、39861 端口、签名与 /sample 必填字段")
            return report
        report["signed"] = True
        first = wire.request("/sample")
        # An empty query keeps the path compatible without injecting a fake FPS.
        second = wire.send_metrics({})
        report["query_supported"] = True
        for _ in range(3):
            if second["elapsed_ms"] > first["elapsed_ms"] + 100:
                break
            wait(.7)
            second = wire.request("/sample")
        report["link"] = wire.link
        report["clock_advanced"] = second["elapsed_ms"] > first["elapsed_ms"] + 100
        report["power_inputs"] = {
            "current_ma": numeric(second.get("current_raw_ma", second.get("current_ma"))),
            "voltage_mv": numeric(second.get("voltage_mv")),
            "charging": type(second.get("charging")) is bool,
            "battery_status": type(second.get("battery_status")) is int,
        }
        report["requests_preview"] = second.get("wants_preview") is True
        report["ok"] = report["clock_advanced"]
        if not report["ok"]:
            report["error"] = "时间戳未推进，请检查采样周期及 elapsed_ms"
        return report
    except Exception:
        report["error"] = "采样失败，请检查 /sample 与 /sample?empty=1 的签名、字段及响应时间"
        return report
    finally:
        wire.close()


def write_check(base, path, serial, package):
    # Reserve an unused report path before making any connection.
    with path.open("x", encoding="utf-8") as out:
        report = probe(Adb(adb_path(base)), serial, package)
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    return report["ok"]
