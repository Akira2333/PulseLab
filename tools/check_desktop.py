"""Check a local desktop build on loopback, without ADB, UI or a persistent profile."""

import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request


def check():
    root = Path(__file__).resolve().parents[1]
    binary = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / "dist/PulseLab.exe"
    version = (root / "VERSION").read_text().strip()
    token = secrets.token_hex(32)
    with socket.socket() as bind:
        bind.bind(("127.0.0.1", 0))
        port = str(bind.getsockname()[1])
    url = "http://127.0.0.1:" + port
    local = build_opener(ProxyHandler({}))

    def call(action, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + token
        with local.open(Request(url + "/api/" + action, b"{}", headers), timeout=4) as response:
            return json.load(response)

    with tempfile.TemporaryDirectory(prefix="smoke-", dir=root / "build") as home:
        command = ([str(binary), "--port", port, "serve", "--offline"] if len(sys.argv) > 1
                   else [str(binary), "--headless", "--offline", "--port", port])
        proc = subprocess.Popen([*command, "--home", home], cwd=root,
                                env=dict(os.environ, PULSELAB_TOKEN=token),
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            deadline = time.monotonic() + 45
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    with local.open(url + "/", timeout=2) as page:
                        if b"PulseLab" not in page.read():
                            raise RuntimeError("Unexpected desktop page")
                    break
                except URLError:
                    time.sleep(0.2)
            else:
                raise RuntimeError("Desktop did not start")
            try:
                call("schema", auth=False)
            except HTTPError as exc:
                if exc.code != 403:
                    raise
            else:
                raise RuntimeError("Unauthenticated request accepted")
            schema = call("schema")
            if schema["version"] != version or "mj_per_frame" not in schema["data"]["metrics"]:
                raise RuntimeError("Unexpected desktop schema or version")
            call("exit")
            if proc.wait(timeout=15) != 0:
                raise RuntimeError("Desktop did not exit normally")
            print("Desktop", version, "offline startup, page, authorization, schema and exit OK")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


if __name__ == "__main__":
    check()
