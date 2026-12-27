import unittest
from unittest.mock import patch

from examples.frame_budget import FrameBudget
from pulselab import extensions


class FrameBudgetTest(unittest.TestCase):
    def test_budget_and_missing_samples(self):
        for fps, active, expected in ((60, True, 0), (120, True, -8.333),
                                      (30, True, 16.667), (60, False, None),
                                      (None, True, None), (0, True, None),
                                      (float("nan"), True, None)):
            with self.subTest(fps=fps, active=active):
                point = {"fps": fps, "is_foreground": active}
                extensions.extend([FrameBudget()], point)
                self.assertNotIn("processor_errors", point)
                self.assertEqual(expected, point["budget_delta_ms"])

    def test_registration_and_collision(self):
        with patch.object(extensions, "PROCESSORS", [FrameBudget]):
            self.assertIn("budget_delta_ms", extensions.definitions())
            instances, errors = extensions.initialize()
            self.assertFalse(errors)
            point = {"fps": 30, "is_foreground": True, "budget_delta_ms": 42}
            extensions.extend(instances, point)
            self.assertEqual(point["budget_delta_ms"], 42)
            self.assertIn("FrameBudget", point["processor_errors"][0])
