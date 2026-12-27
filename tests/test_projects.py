"""Offline tests for portable projects and persistent, non-destructive cuts."""
import base64
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pulselab import design, extensions, projects
from pulselab.lab import Lab
from pulselab.store import Store
from tools.session_report import read_session

PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADEl"
       "EQVR42mP4//8/AAX+Av4zEpUUAAAAAElFTkSuQmCC")
WEBP = "data:image/webp;base64,UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoBAAEAAUAmJaQAA3AA/vz0AAA="
JPEG = ("data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRo"
        "fHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyM"
        "jIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAA"
        "AAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAA"
        "AD/2gAMAwEAAhEDEQA/AL+AD//Z")
ROI = dict(x=.25, y=.25, w=.5, h=.5)
FRONT = dict(image=JPEG, roi=ROI, hotspot=dict(x=.25, y=.5), max=42, avg=40, manualMax=42,
             manualAvg=None, method="测温点", estimated=True,
             points=[dict(x=.5, y=.75, temp=40), dict(x=.1, y=.1, temp=65)])
DESIGN = dict(model="展示机型", game="游戏名", chip="芯片", net="Wi-Fi",
              device=WEBP, icon=PNG, front=FRONT, back=None)


def thermal_matrix():
    samples = struct.pack("<6f", 9, 41, 41, 10, float("nan"), 38)
    return dict(mode="matrix", image=PNG, estimated=False, calibration=None, method="辐射温度矩阵",
                matrix=dict(width=3, height=2, data=base64.b64encode(samples).decode()),
                max=41, avg=40, hotspot=dict(x=.5,y=.25),
                roi=dict(x=.4,y=0,w=.6,h=1), manualMax=None, manualAvg=None, points=[],
                analysis=dict(valid=3,total=4,coverage=75,gridCount=3,gridAvg=40,warning="含缺测点"))


def thermal_scale():
    calibration = dict(hot=dict(x=0,y=0),cold=dict(x=0,y=1),hotTemp=45,coldTemp=20,
                       masks=[dict(x=.7,y=.2,w=.2,h=.3)])
    return dict(thermal_matrix(),mode="scale",estimated=True,matrix=None,calibration=calibration)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.lab = Lab(home, home, discover=False)
        self.store = self.lab.store
        self.store.examples()
        self.id = self.store.runs()[0]["id"]

    def api(self, op, **kwargs):
        return self.lab.handle(op, {"id":self.id, **kwargs})

    def edit(self, action, **kwargs):
        return self.api("edit", action=action, **kwargs)

    def test_restore_is_undoable_and_branch_discards_only_redo_journal(self):
        self.edit("exclude", start=3, end=5)
        state = self.edit("exclude", start=5, end=8)
        self.assertEqual(state["exclusions"], [dict(start=3,end=8)])
        self.assertEqual(self.edit("restore")["exclusions"], [])
        self.edit("design", design=DESIGN)
        previous = self.edit("undo")
        self.assertTrue(previous["can_redo"])
        self.assertEqual(previous["exclusions"], state["exclusions"])
        self.assertEqual(previous["design"], DESIGN)
        self.assertEqual(projects.project(Store(self.store.db), self.id), previous)
        self.assertEqual(self.edit("redo")["raw_samples"], 181)
        self.edit("undo")
        branch = self.edit("exclude", start=10, end=10)
        self.assertFalse(branch["can_redo"])
        self.assertEqual(len(branch["exclusions"]),2)
        with self.assertRaises(ValueError):
            self.edit("redo")
        self.assertEqual(self.api("project"), branch)

    def test_mark_visibility_cli_and_forecast_track_same_effective_segments(self):
        self.store.annotate(self.id, 10, "保留标记")
        self.store.annotate(self.id, 30, "暂隐标记")
        def forecast():
            return self.api("forecast", scenes=[dict(id=self.id, weight=1)], voltage=3.8, usable=95)
        baseline = forecast()
        self.edit("exclude", start=30, end=155)
        self.assertEqual(forecast()["scenes"][0]["seconds"], 53)
        self.assertEqual(forecast()["watts"], self.api("report")["summary"]["power_w"])
        cli = read_session(self.store.db, self.id, 10, 160)
        self.assertEqual(cli["summary"], self.api("report", start=10, end=160)["summary"])
        self.assertEqual(cli["marks"], [dict(t=10,label="保留标记")])
        self.assertEqual([p["t"] for p in cli["points"] if p.get("break_before")], [156])
        self.assertNotIn("暂隐标记", self.api("html"))
        self.edit("undo")
        self.assertIn("暂隐标记", self.api("html"))
        self.assertEqual(forecast(),baseline)

    def test_edit_during_report_poll_does_not_mix_two_revisions(self):
        self.store.annotate(self.id, 30, "暂隐标记")
        baseline = self.api("report")
        real_read = projects.read_points
        def concurrent_edit(*args,**kwargs):
            self.edit("exclude", start=29,end=31)
            return real_read(*args,**kwargs)
        with patch.object(projects, "read_points", side_effect=concurrent_edit):
            self.assertEqual(self.api("report"),baseline)
        fresh = self.api("report")
        self.assertEqual(fresh["revision"],baseline["revision"]+1)
        self.assertEqual(fresh["summary"]["samples"],178)
        self.assertEqual(fresh["marks"],[])

    def test_all_demo_files_and_hidden_redo_branch_round_trip(self):
        for run in self.store.runs():
            self.id = run["id"]
            self.edit("exclude", start=9, end=12)
            self.edit("undo")
            self.edit("design", design=DESIGN)
            data = self.api("project-export")
            clone = self.lab.handle("project-import", data)
            self.assertEqual(self.store.meta(clone)["model"], run["model"])
            self.assertEqual(projects.export_project(self.store, clone), data)
            self.assertEqual(projects.project(self.store, clone)["design"], DESIGN)
            self.lab.handle("edit", dict(id=clone,action="redo"))
            self.assertEqual(len(self.store.points(clone)),177)
            self.assertEqual(len(self.api("points")),181)

    def test_live_session_and_completed_non_demo_session(self):
        self.id = self.store.start("运行", "样机", "0123456789abcdef", "org.fixture", 2)
        self.edit("design", design={"game":"程序"})
        for i in range(3):
            self.store.append(self.id,i,dict(t=2*i,seq=i,is_foreground=True, charging=True,
                              power_w=None, battery_c=38.1, cpu_limits_mhz=[1234,None],
                              frame_intervals_ms=[16.6,17.1], custom_sensor=7.2))
        with self.assertRaises(ValueError):
            self.edit("exclude",start=0,end=1)
        with self.assertRaises(ValueError):
            self.api("project-export")
        self.store.finish(self.id)
        other = self.lab.handle("project-import", self.api("project-export"))
        self.assertFalse(self.store.meta(other)["demo"])
        self.assertEqual(self.store.points(other), self.api("points"))

    def test_invalid_edits_leave_revision_and_data_unchanged(self):
        initial = self.api("project")
        for a,b in ((0,180),(-1,5),(7,6),(0,181),(True,3),(1,float("inf")),(1,"2")):
            with self.subTest(start=a,end=b), self.assertRaises(ValueError):
                self.edit("exclude",start=a,end=b)
        for op in ("restore","undo","redo","unknown"):
            with self.assertRaises(ValueError):
                self.edit(op)
        self.assertEqual(initial,self.api("project"))

    def test_recomputed_checksum_does_not_bypass_validation(self):
        data = self.api("project-export")
        poison = [
            lambda f: f["hardware"].update(token="x"),
            lambda f: f["profile"].update(target_fps=-1),
            lambda f: f["samples"][0].update(power_w=1.2345),
            lambda f: f["samples"][1].update(t=0),
            lambda f: f["samples"][1].update(seq=True),
            lambda f: f["samples"][1].update(break_before=True),
            lambda f: f["samples"][1].update(simulated=True),
            lambda f: f["samples"][1].update(splice_before=True),
            lambda f: f["samples"][1].update(frame_intervals_ms=[-1]),
            lambda f: f["design"].update(front=dict(hotspot=dict(x=0,y=.5),roi=ROI)),
            lambda f: f["history"].append(dict(action="exclude",start=0,end=181)),
            lambda f: f["marks"].append(dict(t=12,label="<script>alert()</script>")),
            lambda f: f.update(path="../write"),
            lambda f: f.update(version=2),
            lambda f: f.update(version=projects.VERSION+1),
        ]
        for i,mutate in enumerate(poison):
            f = json.loads(data)
            del f["sha256"]
            mutate(f)
            f["sha256"] = projects._digest(f)
            with self.subTest(case=i), self.assertRaises(ValueError):
                self.lab.handle("project-import", projects.encode(f).encode())
        self.assertEqual(len(self.store.runs()),3)

    def test_invalid_design_and_misleading_temperature_readings(self):
        for bad in (dict(icon=PNG[:-4]), dict(icon="https://example.org/file.png"),
                    dict(device="data:image/svg+xml;base64,PHN2Zy8+"),
                    dict(front=dict(FRONT,avg=44)), dict(front=dict(FRONT,manualMax=32)),
                    dict(front=dict(FRONT,points=[dict(x=.25,y=.25,temp=43)])),
                    dict(back=dict(points=[dict(x=0,y=0,temp=1)]*65)), dict(__proto__={}),
                    dict(game={"text":"x"}), dict(chip="data:text/html,123")):
            with self.assertRaises(ValueError):
                self.edit("design",design=bad)
        with patch.object(design,"MAX_DESIGN",32), self.assertRaises(ValueError):
            self.edit("design",design=DESIGN)
        self.assertEqual(self.api("project")["revision"],0)

    def test_input_limits_are_symmetric_and_parser_is_strict(self):
        data = self.api("project-export")
        for key in ("MAX_PROJECT","MAX_COMMAS","MAX_POINTS"):
            with patch.object(projects,key,8):
                with self.assertRaises(ValueError):
                    self.api("project-export")
                with self.assertRaises(ValueError):
                    self.lab.handle("project-import",data)
        for bad in (b'{"format":"PulseLabProject",'+data[1:], b"["*3000+b"]"*3000,
                    b'{"a":1e900}', b'{"a":NaN}', b'{"a":' + b'1'*40 + b'}'):
            with self.assertRaises(ValueError):
                self.lab.handle("project-import",bad)

    def test_old_database_without_projects_remains_readable(self):
        with self.store.open() as db:
            db.execute("DROP TABLE projects")
        self.assertEqual(len(read_session(self.store.db,self.id)["points"]),181)
        migrated = Store(self.store.db)
        self.assertEqual(projects.project(migrated,self.id)["revision"],0)
        self.assertEqual(len(migrated.runs()),3)

    def test_empty_demo_and_new_design_fields_do_not_create_readings(self):
        self.id = self.store.start("旧图", "参考设备", "demo-image", "", 1, demo=True)
        self.store.finish(self.id)
        design = dict(title="旧图摘要", style="light", scale="2", layout="landscape",
                      showMarks="false", color="#00bb55", front=thermal_matrix(), back=thermal_scale())
        self.edit("design", design=design)
        data = self.api("project-export")
        clone = self.lab.handle("project-import",data)
        self.assertEqual(projects.project(self.store,clone)["design"], design)
        self.assertEqual(projects.export_project(self.store,clone),data)
        self.assertEqual(self.store.points(clone),[])
        self.assertEqual(self.store.meta(clone)["samples"],0)
        self.assertIsNone(self.store.meta(clone)["power_w"])
        with self.assertRaises(ValueError):
            projects.edit(self.store,clone,dict(action="exclude",start=0,end=0))

    def test_matrix_must_agree_with_roi_first_maximum_grid_and_coverage(self):
        good = thermal_matrix()
        projects.validate_design(dict(front=good))
        bad = [dict(good,hotspot=dict(x=5/6,y=.25)), dict(good,avg=39),
               dict(good,manualAvg=40), dict(good,estimated=True), dict(good,mode="unknown"),
               dict(good,analysis=dict(good["analysis"],gridAvg=39)),
               dict(good,analysis=dict(good["analysis"],gridCount=2)),
               dict(good,analysis=dict(good["analysis"],coverage=74)),
               dict(good,analysis=dict(good["analysis"],valid=True)),
               dict(good,matrix=dict(good["matrix"],width=True)),
               dict(good,matrix=dict(good["matrix"],width=1024,height=1024)),
               dict(good,matrix=dict(good["matrix"],data="#"*32))]
        for temp in (float("inf"),-300,1201):
            data = base64.b64encode(struct.pack("<6f",temp,41,41,10,float("nan"),38)).decode()
            bad.append(dict(good,matrix=dict(good["matrix"],data=data)))
        for i,side in enumerate(bad):
            with self.subTest(i=i), self.assertRaises(ValueError):
                projects.validate_design(dict(front=side))

    def test_landscape_and_portrait_matrix_grid_uses_nearest_cell(self):
        for width,height in ((14,10),(10,14)):
            # 2 x 2 pixels per slot. Equidistant values use the first row-major point.
            values = [float(i) for i in range(width*height)]
            grid = [y*width+x for y in range(0,height,2) for x in range(0,width,2)]
            raw = struct.pack("<140f",*values)
            side = dict(thermal_matrix(), max=139, avg=69.5,
                        hotspot=dict(x=1-.5/width,y=1-.5/height),
                        roi=dict(x=0,y=0,w=1,h=1),
                        matrix=dict(width=width,height=height,data=base64.b64encode(raw).decode()),
                        analysis=dict(valid=140,total=140,coverage=100,gridCount=35,
                                      gridAvg=sum(grid)/len(grid),warning=""))
            projects.validate_design(dict(front=side))
            side["analysis"]["gridAvg"] = 69.5
            with self.assertRaises(ValueError):
                projects.validate_design(dict(front=side))

    def test_scale_masks_and_calibration_cannot_override_original_values(self):
        good = thermal_scale()
        projects.validate_design(dict(back=good))
        c = good["calibration"]
        for bad in (dict(c,hotTemp=20),dict(c,cold=c["hot"]),dict(c,hotTemp=40),
                    dict(c,masks=[ROI]),dict(c,masks=c["masks"]*9),dict(c,masks=[dict(ROI,h=2)])):
            with self.assertRaises(ValueError):
                projects.validate_design(dict(back=dict(good,calibration=bad)))
        with self.assertRaises(ValueError):
            projects.validate_design(dict(front=dict(FRONT,avg=39)))

    def test_invalid_state_hardware_arrays_and_reserved_keys_are_rejected(self):
        for key in ("break_before","cpu_limits_mhz","current_source","prototype","constructor",
                    "tostring","valueof","serial","alerts","app_mem_cached","simulated",
                    "splice_before","has_simulated","simulate_count","splice_count","display_end"):
            self.assertFalse(extensions.valid_key(key))
        data = self.api("project-export")
        for field,value in (("cpu_cores_mhz",42),("cpu_limits_mhz",["x"]),
                            ("warnings","alert"),("alerts",[dict(name="HTML")]),
                            ("charging",1),("sensor_stale",{}),("current_source",4),("uid",10001)):
            f = json.loads(data)
            del f["sha256"]
            f["samples"][0][field] = value
            f["sha256"] = projects._digest(f)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.lab.handle("project-import",projects.encode(f).encode())
        for hw in (dict(model=["phone"]),dict(cores=True),dict(api="<b>x</b>"),dict(ram_gb={})):
            f = json.loads(data)
            del f["sha256"]
            f["hardware"] = hw
            f["sha256"] = projects._digest(f)
            with self.assertRaises(ValueError):
                self.lab.handle("project-import",projects.encode(f).encode())


if __name__ == "__main__":
    unittest.main()
