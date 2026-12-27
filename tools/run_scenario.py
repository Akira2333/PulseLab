"""Explicit, serial-only batch playback through a local PulseLab headless server."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pulselab.adb import check_package, check_serial
from pulselab.gestures import validate


class LocalAPI:
    def __init__(self, port):
        self.port = port
        self.token = os.getenv("PULSELAB_TOKEN", "")
        if len(self.token) < 32 or not all(33 <= ord(c) <= 126 for c in self.token):
            raise ValueError("请设置至少 32 位可打印、无空格的 ASCII 环境变量 PULSELAB_TOKEN")
        self.version = None

    def __call__(self, op, **parameters):
        body = json.dumps(parameters, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return self.request(op, body)

    def request(self, op, body):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=150 if op in ("install", "runs-export", "project-export", "ios-frames-import", "ios-frames-export") else 30)
        try:
            client.request("POST", "/api/" + op, body, {
                "Host": "127.0.0.1:%d" % self.port,
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.token})
            response = client.getresponse()
            if response.status == 200 and op in ("project-export", "runs-export", "ios-frames-export"):
                return response.read()
            result = json.loads(response.read())
            if response.status != 200:
                raise RuntimeError(result.get("error", "API 请求失败"))
            self.version = result["version"]
            return result["data"]
        finally:
            client.close()


def arguments(argv):
    parser = argparse.ArgumentParser(description="PulseLab 本地批量场景测试")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="仅离线校验，完全不连接服务")
    mode.add_argument("--execute", action="store_true", help="在所选设备上实际执行手势")
    parser.add_argument("--serial", required=True, help="ADB 设备标识")
    parser.add_argument("--package", required=True, help="已打开的前台应用包名")
    parser.add_argument("--script", type=Path, required=True, help="UTF-8 JSON 动作数组")
    parser.add_argument("--port", type=int, default=39870, help="本机 API 端口")
    parser.add_argument("--seconds", type=int, default=60, help="每轮开始回放后采集的秒数")
    parser.add_argument("--interval", type=int, choices=(1, 2, 3, 5), default=1)
    parser.add_argument("--count", type=int, default=1, help="每轮内回放脚本的次数")
    parser.add_argument("--runs", type=int, default=1, help="独立会话数")
    parser.add_argument("--out", type=Path, default=Path("results"), help="输出目录")
    args = parser.parse_args(argv)
    check_serial(args.serial)
    check_package(args.package)
    if not 1 <= args.port <= 65535 or not 1 <= args.seconds <= 86400:
        raise ValueError("端口范围为 1–65535，每轮时长范围为 1–86400 秒")
    if not 1 <= args.count <= 1000 or not 1 <= args.runs <= 100:
        raise ValueError("每轮回放次数应为 1–1000，会话数应为 1–100")
    raw = args.script.read_bytes()
    if len(raw) > 2 * 1024**2:
        raise ValueError("脚本超过 2 MiB")
    args.actions = validate(json.loads(raw.decode("utf-8-sig")))
    args.digest = hashlib.sha256(raw).hexdigest()
    return args


def check_idle(state, serial):
    if not any(d["serial"] == serial and d["state"] == "device" for d in state["devices"]):
        raise RuntimeError("指定设备尚未就绪，请检查授权和当前传输标识")
    if state["sessions"] or state["playing"] or state["recording"] or state["camera"]:
        raise RuntimeError("服务已有采集、录制、回放或相机任务，未开始新会话")


def active(state, serial, rid):
    session = state["sessions"].get(serial)
    if not session or session["id"] != rid or session["stopping"]:
        raise RuntimeError("会话已被停止、断开或替换")
    if session["error"]:
        raise RuntimeError(session["error"])


def stop_owned(api, serial, rid):
    state = api("state")
    session = state["sessions"].get(serial)
    if session and session["id"] == rid and not session["stopping"]:
        api("stop", serial=serial, id=rid)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state = api("state")
        run = next((r for r in state["runs"] if r["id"] == rid), None)
        if run and not run["open"] and state["playing"] != serial:
            return run
        time.sleep(.3)
    raise RuntimeError("会话结束确认超时，请在服务端检查会话 %d" % rid)


def run_once(api, args, index):
    serial, package = args.serial, args.package
    check_idle(api("state"), serial)
    if api("foreground", serial=serial) != package:
        raise RuntimeError("请将指定应用置于前台，未开始采集或回放")
    name = "场景 %s · %d/%d" % (args.script.stem[:50], index, args.runs)
    rid = api("start", serial=serial, package=package, name=name, interval=args.interval)
    print("已建立会话 %d" % rid, flush=True)
    status = "回放完成"
    try:
        # Confirm the first ADB sample before injecting anything.
        deadline = time.monotonic() + 20
        while True:
            state = api("state")
            active(state, serial, rid)
            if state["playing"] or state["recording"] or state["camera"]:
                raise RuntimeError("检测到其他操作，取消回放")
            points = api("points", id=rid)
            if points:
                if not points[-1].get("is_foreground") or points[-1].get("foreground") != package:
                    raise RuntimeError("首个样本无法确认目标前台，取消回放")
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("等待首个样本超时")
            time.sleep(.25)

        api("play", serial=serial, package=package, actions=args.actions, count=args.count)
        deadline = time.monotonic() + args.seconds
        while True:
            state = api("state")
            active(state, serial, rid)
            if state["playing"] not in ("", serial):
                raise RuntimeError("检测到其他设备的回放任务")
            complete = state.get("playback_status")=="completed" if "playback_status" in state else state["notice"]=="回放完成"
            if not state["playing"] and not complete:
                raise RuntimeError(state["notice"] or "回放意外结束")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if state["playing"]:
                    status = "到达采集时限，回放未完成"
                break
            time.sleep(min(.5, remaining))
    finally:
        run = stop_owned(api, serial, rid)
    points = api("points", id=rid)
    if run["demo"] or run["package"] != package or run["samples"] != len(points):
        raise RuntimeError("会话元数据与采样结果不一致")
    report = dict(version=api.version, run=run, points=points, playback=status,
                  scenario=dict(sha256=args.digest, count=args.count, seconds=args.seconds,
                                index=index, runs=args.runs))
    path = args.out / ("scenario-%d-%d.json" % (rid, time.time_ns()))
    with path.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, allow_nan=False, indent=2)
    print("%s，已导出 %s" % (status, path), flush=True)
    return path


def main(argv=None):
    args = arguments(argv)
    print("%d 步 × %d 次，每轮 %d 秒，共 %d 轮，目标应用 %s" %
          (len(args.actions), args.count, args.seconds, args.runs, args.package))
    if args.dry_run:
        print("离线校验通过，未连接 API 或设备")
        return
    api = LocalAPI(args.port)
    args.out.mkdir(parents=True, exist_ok=True)
    for index in range(1, args.runs + 1):
        run_once(api, args, index)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("操作已中断，请确认本机服务的会话状态")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException, KeyError) as exc:
        sys.exit("场景执行失败 · %s" % exc)
