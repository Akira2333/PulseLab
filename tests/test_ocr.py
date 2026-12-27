import base64
from unittest import TestCase
from unittest.mock import patch

from pulselab.ocr import read_temperatures, temperatures


class RecognitionTests(TestCase):
    def test_ambiguous_readings(self):
        self.assertEqual([c["value"] for c in temperatures(
            ["中心 39 . 6", "最高 41.3°C", "最低 23，4", "−11.4°C", "41.30 °C"])],
            [39.6,41.3,23.4,-11.4])
        self.assertEqual(temperatures(["42.5℉", "42.5 °F","2026-12-18","16:48:10"]),[])
        candidates=[c["value"] for c in temperatures(["Spot 1 42.3 C"])]
        self.assertNotIn(142.3,candidates)
        self.assertIn(42.3,candidates)
        candidate=temperatures(["最 高 41 3"])[0]
        self.assertEqual(candidate["value"],41.3)
        self.assertIn("待确认",candidate["line"])

    def test_invalid_image_does_not_start_ocr(self):
        with patch("pulselab.ocr.subprocess.run") as run:
            for data in ("not-base64",base64.b64encode(b"any document").decode(),None):
                with self.assertRaises(ValueError):
                    read_temperatures({"png":data})
            run.assert_not_called()
