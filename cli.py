"""PulseLab JSON command line for local agents and scripted lab runs."""
import argparse
import http.client
import json
import re
from pathlib import Path
import subprocess
import sys

import desktop
from pulselab.adb import Adb, check_package
from pulselab.bridge import adb_path
from pulselab import benchmark, presentations, trace
from tools.run_scenario import LocalAPI

FORMATS = ("summary", "project", "csv", "html")
SIMPLE = ("state", "schema", "devices", "examples", "exit")
DEVICE = ("foreground", "packages", "pair", "install", "hardware", "start", "stop")


def parser():
    root = argparse.ArgumentParser(description="PulseLab · 本机 JSON 控制台")
    root.add_argument("--port", type=int, default=39870, help="本机工作台端口 (39870)")
    root.add_argument("--version", action="version", version=desktop.VERSION)
    sub = root.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("serve", help="启动本机服务，使用 PULSELAB_TOKEN 鉴权")
    serve.add_argument("--home", type=Path)
    source = serve.add_mutually_exclusive_group()
    source.add_argument("--offline", action="store_true")
    source.add_argument("--serial")
    for op in SIMPLE:
        sub.add_parser(op)
    scan = sub.add_parser("ios-scan", help="查找已信任的 iPhone 或 iPad")
    scan.add_argument("--transport", choices=("usb", "wifi"), default="wifi")
    sub.add_parser("ios-status", help="读取 iOS 配对设备与采集状态")
    start = sub.add_parser("ios-start", help="启动 iOS 免安装采集")
    start.add_argument("--device", required=True)
    start.add_argument("--name", required=True)
    start.add_argument("--transport", choices=("usb", "wifi"))
    start.add_argument("--bundle-id", help="可选，正在运行的目标应用 Bundle ID")
    start.add_argument("--target-fps", type=int)
    start.add_argument("--fps-floor", type=int)
    frames = sub.add_parser("ios-frames-import", help="附加逐帧 present_s 或 frame_ms CSV")
    frames.add_argument("id", type=int)
    frames.add_argument("file", type=Path)
    frames.add_argument("--offset", type=float, default=0, help="加到时间戳的偏移秒数")
    frames.add_argument("--revision", type=int, required=True)
    download = sub.add_parser("ios-frames-export", help="导出对齐后的 present_s 逐帧 CSV")
    download.add_argument("id", type=int)
    download.add_argument("--out", type=Path, required=True)
    remove = sub.add_parser("ios-frames-remove", allow_abbrev=False, help="移除逐帧附件并恢复整屏统计")
    remove.add_argument("id", type=int)
    remove.add_argument("--revision", type=int, required=True)
    remove.add_argument("--confirm", action="store_true", required=True)
    stop = sub.add_parser("ios-stop")
    stop.add_argument("--id", type=int, required=True)
    listing = sub.add_parser("list", help="筛选已保存会话")
    listing.add_argument("--demo", action="store_true")
    listing.add_argument("--model")
    listing.add_argument("--package")
    compare = sub.add_parser("compare", help="按相同相对时间范围对比 2 至 4 条已结束记录")
    compare.add_argument("ids", type=int, nargs="+")
    compare.add_argument("--start", type=float, default=0)
    compare.add_argument("--end", type=float)
    for op in DEVICE:
        cmd = sub.add_parser(op)
        cmd.add_argument("--serial", required=True)
        if op == "start":
            cmd.add_argument("--name", required=True)
            cmd.add_argument("--package", required=True)
            cmd.add_argument("--duration", type=int, default=0, help="秒，0 表示手动停止")
            cmd.add_argument("--interval", type=int, choices=(1,2,3,5), default=1)
            cmd.add_argument("--screenshots", action="store_true")
        if op == "stop":
            cmd.add_argument("--id", type=int, required=True)
    for op in ("report", "points", "calibrate", "mark"):
        cmd = sub.add_parser(op)
        cmd.add_argument("id", type=int)
        if op == "report":
            cmd.add_argument("--start", type=float, default=0)
            cmd.add_argument("--end", type=float)
        if op == "points":
            cmd.add_argument("--after", type=int, default=-1)
        if op == "mark":
            cmd.add_argument("--time", type=float, required=True)
            cmd.add_argument("--label", required=True)
            cmd.add_argument("--revision", type=int, required=True)
        if op == "calibrate":
            cmd.add_argument("file", type=Path)
            cmd.add_argument("--offset", type=float, default=0)
    sub.add_parser("import").add_argument("file", type=Path)
    export = sub.add_parser("export", help="导出 ZIP，或单条工程、HTML")
    export.add_argument("ids", type=int, nargs="+")
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--format", choices=FORMATS, required=True)
    delete = sub.add_parser("delete", allow_abbrev=False, help="删除精确指定的已结束会话")
    delete.add_argument("ids", type=int, nargs="+")
    delete.add_argument("--demo", action="store_true")
    delete.add_argument("--confirm", action="store_true", required=True)
    call = sub.add_parser("call", help="通过 JSON 标准输入调用其他本机 API")
    call.add_argument("operation")
    for name in ("trace", "benchmark"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--serial", required=True)
        cmd.add_argument("--seconds", type=int, default=8)
        if name == "benchmark":
            cmd.add_argument("--rounds", type=int, default=1)
        else:
            cmd.add_argument("--out", type=Path, required=True)
            cmd.add_argument("--package", required=True)
    inspect = sub.add_parser("trace-summary", help="按包名复查原始 FrameTimeline")
    inspect.add_argument("file", type=Path)
    inspect.add_argument("--package", required=True)
    return root


def save(path, data):
    if not data:
        raise ValueError("没有可导出的数据")
    with path.open("xb") as output:
        try:
            output.write(data)
            output.flush()
        except OSError:
            output.close()
            path.unlink(missing_ok=True)
            raise
    return dict(path=str(path.resolve()), bytes=len(data))


def read(path, maximum):
    with path.open("rb") as source:
        data = source.read(maximum + 1)
    if not data or len(data) > maximum:
        raise ValueError("文件为空或超过大小上限")
    return data


def local(args):
    if args.action == "serve":
        argv = ["--headless", "--port", str(args.port)]
        if args.home:
            argv.extend(["--home", str(args.home)])
        if args.offline:
            argv.append("--offline")
        if args.serial:
            argv.extend(["--android-serial", args.serial])
        return desktop.main(argv)
    if args.action == "trace-summary":
        return trace.inspect(read(args.file, trace.MAX_BYTES), args.package)
    adb = Adb(adb_path(desktop.BASE))
    if args.action == "benchmark":
        return benchmark.benchmark(adb, args.serial, args.seconds, args.rounds)
    check_package(args.package)
    if args.out.exists():
        raise FileExistsError(str(args.out))
    raw = trace.record(adb, args.serial, args.seconds)
    summary = trace.inspect(raw, args.package)
    return dict(summary, **save(args.out, raw))


def execute(args):
    op = args.action
    if not (1 <= args.port <= 65535 or (op == 'serve' and args.port == 0)):
        raise ValueError("本机端口应为 1–65535")
    if op in ("serve", "trace", "trace-summary", "benchmark"):
        return local(args)
    api = LocalAPI(args.port)
    if op == "ios-scan":
        return api(op, transport=args.transport)
    if op == "ios-status":
        return api("state")["ios"]
    if op == "ios-start":
        extra = {"transport": args.transport} if args.transport else {}
        if args.bundle_id:
            extra["bundle_id"] = args.bundle_id
        settings = {k: getattr(args,k) for k in ("target_fps","fps_floor") if getattr(args,k) is not None}
        if settings:
            extra["profile"] = settings
        return api(op, device=args.device, name=args.name, **extra)
    if op == "ios-frames-import":
        data = read(args.file, presentations.MAX_CSV).decode("utf-8-sig")
        return api(op, id=args.id, revision=args.revision, text=data, offset=args.offset)
    if op == "ios-frames-export":
        return save(args.out, api(op, id=args.id))
    if op == "ios-frames-remove":
        return api(op, id=args.id, revision=args.revision)
    if op == "ios-stop":
        return api(op, id=args.id)
    if op == "devices":
        return api("state")["devices"]
    if op in SIMPLE:
        return api(op)
    if op == "list":
        return [r for r in api("state")["runs"] if bool(r["demo"]) == args.demo
                and (not args.model or r["model"] == args.model)
                and (not args.package or r["package"] == args.package)]
    if op == "compare":
        return api(op, ids=args.ids, start=args.start, end=args.end)
    if op == "start":
        return api(op, serial=args.serial, name=args.name, package=check_package(args.package),
                   profile={"duration":args.duration}, interval=args.interval, quality_auto=args.screenshots)
    if op == "stop":
        return api(op, serial=args.serial, id=args.id)
    if op in DEVICE:
        return api(op, serial=args.serial)
    if op == "report":
        return api(op, id=args.id, start=args.start, end=args.end)
    if op == "mark":
        return api(op, id=args.id, t=args.time, label=args.label, revision=args.revision)
    if op == "points":
        return api(op, id=args.id, after=args.after)
    if op == "calibrate":
        data = read(args.file, 8 * 1024**2).decode("utf-8-sig")
        return api(op, id=args.id, text=data, offset=args.offset)
    if op == "import":
        return api.request("project-import", read(args.file, 128 * 1024**2))
    if op == "export":
        suffix = args.out.suffix.lower()
        if suffix == ".zip":
            data = api("runs-export", ids=args.ids, format=args.format)
        elif len(args.ids) == 1 and args.format == "html" and suffix == ".html":
            data = api("html", id=args.ids[0]).encode("utf-8")
        elif len(args.ids) == 1 and args.format == "project" and suffix == ".pulselab":
            data = api("project-export", id=args.ids[0])
        else:
            raise ValueError("请使用 .zip，单条工程或报告也可以使用 .pulselab 或 .html")
        return save(args.out, data)
    if op == "delete":
        return api("runs-delete", ids=args.ids, demo=args.demo)
    if op == "call":
        if (not re.fullmatch("[a-z-]{1,48}", args.operation) or args.operation in
                ("delete","runs-delete","quality-remove","runs-export","project-import","project-export",
                 "ios-frames-import","ios-frames-export","ios-frames-remove")):
            raise ValueError("操作名无效或需要专用命令")
        body = sys.stdin.buffer.read(18 * 1024**2 + 1)
        if len(body) > 18 * 1024**2:
            raise ValueError("输入过大")
        data = json.loads(body.decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("请输入 JSON 对象")
        return api(args.operation, **data)
    raise ValueError("未知命令")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        data = execute(args)
        if args.action != "serve":
            print(json.dumps(dict(ok=True, version=desktop.VERSION, data=data),
                             ensure_ascii=False, allow_nan=False))
        return 1 if args.action == "benchmark" and not data["passed"] else 0
    except (OSError, ValueError, TypeError, RuntimeError, http.client.HTTPException,
            subprocess.SubprocessError) as error:
        print(json.dumps(dict(ok=False, error=str(error)[:500]), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
