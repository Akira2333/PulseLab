"""Batch example tests. All transports are simulated."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import run_scenario as scenario


SCRIPT = str(Path(__file__).resolve().parents[1] / "examples/scroll.json")
CLI = ["--serial", "DEVICE", "--package", "com.example.reader", "--script", SCRIPT]


class FakeAPI:
    version = "test"

    def __init__(self):
        self.calls = []
        self.foreground = "com.example.reader"
        self.state = dict(devices=[dict(serial="DEVICE", state="device")], sessions={},
                          playing="", recording="", camera=None, runs=[], notice="")

    def __call__(self, op, **kwargs):
        self.calls.append(op)
        if op == "state":
            return self.state
        if op == "foreground":
            return self.foreground
        if op == "start":
            self.state["sessions"]["DEVICE"] = dict(id=42, stopping=False, error="")
            return 42
        if op == "play":
            self.state["notice"] = "回放完成"
            return True
        if op == "points":
            return [dict(seq=0, is_foreground=True, foreground=self.foreground)]
        if op == "stop":
            self.state["sessions"].clear()
            self.state["runs"] = [dict(id=42, package=self.foreground, open=False,
                                       demo=0, samples=1)]
            return True
        raise AssertionError("Unexpected API call: " + op)


class ScenarioTests(unittest.TestCase):
    def test_dry_run_never_connects(self):
        with patch.object(scenario, "LocalAPI") as api, contextlib.redirect_stdout(io.StringIO()):
            scenario.main(CLI + ["--dry-run"])
            api.assert_not_called()

    def test_busy_or_wrong_package_never_starts(self):
        args = scenario.arguments(CLI + ["--execute"])
        api = FakeAPI()
        api.state["playing"] = "OTHER"
        self.assertRaises(RuntimeError, scenario.run_once, api, args, 1)
        api.state["playing"] = ""
        api.foreground = "com.other"
        self.assertRaises(RuntimeError, scenario.run_once, api, args, 1)
        self.assertEqual(api.calls, ["state", "state", "foreground"])

    def test_export(self):
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            args = scenario.arguments(CLI + ["--execute", "--out", tmp])
            with patch.object(scenario.time, "monotonic", side_effect=[0, 1, 62, 63, 64]):
                path = scenario.run_once(api, args, 1)
            result = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result["run"]["id"], 42)
        self.assertEqual(result["points"][0]["seq"], 0)
        self.assertEqual(api.calls.count("stop"), 1)
        self.assertLess(api.calls.index("foreground"), api.calls.index("start"))
        self.assertLess(api.calls.index("points"), api.calls.index("play"))

    def test_replaced_session_is_not_stopped(self):
        api = FakeAPI()
        api.state["sessions"]["DEVICE"] = dict(id=43, stopping=False, error="")
        api.state["runs"] = [dict(id=42, open=False)]
        scenario.stop_owned(api, "DEVICE", 42)
        self.assertNotIn("stop", api.calls)
