"""Persisted timeline tests exercising real SQL, export, restore and forecast entry points."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pulselab import projects
from pulselab.lab import Lab
from pulselab.store import Store
from tools.session_report import read_session


class TimelineProjects(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        self.lab = Lab(home,home,discover=False)
        self.db = self.lab.store
        self.db.examples()
        self.rid = self.db.runs()[0]["id"]

    def api(self,op,**params):
        return self.lab.handle(op,dict(id=self.rid,**params))

    def edit(self,action="exclude",**params):
        return self.api("edit",action=action,**params)

    def forecast(self):
        return self.api("forecast",scenes=[dict(id=self.rid,weight=1)],voltage=3.8,usable=95)

    def assert_view_metadata(self):
        report = self.api("report")
        project = self.api("project")
        meta = self.db.meta(self.rid)
        for field in projects.VIEW_FIELDS:
            self.assertEqual(project[field],report[field],field)
            self.assertEqual(meta[field],report["run"][field],field)
            self.assertEqual(report["run"][field],report[field],field)
        self.assertEqual(meta["samples"],report["summary"]["samples"])
        self.assertEqual(meta["power_w"],report["summary"]["power_w"])
        self.assertEqual(report["summary"]["simulated_samples"],report["simulated_samples"])
        self.assertEqual(report["exclusions"],project["exclusions"])
        self.assertEqual(len(self.api("points")),meta["samples"])

    def test_splice_then_simulate_round_trip_preserves_raw_bytes_and_display(self):
        self.api("mark",t=135,label="后段")
        original = json.loads(self.api("project-export"))
        self.assertEqual(original["version"],1)
        first = self.edit(mode="splice",start=30,end=59,revision=0)
        self.assertEqual(first,self.api("project"))
        self.assertEqual(first["splice_count"],1)
        self.assertLess(first["display_end"],first["raw_end"])
        self.assertEqual(first["exclusions"],[])
        shortened = self.api("points")
        self.assertTrue(any(p.get("splice_before") for p in shortened))
        second = self.edit(mode="simulate",start=65,end=76,revision=first["revision"])
        self.assertEqual(second["display_end"],first["display_end"])
        self.assertEqual(second["simulate_count"],1)
        changed = self.api("points")
        targets = [p["seq"] for p in shortened if 65<=p["t"]<=76]
        self.assertEqual([p["seq"] for p in changed if p.get("simulated")],targets)
        self.assertEqual(second["simulated_samples"],len(targets))
        for seq in (1,31,65,101,180):
            self.assertEqual(self.api("points",after=seq),[p for p in changed if p["seq"]>seq])
        self.assert_view_metadata()
        data = self.api("project-export")
        file = json.loads(data)
        self.assertEqual(file["version"],2)
        self.assertGreater(file["history"][1]["seed"],0)
        self.assertEqual(file["samples"],original["samples"])
        self.assertEqual(file["marks"],original["marks"])
        imported = self.lab.handle("project-import",data)
        self.assertEqual(projects.export_project(self.db,imported),data)
        self.assertEqual(Store(self.db.db).points(imported),changed)
        self.assertEqual(self.db.context(imported)["marks"][0]["t"],self.api("context")["marks"][0]["t"])
        with self.assertRaisesRegex(ValueError,"模拟"):
            self.forecast()
        self.edit("undo")
        self.assertEqual(self.api("points"),shortened)
        self.assertGreater(self.forecast()["hours"],0)
        self.edit("redo")
        self.assertEqual(self.api("points"),changed)
        self.edit("restore")
        self.assertEqual(self.api("points"),original["samples"])
        self.assert_view_metadata()
        self.edit("undo")
        self.assertEqual(self.api("points"),changed)

    def test_mark_created_after_splice_uses_raw_position_and_revision(self):
        self.api("mark",t=50,label="被删场景")
        self.api("mark",t=130,label="保留场景")
        state = self.edit(mode="splice",start=32,end=62)
        marks = self.api("context")["marks"]
        self.assertEqual([m["label"] for m in marks],["保留场景"])
        self.assertLess(marks[0]["t"],130)
        with self.assertRaises(ValueError):
            self.api("mark",t=10,label="过期",revision=0)
        with self.assertRaises(ValueError):
            self.api("mark",t=state["display_end"]+1,label="越界")
        self.api("mark",t=marks[0]["t"],label="同一位置",revision=state["revision"])
        self.assertEqual(len(self.api("context")["marks"]),2)
        self.edit("undo")
        restored = self.api("context")["marks"]
        self.assertEqual(len(restored),3)
        self.assertAlmostEqual(restored[-1]["t"],130)

    def test_simulation_blocks_mixed_forecast_but_undo_restores_it(self):
        baseline = self.forecast()
        self.api("mark",t=10,label="模拟内")
        self.edit(mode="simulate",start=6,end=24)
        self.assertEqual(self.api("context")["marks"][0]["t"],10)
        selected = self.api("report",start=30,end=50)
        self.assertTrue(selected["has_simulated"])
        self.assertFalse(selected["summary"]["has_simulated"])
        self.assertTrue(self.api("report",start=8,end=12)["summary"]["has_simulated"])
        cli = read_session(self.db.db,self.rid,4,32)
        self.assertEqual(cli["summary"],self.api("report",start=4,end=32)["summary"])
        imported = self.lab.handle("project-import",self.api("project-export"))
        self.edit("undo")
        self.assertEqual(self.forecast(),baseline)
        with self.assertRaisesRegex(ValueError,"模拟"):
            self.api("forecast",scenes=[dict(id=self.rid,weight=2),dict(id=imported,weight=1)],
                     voltage=3.8,usable=95)

    def test_hidden_redo_commands_are_verified_and_can_be_replayed_after_import(self):
        self.edit(mode="simulate",start=22,end=27)
        sampled = self.api("points")
        self.edit("undo")
        data = self.api("project-export")
        clone = self.lab.handle("project-import",data)
        self.assertFalse(self.db.meta(clone)["has_simulated"])
        self.lab.handle("edit",dict(id=clone,action="redo"))
        self.assertEqual(self.db.points(clone),sampled)
        before = len(self.db.runs())
        for change in (lambda f:f.update(version=1),
                       lambda f:f["history"][0].update(seed=False),
                       lambda f:f["history"][0].update(seed=2**31),
                       lambda f:f["history"][0].pop("seed"),
                       lambda f:f["history"][0].update(mode="unknown"),
                       lambda f:f["history"][0].update(end=1000),
                       lambda f:f["history"][0].update(start=0,end=180)):
            doc = json.loads(data)
            del doc["sha256"]
            change(doc)
            doc["sha256"] = projects._digest(doc)
            with self.assertRaises(ValueError):
                self.lab.handle("project-import",projects.encode(doc).encode())
        self.assertEqual(len(self.db.runs()),before)
        self.edit(start=22,end=27)
        self.assertEqual(json.loads(self.api("project-export"))["version"],1)

    def test_legacy_gap_coexists_with_edits_and_keeps_original_undo_semantics(self):
        gap = self.edit(start=95,end=100)
        old = self.api("points")
        self.edit(mode="splice",start=30,end=44)
        self.edit(mode="simulate",start=8,end=16)
        self.assert_view_metadata()
        shifted = self.api("project")["exclusions"]
        self.assertEqual(len(shifted),1)
        self.assertLess(shifted[0]["start"],95)
        self.assertTrue(any(p.get("break_before") for p in self.api("points")))
        self.edit("undo")
        restored = self.edit("undo")
        self.assertEqual(restored["exclusions"],gap["exclusions"])
        self.assertEqual(self.api("points"),old)
        self.assert_view_metadata()

    def test_invalid_modes_and_ranges_cannot_advance_revision(self):
        old = self.api("project")
        for mode in (None,"","drop",False,{},[]):
            with self.assertRaises(ValueError):
                self.edit(mode=mode,start=4,end=6)
        for mode in ("splice","simulate"):
            for start,end in ((0,180),(0,181),(3,1),(-1,2),(True,5),(1,float("nan"))):
                with self.subTest(mode=mode,start=start,end=end), self.assertRaises(ValueError):
                    self.edit(mode=mode,start=start,end=end)
        self.assertEqual(self.api("project"),old)
        self.edit(mode="splice",start=10,end=110)
        state = self.api("project")
        with self.assertRaises(ValueError):
            self.edit(mode="simulate",start=140,end=150)
        self.assertEqual(self.api("project"),state)

    def test_sparse_wide_samples_and_undo_branch_cannot_amplify_import_work(self):
        self.edit(mode="simulate",start=11,end=20)
        self.edit("undo")
        hidden = self.api("project-export")
        before = self.api("project")
        for limit in ("MAX_SIM_CELLS","MAX_REPLAY_WORK","MAX_SIM_COLUMNS"):
            with self.subTest(limit=limit), patch.object(projects,limit,10):
                with self.assertRaises(ValueError):
                    self.edit("redo")
                with self.assertRaises(ValueError):
                    self.api("project-export")
                with self.assertRaises(ValueError):
                    self.lab.handle("project-import",hidden)
        doc = json.loads(hidden)
        doc.pop("sha256")
        doc["samples"][0]["cpu_limits_mhz"] = [2000]*1024
        doc["sha256"] = projects._digest(doc)
        with self.assertRaisesRegex(ValueError,"逐核"):
            self.lab.handle("project-import",projects.encode(doc).encode())
        self.assertEqual(self.api("project"),before)
        self.assertEqual(len(self.db.runs()),3)

    def test_replay_work_limit_is_cumulative_and_failed_edit_preserves_redo(self):
        self.edit(mode="simulate",start=10,end=15)
        self.edit(mode="simulate",start=20,end=25)
        self.edit("undo")
        original = self.api("project-export")
        document = json.loads(original)
        width = len(set().union(*(p.keys() for p in document["samples"])))
        single = (width+1)*len(document["samples"])
        with patch.object(projects,"MAX_REPLAY_WORK",single):
            with self.assertRaisesRegex(ValueError,"重放"):
                self.lab.handle("project-import",original)
            with self.assertRaisesRegex(ValueError,"重放"):
                self.edit(mode="simulate",start=22,end=26)
        self.assertEqual(self.api("project-export"),original)
        self.assertTrue(self.api("project")["can_redo"])

    def test_mark_limit_is_enforced_before_export(self):
        self.edit(mode="splice",start=20,end=30)
        with patch.object(projects,"MAX_MARKS",1):
            self.api("mark",t=5,label="第一段")
            with self.assertRaises(ValueError):
                self.api("mark",t=6,label="下一段")
            doc = json.loads(self.api("project-export"))
            self.assertEqual(doc["marks"],[dict(t=5,label="第一段")])


if __name__ == "__main__":
    unittest.main()
