"""PulseLab desktop entry. The embedded API only binds to IPv4 loopback."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import webbrowser

from pulselab.lab import Lab
from pulselab.host import default_home, base_dir
from pulselab.store import encode

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
BASE = base_dir(ROOT)
VERSION = (ROOT/"VERSION").read_text().strip()
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js","text/javascript"),
         "/insights.js": ("insights.js","text/javascript"),
         "/style.css": ("style.css","text/css"), "/logo.svg": ("logo.svg","image/svg+xml")}
for name in ("compare.js","calibration.js","records.js","records.css","charts.js","forecast.js","quality.js","quality.css","quality-metrics.js","quality-worker.js","quality-engine.js","quality-audit.js","ios.js","performance.js","performance.css","display.js","panel.js","panel-plot.js","panel.css","quality-verdict.js","quality-report.js","timeview.js","studio.css","studio.js","poster.js","thermal.js","thermal.css","ocr.js","evidence.js"):
    FILES["/"+name] = (name, "text/css" if name.endswith(".css") else "text/javascript")


class API(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime if mime=="application/octet-stream" else mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "media-src 'self' blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass

    def valid(self):
        host = "127.0.0.1:"+str(self.server.server_port)
        return self.headers.get("Host")==host and self.headers.get("Origin","http://"+host)=="http://"+host

    def do_GET(self):
        if not self.valid() or self.path not in FILES:
            return self.send(404,b"{}")
        name,mime = FILES[self.path]
        try:
            body=(ROOT/"web"/name).read_bytes()
        except OSError:
            return self.send(404,b"{}")
        self.send(200,body,mime)

    def do_POST(self):
        if (not self.valid() or not self.path.startswith("/api/") or
                not hmac.compare_digest(self.headers.get("Authorization","").encode(),
                                        ("Bearer "+self.server.secret).encode())):
            return self.send(403,b'{"error":"Forbidden"}')
        try:
            length = int(self.headers.get("Content-Length",0))
            op = self.path[5:]
            limit = {"ios-frames-import":34,"calibrate":18,"display-match":12,"display-export":32,"display-review":4,"quality-add":28,"project-import":128, "edit":18, "ocr":10}.get(op,2)
            if not 0 <= length <= limit*1024*1024:
                raise ValueError("请求超过 %d MiB" % limit)
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("文件传输不完整")
            data = body if op=="project-import" else json.loads(body or b"{}")
            if op!="project-import" and not isinstance(data,dict):
                raise ValueError("需要 JSON 对象")
            self.server.touch = time.monotonic()
            if op=="design-preset":
                from pulselab.presets import preset
                result=preset(self.server.lab.store,data)
            elif op=="ocr":
                from pulselab.ocr import read_temperatures
                result=read_temperatures(data)
            elif op=="exit":
                self.server.finished.set()
                result = True
            else:
                result = self.server.lab.handle(op,data)
            if op in ("project-export", "runs-export", "ios-frames-export"):
                return self.send(200,result,"application/octet-stream")
            self.send(200,encode(dict(data=result,version=VERSION)).encode())
        except Exception as exc:
            self.send(400,encode(dict(error=str(exc)[:500] or "请求失败")).encode())


def server(lab, port=0, secret=None):
    srv = ThreadingHTTPServer(("127.0.0.1",port),API)
    srv.secret, srv.lab = secret or secrets.token_hex(32),lab
    srv.finished = threading.Event()
    srv.touch = time.monotonic()
    return srv


def launch(url):
    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", url])
        return
    for name in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
        for prefix in ("ProgramFiles(x86)","ProgramFiles","LOCALAPPDATA"):
            app = Path(os.getenv(prefix,"."))/name
            if app.exists():
                subprocess.Popen([str(app),"--app="+url,"--window-size=1450,930","--no-first-run"])
                return
    webbrowser.open(url)


def message(s):
    if sys.stderr:
        print(s,file=sys.stderr)
    elif os.name=="nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0,str(s),"PulseLab",0x40)


def lock_home(home):
    # Retain the handle for process lifetime. Only one writer can recover pending runs.
    handle = (home/"pulse.lock").open("a+b")
    try:
        if os.name=="nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError("PulseLab 已在运行。请切换至已有窗口，或在关闭窗口后等待 90 秒。")
    return handle


def watch_parent(finished):
    # A dedicated pipe belongs to the native window. EOF also covers a crash.
    try:
        os.read(0, 1)
    except OSError:
        pass
    finished.set()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--home",type=Path,default=default_home())
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--android-serial", help="limit Android discovery and pairing to one ADB endpoint")
    parser.add_argument("--android-agent", help="external v1 Android applicationId, no install or bundled collector")
    parser.add_argument("--check-agent", type=Path, metavar="NEW_JSON", help="test one external agent and exit")
    parser.add_argument("--port", type=int,default=0)
    args = parser.parse_args(argv)
    if args.check_agent:
        if not args.android_serial or not args.android_agent or args.offline:
            parser.error("--check-agent requires --android-serial and --android-agent, without --offline")
        from pulselab.peer_check import write_check
        ok = write_check(BASE, args.check_agent, args.android_serial, args.android_agent)
        raise SystemExit(0 if ok else 1)
    token = os.getenv("PULSELAB_TOKEN") if args.headless else None
    if args.headless and (not token or len(token)<32 or not all(33 <= ord(c) <= 126 for c in token)):
        raise ValueError("无界面模式需要设置至少 32 位 ASCII 环境变量 PULSELAB_TOKEN")
    args.home.mkdir(parents=True,exist_ok=True)
    handle = lock_home(args.home)
    lab = Lab(BASE,args.home,discover=not args.offline,android_serial=args.android_serial,android_agent=args.android_agent)
    srv = server(lab,args.port,token)
    try:
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        url = "http://127.0.0.1:%d/"%srv.server_port
        if args.headless:
            if sys.platform == "darwin" and os.getenv("PULSELAB_WINDOW_PIPE") == "1":
                threading.Thread(target=watch_parent, args=(srv.finished,), daemon=True).start()
            if sys.stdout:
                print(url,flush=True)
        else:
            launch(url+"#"+srv.secret)
        while not srv.finished.wait(1):
            if not args.headless and time.monotonic()-srv.touch>90:
                break
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        srv.server_close()
        lab.close()
        handle.close()


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        message(str(exc))
        sys.exit(1)
