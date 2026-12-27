"""Exercise packaged CLI, offline data isolation, export and import, without ADB."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from zipfile import ZipFile


def check():
    root = Path(__file__).resolve().parents[1]
    desktop = root / "dist/PulseLab.exe"
    cli = root / "dist/PulseLab-CLI.exe"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    env = dict(os.environ, PULSELAB_TOKEN=secrets.token_hex(32))
    with tempfile.TemporaryDirectory(prefix="cli-") as directory:
        def call(*args):
            output = subprocess.check_output([cli, "--port", port, *args],
                                             env=env, encoding="utf8", timeout=30)
            return json.loads(output)["data"]

        proc = subprocess.Popen([desktop, "--headless", "--offline", "--port", port,
                                 "--home", directory], env=env)
        try:
            deadline = time.monotonic() + 30
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", int(port)), timeout=.5):
                        break
                except OSError:
                    time.sleep(.1)
            assert call("list") == []
            ids = call("examples")
            assert len(ids) == 3 and call("list") == []
            assert call("report", str(ids[0]))["summary"]["samples"] == 181
            summary = Path(directory) / "runs.zip"
            call("export", *map(str, ids), "--format", "summary", "--out", summary)
            with ZipFile(summary) as archive:
                assert archive.read("summary.csv").count(b"\n") == 4
            project = Path(directory) / "snapshot.pulselab"
            call("export", str(ids[0]), "--format", "project", "--out", project)
            other = call("import", project)
            assert other not in ids
            assert call("delete", str(other), "--demo", "--confirm") == 1
            call("exit")
            assert proc.wait(timeout=15) == 0
            print("Packaged desktop and CLI interoperability passed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


if __name__ == "__main__":
    check()
