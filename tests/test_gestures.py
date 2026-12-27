"""Input traces are synthetic. No test injects input into a device."""
import io
import threading
import unittest
from unittest.mock import Mock

from pulselab.adb import AdbError
from pulselab.gestures import TouchStream, Recorder, display_info, play, touch_info, validate


TOUCH = """add device 1: /dev/input/event2
  name: "keypad"
add device 2: /dev/input/event9
  name: "sample touch"
  events:
    ABS (0003): ABS_MT_SLOT           : value 0, min 0, max 9, fuzz 0
                ABS_MT_POSITION_X     : value 0, min 0, max 1024, fuzz 0
                ABS_MT_POSITION_Y     : value 0, min 0, max 2048, fuzz 0
                ABS_MT_TRACKING_ID    : value 0, min 0, max 65535, fuzz 0
  input props:
    INPUT_PROP_DIRECT
"""
DISPLAY = "Physical size: 1080x2340\nOverride size: 720x1440\n  SurfaceOrientation: 0"
TRACE = """[ 2.010000] EV_ABS ABS_MT_TRACKING_ID 00000034
[ 2.010000] EV_ABS ABS_MT_POSITION_X 00000200
[ 2.010000] EV_ABS ABS_MT_POSITION_Y 00000200
[ 2.010000] EV_SYN SYN_REPORT 00000000
[ 2.070000] EV_ABS ABS_MT_TRACKING_ID ffffffff
[ 2.070000] EV_SYN SYN_REPORT 00000000
[ 2.510000] EV_ABS ABS_MT_TRACKING_ID 00000035
[ 2.510000] EV_ABS ABS_MT_POSITION_Y 00000800
[ 2.510000] EV_SYN SYN_REPORT 00000000
[ 2.810000] EV_ABS ABS_MT_POSITION_Y 00000000
[ 2.810000] EV_SYN SYN_REPORT 00000000
[ 2.810000] EV_ABS ABS_MT_TRACKING_ID ffffffff
[ 2.810000] EV_SYN SYN_REPORT 00000000
"""
ACTIONS = [dict(type="tap", x=.5, y=.25), dict(type="wait", ms=500),
           dict(type="swipe", x=.5, y=1, x2=.5, y2=0, ms=300)]


class GestureTests(unittest.TestCase):
    def test_touch_and_display(self):
        self.assertEqual(touch_info(TOUCH), ("/dev/input/event9", [(0, 1024), (0, 2048)]))
        self.assertRaises(AdbError, touch_info, "Permission denied")
        self.assertRaises(AdbError, touch_info, TOUCH.replace("event9", "event9;evil"))
        self.assertEqual(display_info(DISPLAY), (720, 1440, 0))
        self.assertEqual(display_info("Physical size: 720x1440\nmRotation=ROTATION_270"),
                         (1440, 720, 3))
        self.assertRaises(AdbError, display_info, "Physical size: 720x1440")

    def test_trace_and_rotation(self):
        for rotation, xy in enumerate(((.5, .25), (.25, .5), (.5, .75), (.75, .5))):
            parser = TouchStream(touch_info(TOUCH)[1], rotation)
            for line in TRACE.splitlines():
                parser.feed(line)
            self.assertEqual((parser.actions[0]["x"], parser.actions[0]["y"]), xy)
            if rotation == 0:
                self.assertEqual(parser.actions, ACTIONS)

    def test_multitouch_ignored(self):
        parser = TouchStream(touch_info(TOUCH)[1], 0)
        lines = TRACE.splitlines()[:4] + [
            "[ 2.020000] EV_ABS ABS_MT_SLOT 00000001",
            "[ 2.020000] EV_ABS ABS_MT_TRACKING_ID 00000040",
            "[ 2.030000] EV_ABS ABS_MT_TRACKING_ID ffffffff",
            "[ 2.030000] EV_ABS ABS_MT_SLOT 00000000",
            "[ 2.040000] EV_ABS ABS_MT_TRACKING_ID ffffffff",
        ]
        for line in lines:
            parser.feed(line)
        self.assertEqual(parser.actions, [])

    def test_input_validation(self):
        self.assertEqual(validate(ACTIONS), ACTIONS)
        for bad in (None, [], ["x"], [{"type": "shell"}], [dict(ACTIONS[0], x=-.1)],
                    [dict(ACTIONS[0], y=True)], [dict(ACTIONS[0], x=float("nan"))],
                    [dict(ACTIONS[1], ms=0)], [dict(ACTIONS[2], ms=10001)],
                    [dict(ACTIONS[2], x2="1; echo invalid")], [dict(ACTIONS[0], script="input")]):
            self.assertRaises(ValueError, validate, bad)

    def test_record_stop(self):
        adb, process = Mock(), Mock()
        adb.shell.side_effect = [TOUCH, DISPLAY]
        ready, stopped = threading.Event(), threading.Event()

        class BlockingStream(io.StringIO):
            def __iter__(self):
                yield from TRACE.splitlines()
                ready.set()
                stopped.wait(3)

        process.stdout = BlockingStream()
        process.poll.side_effect = lambda: 0 if stopped.is_set() else None
        process.terminate.side_effect = stopped.set
        adb.stream.return_value = process
        recorder = Recorder(adb, "TEST")
        recorder.start()
        self.assertTrue(ready.wait(2))
        self.assertEqual(recorder.stop(), ACTIONS)
        adb.stream.assert_called_once_with("TEST", "exec getevent -lt /dev/input/event9")
        self.assertTrue(process.stdout.closed)

    def test_play_triggers_only_expected_commands(self):
        adb, stop = Mock(), Mock()
        stop.is_set.return_value = stop.wait.return_value = False
        fg = "mCurrentFocus=Window{43b u0 org.test/.Player}"
        adb.shell.side_effect = [DISPLAY, fg, "", fg, ""]
        play(adb, "TEST", ACTIONS, stop, "org.test")
        inputs = [call.args[1] for call in adb.shell.call_args_list if call.args[1].startswith("input")]
        self.assertEqual(inputs, ["input tap 360 360", "input swipe 360 1439 360 0 300"])
        stop.wait.assert_called_once_with(.5)

    def test_cancellation_and_focus_loss(self):
        adb, stop = Mock(), threading.Event()
        stop.set()
        play(adb, "TEST", ACTIONS, stop)
        self.assertFalse(adb.shell.called)
        stop.clear()
        adb.shell.side_effect = [DISPLAY, "mCurrentFocus=Window{4ab u0 org.other/.Login}"]
        self.assertRaises(AdbError, play, adb, "TEST", ACTIONS, stop, "org.test")
        self.assertEqual(adb.shell.call_count, 2)
