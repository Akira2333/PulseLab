from pathlib import Path
import tempfile
import unittest

from pulselab.store import Store
from pulselab.presets import preset
from pulselab.projects import export_project, import_project


class DesignPresets(unittest.TestCase):
    def test_profile_persists_without_leaking_to_other_pcs(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "source.db"
            src, dest = Store(db), Store(Path(temp)/"other.db")
            config = {"ambient":"25","color":"ice","mode":"本机预设","title":"帧率测试"}
            self.assertIsNone(preset(src, {}))
            self.assertEqual(preset(src, {"values":config}), config)
            self.assertEqual(preset(Store(db), {}), config)
            src.examples()
            payload = export_project(src, src.runs()[0]["id"])
            self.assertNotIn("本机预设".encode(), payload)
            import_project(dest,payload)
            self.assertIsNone(preset(dest, {}))
            for bad in (None, {"name":"x"}, {"title":True}, {"note":"x"},
                        {"credit":"a"*97}, {"color":"bad\r\n"}, {"front":{}}, {"game":"x"}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    preset(src, {"values":bad})
            self.assertEqual(preset(src, {}), config)
