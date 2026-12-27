"""Offline tests for analyse_live.py --cues on a synthetic log and cues."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyse_live
from test_analyse_live import Synth


def build_trial_log(path):
    s = Synth()
    dt = 1.0 / 30.0
    t = 0.0

    def step(n=1):
        nonlocal t
        t += dt * n
        return t

    # OUT: 0.0-0.5, no contacts
    for _ in range(15):
        s.add(step(), 0)
    # gap 0.5-1.0
    for _ in range(15):
        s.add(step(), 0)
    # ENTER index 1.0-1.5
    for _ in range(15):
        s.add(step(), 1, contacts=[(500.0, 400.0)])
    for _ in range(15):
        s.add(step(), 0)
    # CLICK 2.0-2.5: click on frames 3..10
    for k in range(15):
        s.add(step(), 1, click=(3 <= k <= 10), contacts=[(500.0, 400.0)])
    for _ in range(15):
        s.add(step(), 0)
    # DOUBLE-CLICK 3.0-3.5: on 2..5 and 8..11
    for k in range(15):
        s.add(step(), 1, click=(2 <= k <= 5 or 8 <= k <= 11), contacts=[(500.0, 400.0)])
    for _ in range(15):
        s.add(step(), 0)
    # DRAG 4.0-4.8: press 4.1, release 4.4 (in HOLD 4.3-4.6)
    for k in range(24):
        s.add(step(), 1, click=(3 <= k <= 12), contacts=[(500.0 + 5.0 * k, 400.0)])
    for _ in range(12):
        s.add(step(), 0)
    # SCROLL 5.2-5.8: 2 fingers moving right 2 mm/frame
    for k in range(18):
        x = 1000.0 + 40.0 * k
        s.add(step(), 2, contacts=[(x, 400.0), (x, 700.0)])
    for _ in range(12):
        s.add(step(), 0)
    # SWIPE3 left 6.2-6.8
    for k in range(18):
        x = 1200.0 - 40.0 * k
        s.add(step(), 3, contacts=[(x, 400.0), (x, 600.0), (x, 800.0)],
              flags=(True, True, True, False))
    for _ in range(12):
        s.add(step(), 0)
    # HOLD STILL 7.2-7.8: n=1 jitter 0.1 mm
    for k in range(18):
        s.add(step(), 1, contacts=[(500.0 + (2.0 if k % 2 else 0.0), 400.0)])
    for _ in range(12):
        s.add(step(), 0)
    # gap 8.2-9.0
    for _ in range(24):
        s.add(step(), 0)
    # unintended n=3 run 9.0-9.3 inside second OUT cue
    for k in range(10):
        s.add(step(), 3, contacts=[(500.0, 400.0), (600.0, 400.0), (700.0, 400.0)],
              flags=(True, True, True, False))
    for _ in range(10):
        s.add(step(), 0)
    # stray press 9.6-9.9 outside any CLICK/DOUBLE-CLICK/DRAG cue
    for k in range(10):
        s.add(step(), 1, click=(2 <= k <= 5), contacts=[(500.0, 400.0)])
    for _ in range(10):
        s.add(step(), 0)
    s.build(path)


def make_cues(started):
    def c(cid, ctype, a, b, expect=None, phases=None):
        # small margins keep synthetic frame times away from exact cue boundaries
        return dict(cue_id=cid, type=ctype, text=ctype, start=started + a - 0.02,
                    end=started + b + 0.02, expect=expect or {}, phases=phases or [])
    return dict(started=started, cues=[
        c(1, "OUT", 0.0, 0.5),
        c(2, "ENTER", 1.0, 1.5, {"contacts": 1}),
        c(3, "CLICK", 2.0, 2.5, {"presses": 1, "releases": 1}),
        c(4, "DOUBLE-CLICK", 3.0, 3.5, {"presses": 2, "releases": 2}),
        c(5, "DRAG", 4.0, 4.8, {"presses": 1, "releases": 1, "release_in_hold": True},
          phases=[dict(text="drag", start=started + 4.0 - 0.02, end=started + 4.3 - 0.02),
                  dict(text="HOLD: open pinch", start=started + 4.3 - 0.02, end=started + 4.6 - 0.02),
                  dict(text="lower", start=started + 4.6 - 0.02, end=started + 4.8 + 0.02)]),
        c(6, "SCROLL", 5.2, 5.8, {"contacts": 2, "libinput": "scroll", "direction": "right"}),
        c(7, "SWIPE3", 6.2, 6.8, {"contacts": 3, "swipe": "left", "workspace_event": True}),
        c(8, "HOLD STILL", 7.2, 7.8, {"contacts": 1, "jitter": True}),
        c(9, "OUT", 9.0, 9.3),
    ])


class TestCueScoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.log = os.path.join(cls.tmp.name, "live_trial.npz")
        build_trial_log(cls.log)
        cls.data = analyse_live.load(cls.log)
        cls.res = analyse_live.analyse(cls.data)
        cls.started = float(cls.data["started"])
        cls.cues = make_cues(cls.started)
        cls.hypr = os.path.join(cls.tmp.name, "hypr.log")
        with open(cls.hypr, "w", encoding="utf-8") as fh:
            fh.write("%.3f workspace>>2\n" % (cls.started + 6.5))
        cls.events = analyse_live.load_hypr_events(cls.hypr)
        cls.sc = analyse_live.score_cues(cls.data, cls.res, cls.cues, cls.events)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def row(self, cid):
        return next(r for r in self.sc["rows"] if r["cue_id"] == cid)

    def test_per_cue_scores(self):
        self.assertTrue(self.row(1)["success"])          # OUT clean
        self.assertTrue(self.row(2)["success"])          # ENTER index
        self.assertTrue(self.row(3)["success"])          # CLICK
        self.assertTrue(self.row(4)["success"])          # DOUBLE-CLICK
        self.assertTrue(self.row(4)["released_between"])
        self.assertTrue(self.row(5)["success"])          # DRAG release in HOLD
        self.assertTrue(self.row(5)["release_in_hold"])
        self.assertFalse(self.row(5)["split"])
        self.assertTrue(self.row(6)["success"])          # SCROLL
        self.assertEqual(self.row(6)["fragments"], 1)
        self.assertTrue(self.row(6)["direction_match"])
        self.assertEqual(self.row(6)["intended_max"], 2)
        self.assertEqual(self.row(6)["extra_finger_frames"], 0)
        self.assertIn((0, "Right"), self.row(6)["hand_counts"])
        self.assertTrue(self.row(7)["success"])          # SWIPE3 left + workspace
        self.assertEqual(len(self.row(7)["workspace_events"]), 1)
        self.assertFalse(self.row(7)["missed"])
        self.assertTrue(self.row(8)["success"])          # HOLD STILL
        self.assertGreater(self.row(8)["jitter_n"], 10)
        self.assertAlmostEqual(self.row(8)["jitter_p50"], 0.1, delta=0.02)
        self.assertFalse(self.row(9)["success"])         # OUT with unintended n=3

    def test_global_counts(self):
        self.assertEqual(len(self.sc["stray"]), 1)
        self.assertEqual(len(self.sc["unintended_n3"]), 1)
        self.assertEqual(len(self.sc["extra_swipes"]), 1)
        self.assertGreater(self.sc["nonswipe_s"], 0)
        self.assertAlmostEqual(self.sc["unintended_n3_per_min"],
                               len(self.sc["unintended_n3"]) / (self.sc["nonswipe_s"] / 60.0))
        self.assertIn(1, self.sc["pooled_jitter"])

    def test_workspace_event_required(self):
        sc = analyse_live.score_cues(self.data, self.res, self.cues, [])
        self.assertFalse(next(r for r in sc["rows"] if r["cue_id"] == 7)["success"])

    def test_workspace_pair_counts_one_switch(self):
        t = self.started + 6.5
        ev = [(t, "activewindow>>kitty,title"),
              (t, "activewindowv2>>62aaaedce4c0"),
              (t, "workspace>>2"),
              (t, "workspacev2>>2,2")]
        sc = analyse_live.score_cues(self.data, self.res, self.cues, ev)
        row = next(r for r in sc["rows"] if r["cue_id"] == 7)
        self.assertEqual(len(row["workspace_events"]), 1)
        self.assertEqual(row["workspace_events"][0][1], "workspacev2>>2,2")
        self.assertTrue(row["success"])

    def test_workspace_from_to_direction(self):
        t = self.started + 6.5
        ev = [(t, "workspacev2>>2,2"), (t + 0.2, "workspacev2>>3,3")]
        sc = analyse_live.score_cues(self.data, self.res, self.cues, ev,
                                     hypr_start_ws=1)
        row = next(r for r in sc["rows"] if r["cue_id"] == 7)
        self.assertEqual(len(row["workspace_transitions"]), 2)
        self.assertEqual([(x["frm"], x["to"]) for x in row["workspace_transitions"]],
                         [(1, 2), (2, 3)])
        text = analyse_live.report_cues(self.data, self.res, sc, "cues.json", self.hypr)
        self.assertIn("[workspace 1 -> 2]", text)
        self.assertIn("[workspace 2 -> 3]", text)

    def test_fragmentation_and_hand_report(self):
        self.assertIn("SCROLL", self.sc["fragmentation"])
        self.assertEqual(self.sc["fragmentation"]["SCROLL"]["n"], 1)
        text = analyse_live.report_cues(self.data, self.res, self.sc, "cues.json", self.hypr)
        self.assertIn("fragmentation", text)
        self.assertIn("extra-finger frames", text)
        self.assertIn("hand: index 0 Right", text)

    def test_report_and_cli(self):
        text = analyse_live.report_cues(self.data, self.res, self.sc, "cues.json", self.hypr)
        for part in ("(g) scripted cues", "clock alignment", "stray presses", "unintended n>=3",
                     "HOLD STILL pooled", "SWIPE3", "workspace_events=1",
                     "fragmentation", "hand: index 0 Right"):
            self.assertIn(part, text)
        cpath = os.path.join(self.tmp.name, "cues.json")
        with open(cpath, "w", encoding="utf-8") as fh:
            json.dump(self.cues, fh)
        out = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "tools", "analyse_live.py"), self.log,
            "--cues", cpath, "--hypr-events", self.hypr],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("(g) scripted cues", out.stdout)
        self.assertIn("workspace>>2", out.stdout)

    def test_net_direction_scoring(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_net.npz")
            s = Synth()
            dt = 1.0 / 30.0
            t = 0.0
            # 3-finger run: first 10 frames left, then 20 frames right.
            for k in range(10):
                t += dt
                x = 1200.0 - 40.0 * k
                s.add(t, 3, contacts=[(x, 400.0), (x, 600.0), (x, 800.0)],
                      flags=(True, True, True, False))
            for k in range(20):
                t += dt
                x = 840.0 + 40.0 * k
                s.add(t, 3, contacts=[(x, 400.0), (x, 600.0), (x, 800.0)],
                      flags=(True, True, True, False))
            for _ in range(10):
                t += dt
                s.add(t, 0)
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            run = [r for r in res["runs"] if r["n_first"] == 3][0]
            self.assertEqual(run["swipe"], "left")
            self.assertEqual(run["net_dir"], "right")
            cues = dict(script_version=2, started=started, cues=[
                dict(cue_id=1, type="SWIPE3", text="SWIPE3 right",
                     start=started + run["start"] - 0.1,
                     end=started + run["end"] + 0.1,
                     expect={"contacts": 3, "swipe": "right", "workspace_event": False},
                     phases=[])])
            sc = analyse_live.score_cues(data, res, cues)
            row = sc["rows"][0]
            self.assertTrue(row["success"])
            self.assertTrue(row["swipe_net"])
            # Original first-300 ms scoring stays available for version 1.
            cues1 = dict(cues, script_version=1)
            sc1 = analyse_live.score_cues(data, res, cues1)
            self.assertFalse(sc1["rows"][0]["success"])
            self.assertFalse(sc1["rows"][0]["swipe_net"])

    def test_workspace_not_evaluable(self):
        row = self.row(7)
        self.assertFalse(row["workspace_evaluable"])
        self.assertIn("ends at", row["workspace_note"])
        self.assertTrue(row["success"])
        # If the log covers the window and has no workspace event, it fails.
        t = self.started + 6.2
        ev = [(t, "activewindow>>kitty,title")]
        sc = analyse_live.score_cues(self.data, self.res, self.cues, ev,
                                     hypr_end=self.started + 9.0)
        row2 = next(r for r in sc["rows"] if r["cue_id"] == 7)
        self.assertTrue(row2["workspace_evaluable"])
        self.assertFalse(row2["success"])

    def test_cursor_stats_in_hold_still(self):
        started = self.started
        cursor = [(started + 0.05 * k, 100.0 + (k % 2), 200.0) for k in range(200)]
        sc = analyse_live.score_cues(self.data, self.res, self.cues, self.events,
                                     cursor=cursor, monitor=(1920, 1080))
        row = next(r for r in sc["rows"] if r["cue_id"] == 8)
        self.assertIsNotNone(row["cursor"])
        self.assertGreater(row["cursor"]["n"], 5)
        text = analyse_live.report_cues(self.data, self.res, sc, "cues.json",
                                        self.hypr, cursor_path="cursor.csv",
                                        monitor=(1920, 1080))
        self.assertIn("cursor jitter", text)

    def test_sweep_and_distractor(self):
        started = self.started
        cues = dict(self.cues)
        cues["cues"] = list(self.cues["cues"]) + [
            dict(cue_id=10, type="SWEEP", text="SWEEP", start=started + 0.0,
                 end=started + 0.5, expect={"contacts": 1}, phases=[]),
            dict(cue_id=11, type="DISTRACTOR", text="DISTRACTOR", start=started + 0.6,
                 end=started + 1.1, expect={"contacts": 1}, phases=[]),
        ]
        cursor = [(started + 0.05 * k, 100.0 + 10.0 * k, 200.0) for k in range(12)]
        sc = analyse_live.score_cues(self.data, self.res, cues, self.events,
                                     cursor=cursor, monitor=(1920, 1080))
        sweep = next(r for r in sc["rows"] if r["cue_id"] == 10)
        dist = next(r for r in sc["rows"] if r["cue_id"] == 11)
        self.assertIsNone(sweep["success"])
        self.assertIsNotNone(sweep["cursor"])
        self.assertIn("range_pct_w", sweep["cursor"])
        self.assertIsNone(dist["success"])
        self.assertIsNotNone(dist["contact_lifts"])
        self.assertIsNotNone(dist["hand_switches"])
        text = analyse_live.report_cues(self.data, self.res, sc, "cues.json",
                                        self.hypr, cursor_path="cursor.csv",
                                        monitor=(1920, 1080))
        self.assertIn("cursor range:", text)
        self.assertIn("distractor:", text)

    def test_n3_metric_status(self):
        self.assertTrue(self.sc["n3_metric_status"].startswith(
            "not applicable (script expects"))
        cues = dict(self.cues)
        cues["cues"] = [c for c in self.cues["cues"] if c["type"] != "SWIPE3"]
        sc = analyse_live.score_cues(self.data, self.res, cues, self.events)
        self.assertEqual(sc["n3_metric_status"], "ok")
        self.assertGreaterEqual(len(sc["whole_script_n3"]), 1)
        self.assertIsNotNone(sc["whole_script_n3_per_min"])
        text = analyse_live.report_cues(self.data, self.res, sc, "cues.json", self.hypr)
        self.assertIn("unintended n>=3 touch-downs across the whole script", text)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_max2.npz")
            s = Synth()
            for k in range(10):
                s.add(0.1 + 0.03 * k, 2, contacts=[(500.0, 400.0), (600.0, 400.0)])
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            sc2 = analyse_live.score_cues(data, res, cues, [])
            self.assertEqual(sc2["n3_metric_status"], "not applicable (log max count 2)")
            self.assertIsNone(sc2["whole_script_n3_per_min"])


    def test_swipe_secondary_metrics_and_lowering(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_swipe_sec.npz")
            s = Synth()
            dt = 1.0 / 30.0
            t = 0.0
            # frame 0 at 60 mm; jump left 3 mm then right 4 mm/frame 4x;
            # slow downward drift 0.05 mm/frame for 20 frames (0.67 s tail).
            pts = [(60.0, 50.0), (57.0, 50.0), (61.0, 50.0), (65.0, 50.0),
                   (69.0, 50.0)]
            for k in range(5):
                t += dt
                x, y = pts[k]
                s.add(t, 3, contacts=[(x * 20.0, y * 20.0),
                                      ((x + 2) * 20.0, y * 20.0),
                                      ((x + 4) * 20.0, y * 20.0)],
                      flags=(True, True, True, False))
            for k in range(1, 21):
                t += dt
                y = 50.0 + 0.05 * k
                s.add(t, 3, contacts=[(69.0 * 20.0, y * 20.0),
                                      (71.0 * 20.0, y * 20.0),
                                      (73.0 * 20.0, y * 20.0)],
                      flags=(True, True, True, False))
            for _ in range(3):
                t += dt
                s.add(t, 0)
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            run = [r for r in res["runs"] if r["n_first"] == 3][0]
            self.assertEqual(run["swipe_begin_dir"], "left")
            self.assertEqual(run["peak500_dir"], "right")
            self.assertGreater(run["peak500_mm"], 5.0)
            self.assertGreater(run["lower_frames"], 0)
            self.assertTrue(run["lower_any_n"])
            started = float(data["started"])
            cues = dict(script_version=2, started=started, cues=[
                dict(cue_id=1, type="SWIPE3", text="SWIPE3 right",
                     start=started + run["start"] - 0.05,
                     end=started + run["end"] + 0.05,
                     expect={"contacts": 3, "swipe": "right",
                             "workspace_event": False}, phases=[])])
            sc = analyse_live.score_cues(data, res, cues)
            row = sc["rows"][0]
            self.assertTrue(row["success"])
            self.assertEqual(row["peak500_dir"], "right")
            self.assertEqual(row["swipe_begin_dir"], "left")
            self.assertGreater(row["lower_frames"], 0)
            self.assertTrue(row["lower_any_n"])
            text = analyse_live.report_cues(data, res, sc, "cues.json")
            self.assertIn("secondary: peak500=right", text)
            self.assertIn("swipe_begin=left", text)
            self.assertIn("lowering_count_ge_n=True", text)

    def test_scroll_v2_net_direction_without_run_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_scroll_cont.npz")
            s = Synth()
            dt = 1.0 / 30.0
            t = 0.0
            for k in range(40):
                t += dt
                x = 60.0 - 2.0 * k
                s.add(t, 2, contacts=[(x * 20.0, 400.0 * 20.0),
                                      (x * 20.0, 600.0 * 20.0)])
            t += dt
            s.add(t, 0)
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            cues = dict(script_version=2, started=started, cues=[
                dict(cue_id=1, type="SCROLL", text="SCROLL left",
                     start=started + 0.6, end=started + 0.9,
                     expect={"contacts": 2, "direction": "left"}, phases=[])])
            sc = analyse_live.score_cues(data, res, cues)
            row = sc["rows"][0]
            self.assertTrue(row["success"])
            self.assertTrue(row["scroll_net"]["dir"] == "left")
            self.assertFalse(row["scroll_old_success"])
            old = analyse_live.score_cues(data, res, dict(cues, script_version=1))
            self.assertFalse(old["rows"][0]["success"])
            text = analyse_live.report_cues(data, res, sc, "cues.json")
            self.assertIn("scroll_net: dir=left", text)

    def test_click_v2_attributed_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_click_attr.npz")
            s = Synth()
            dt = 1.0 / 30.0
            t = 0.0
            for k in range(30):
                t += dt
                s.add(t, 1, click=(5 <= k <= 21),
                      contacts=[(500.0, 400.0)])
            t += dt
            s.add(t, 0)
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            cues = dict(script_version=2, started=started, cues=[
                dict(cue_id=1, type="CLICK", text="CLICK",
                     start=started + 0.08, end=started + 0.22,
                     expect={"presses": 1, "releases": 1}, phases=[]),
                dict(cue_id=2, type="OUT", text="OUT",
                     start=started + 0.33, end=started + 0.45,
                     expect={}, phases=[])])
            sc = analyse_live.score_cues(data, res, cues)
            row = sc["rows"][0]
            self.assertTrue(row["success"])
            self.assertFalse(row["click_old_success"])
            self.assertTrue(row["click_attributed_ok"])
            self.assertEqual(len(row["click_attributed"]), 1)
            self.assertIsNotNone(row["click_attributed"][0][1])
            old = analyse_live.score_cues(data, res, dict(cues, script_version=1))
            self.assertFalse(old["rows"][0]["success"])
            text = analyse_live.report_cues(data, res, sc, "cues.json")
            self.assertIn("click attributed=", text)
            self.assertIn("old_rule_success=False", text)

    def test_window_detection_and_rejection_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_reject.npz")
            s = Synth()
            t = 0.0
            for _ in range(10):
                t += 1.0 / 30.0
                s.add(t, 0, n_hands=1, hand_i=0)
            for _ in range(5):
                t += 1.0 / 30.0
                s.add(t, 0, n_hands=2, hand_i=-1)
            for _ in range(5):
                t += 1.0 / 30.0
                s.add(t, 0, n_hands=0, hand_i=-1)
            for _ in range(5):
                t += 1.0 / 30.0
                s.add(t, 1, contacts=[(500.0, 400.0)])
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            cues = dict(script_version=2, started=started, cues=[
                dict(cue_id=1, type="HOLD STILL", text="HOLD",
                     start=started + 0.0, end=started + 0.85,
                     expect={"contacts": 1}, phases=[])])
            sc = analyse_live.score_cues(data, res, cues)
            row = sc["rows"][0]
            self.assertEqual(row["frames_window"], 25)
            self.assertEqual(row["frames_contact"], 5)
            self.assertEqual(row["frames_rejected_hand"], 5)
            self.assertEqual(row["frames_no_detection"], 5)
            text = analyse_live.report_cues(data, res, sc, "cues.json")
            self.assertIn("window frames: 25 contact=5 no_detection=5 rejected_hand=5", text)
            # Old log: reject count is not stored; no-detection uses det.
            oldp = os.path.join(tmp, "live_old.npz")
            s2 = Synth()
            for k in range(5):
                s2.add(0.03 * (k + 1), 0)
            s2.build(oldp, old_format=True)
            with np.load(oldp, allow_pickle=False) as d:
                old = {k: d[k] for k in d.files
                       if k not in ("n_hands", "hand_i", "hand_label", "hand_score",
                                    "hand_centres")}
            np.savez(oldp, **old)
            oldd = analyse_live.load(oldp)
            oldr = analyse_live.analyse(oldd)
            st = float(oldd["started"])
            oc = dict(script_version=1, started=st, cues=[
                dict(cue_id=1, type="OUT", text="OUT",
                     start=st + 0.01, end=st + 0.2, expect={}, phases=[])])
            os_ = analyse_live.score_cues(oldd, oldr, oc)
            orow = os_["rows"][0]
            self.assertIsNone(orow["frames_rejected_hand"])
            self.assertFalse(orow["rejected_stored"])
            otext = analyse_live.report_cues(oldd, oldr, os_, "cues.json")
            self.assertIn("rejected_hand=not stored", otext)

    def test_load_cues_keeps_script_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            p2 = os.path.join(tmp, "cues_v2.json")
            with open(p2, "w", encoding="utf-8") as fh:
                json.dump({"script_version": 2, "started": 123.0,
                           "cues": [{"cue_id": 1, "type": "OUT"}]}, fh)
            got = analyse_live.load_cues(p2)
            self.assertEqual(got["script_version"], 2)
            self.assertEqual(got["started"], 123.0)
            self.assertEqual(len(got["cues"]), 1)
            p1 = os.path.join(tmp, "cues_v1.json")
            with open(p1, "w", encoding="utf-8") as fh:
                json.dump({"started": 123.0, "cues": []}, fh)
            self.assertEqual(analyse_live.load_cues(p1)["script_version"], 1)

    def test_empty_hold_still_is_not_evaluable(self):
        started = self.started
        cues = dict(script_version=2, started=started, cues=[
            dict(cue_id=1, type="HOLD STILL", text="HOLD",
                 start=started + 0.60, end=started + 0.80,
                 expect={"contacts": 1, "jitter": True}, phases=[]),
            dict(cue_id=2, type="OUT", text="OUT",
                 start=started + 0.98, end=started + 1.00,
                 expect={}, phases=[])])
        sc = analyse_live.score_cues(self.data, self.res, cues)
        row = sc["rows"][0]
        self.assertEqual(row["frames_contact"], 0)
        self.assertTrue(row["not_evaluable"])
        self.assertIsNone(row["success"])
        text = analyse_live.report_cues(self.data, self.res, sc, "cues.json")
        self.assertIn("NOT EVAL", text)
        self.assertIn("not evaluable: no contact frames", text)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_hold.npz")
            s = Synth()
            for k in range(30):
                s.add(0.1 + 0.033 * k, 0)
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            cues2 = dict(script_version=2, started=float(data["started"]),
                         cues=[dict(cue_id=1, type="HOLD STILL", text="HOLD",
                                    start=float(data["started"]) + 0.1,
                                    end=float(data["started"]) + 0.9,
                                    expect={"contacts": 1}, phases=[])])
            sc2 = analyse_live.score_cues(data, res, cues2)
            self.assertIsNone(sc2["rows"][0]["success"])
            self.assertTrue(sc2["rows"][0]["not_evaluable"])


if __name__ == "__main__":
    unittest.main()
