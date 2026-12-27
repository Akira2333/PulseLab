"""Pass synthetic packets between the unmodified desktop client and Java wire codec."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pulselab.bridge import Bridge
from pulselab.analysis import Optical


def run(java, classpath):
    bridge = Bridge(None, "loopback")
    command = [java, "-cp", classpath, "io.pulselab.agent.BridgeFixture"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="ascii") as process:
        try:
            process.stdin.write(bridge.token + "\n")
            process.stdin.flush()
            bridge.usb = int(process.stdout.readline())
            try:
                Bridge(None, "unpaired")._get("127.0.0.1", bridge.usb, "/sample", 2)
                raise AssertionError("unpaired client accepted")
            except ValueError:
                pass
            sample = bridge.request("/sample?fps=59.85&cpu=21.33")
            assert sample == {"label": "测试手机", "fps": 59.85, "cpu": 21.33}
            assert bridge.request("/camera/start")["ok"]
            optical = Optical()
            optical.feed(bridge.request("/frame"))
            measured = optical.read()
            assert measured["camera_fps"] == 50.0 and measured["optical_fps"] == 50.0
            assert not bridge.request("/frame")["frames"]
            assert bridge.request("/camera/stop")["ok"]
            assert process.wait(timeout=8) == 0
        finally:
            if process.poll() is None:
                process.terminate()
    print("PulseLab Java/Python loopback passed: denied peer, signed sample, 51 synthetic frames and camera control.")


if __name__ == "__main__":
    run(*sys.argv[1:])
