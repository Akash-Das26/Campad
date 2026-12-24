import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campad
import analyse_live


class Synth:
    """Builds a synthetic live log with known events."""

    def __init__(self):
        self.frames = []

    def hand(self, tx=0.0, ty=0.0):
        return [(0.5 + tx + 0.001 * i, 0.5 + ty + 0.002 * i) for i in range(21)]

    def add(self, t, count, click=False, contacts=None, pinch=0.5, tx=0.0, ty=0.0,
            flags=(True, False, False, False), n_hands=1, hand_i=0,
            hand_label="Right", hand_score=0.9):
        lm = self.hand(tx, ty)
        lmw = [(float(i) * 0.01, 0.02, 0.03) for i in range(21)]
        self.frames.append((t, lm, lmw, list(flags), [10.0, 10.0, 80.0, 80.0],
                            pinch, 1.5, count, click, contacts or [],
                            n_hands, hand_i, hand_label, hand_score))

    def build(self, path, old_format=False):
        log = campad.LiveLogger(path, flush_s=1e9)
        for f in self.frames:
            if old_format:
                log.add(*f[:10])
            else:
                log.add(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8],
                        f[9], n_hands=f[10], hand_i=f[11], hand_label=f[12],
                        hand_score=f[13])
        ok, info = log.close(ok=True)
        assert ok, info


def build_log(path):
    s = Synth()
    t = 0.0
    dt = 1.0 / 30.0

    def step(n=1):
        nonlocal t
        t += dt * n
        return t

    # 1) 2-finger scroll to the right (36 frames, contacts 0.1 mm/frame each)
    for k in range(36):
        x = 1000.0 + 2.0 * k           # pad units (20 units per mm)
        s.add(step(), 2, contacts=[(x, 400.0), (x, 700.0)], tx=0.002 * k)
    s.add(step(), 0)
    # 2) pointer at rest, jitter 0.1 mm per frame (30 frames, n=1)
    for k in range(30):
        s.add(step(), 1, contacts=[(500.0 + (2.0 if k % 2 else 0.0), 300.0)])
    s.add(step(), 0)
    # 3) short 2-finger run (3 frames = 67 ms, no movement)
    for k in range(3):
        s.add(step(), 2, contacts=[(900.0, 400.0), (1100.0, 400.0)])
    s.add(step(), 0)
    # 4) 3-finger swipe to the left (30 frames), after a 300 ms gap
    t += 0.3
    for k in range(30):
        x = 1200.0 - 4.0 * k           # 0.2 mm/frame left
        s.add(step(), 3, contacts=[(x, 400.0), (x, 600.0), (x, 800.0)],
              tx=-0.004 * k, flags=(True, True, True, False))
    s.add(step(), 0)
    # 5) press with no preceding pinch: pinch 0.5, click on after 5 frames
    for k in range(20):
        s.add(step(), 1, click=(k >= 5), contacts=[(400.0, 400.0)], pinch=0.5)
    s.add(step(), 0)
    s.add(step(), 0, click=False)
    s.build(path)
    return t


class TestAnalyseLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.tmp.name, "live_synth.npz")
        cls.end_t = build_log(cls.path)
        cls.data = analyse_live.load(cls.path)
        cls.res = analyse_live.analyse(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_log_metadata_has_constants(self):
        self.assertIn("constants", self.data)
        cst = self.data["constants"]
        self.assertEqual(cst["ANGLE_ON"], campad.ANGLE_ON)
        self.assertEqual(cst["PINCH_ON"], campad.PINCH_ON)
        self.assertTrue(cst["INDEX_REQUIRED_TOUCHDOWN"])
        self.assertEqual(cst["ROI"], list(campad.ROI))

    def test_contact_runs(self):
        runs = self.res["runs"]
        self.assertEqual(len(runs), 5)
        r_scroll, r_rest, r_short, r_swipe, r_press = runs
        # 1: scroll right, 2 contacts, ~1.17 s
        self.assertEqual(r_scroll["counts"], [2])
        self.assertEqual(r_scroll["cls"], "scroll")
        self.assertEqual(r_scroll["dir300"], "right")
        self.assertGreater(r_scroll["dist"], 3.0)
        self.assertAlmostEqual(r_scroll["dur"], 35 * (1 / 30.0), places=2)
        self.assertEqual(r_scroll["presses"], 0)
        # 2: rest pointer
        self.assertEqual(r_rest["counts"], [1])
        self.assertLess(r_rest["dist"], 0.2)          # jitter only, no travel
        # 3: short run
        self.assertEqual(r_short["counts"], [2])
        self.assertLess(r_short["dur"], 0.25)
        # 4: 3-finger swipe left
        self.assertEqual(r_swipe["counts"], [3])
        self.assertEqual(r_swipe["swipe"], "left")
        self.assertEqual(r_swipe["swipe"], "left")
        self.assertGreater(abs(r_swipe["dx"]), 5.0)
        # 5: press and release
        self.assertEqual(r_press["presses"], 1)
        self.assertEqual(r_press["releases"], 0)
        ch = r_press["changes"]
        self.assertEqual(len(ch), 1)

    def test_short_runs_and_press_without_pinch(self):
        self.assertEqual(len(self.res["short"]), 1)
        self.assertAlmostEqual(self.res["short"][0]["dur"], 2 / 30.0, places=3)
        self.assertEqual(len(self.res["press_no_pinch"]), 1)
        self.assertAlmostEqual(self.res["press_no_pinch"][0]["min_pinch"], 0.5)

    def test_fps_and_gaps(self):
        f = self.res["fps"]
        self.assertEqual(f["frames"], len(self.data["ts"]))
        self.assertGreater(f["mean_fps"], 27.0)       # includes the 300 ms gap
        self.assertLess(f["mean_fps"], 29.0)
        self.assertAlmostEqual(f["gap_p50"], 33.3, delta=0.5)
        self.assertAlmostEqual(1000.0 / f["gap_p50"], 30.0, delta=0.5)
        self.assertGreater(f["gap_max"], 280.0)       # the 300 ms gap
        self.assertEqual(f["gaps_gt250"], 1)
        self.assertEqual(f["gaps_gt100"], 1)

    def test_rest_jitter(self):
        j = self.res["jitter"]
        self.assertGreaterEqual(j["n"], 25)
        self.assertAlmostEqual(j["p50"], 0.1, delta=0.01)   # 2 pad units = 0.1 mm
        self.assertAlmostEqual(j["p95"], 0.1, delta=0.01)

    def test_timeline_and_report(self):
        kinds = [e[1] for e in self.res["timeline"]]
        self.assertIn("count", kinds)
        self.assertIn("press", kinds)
        self.assertIn("short run", kinds)
        self.assertIn("press without pinch", kinds)
        text = analyse_live.report(self.path, self.data, self.res)
        for part in ("(a) contact runs", "(b) runs shorter than 250 ms", "(c) frame gaps",
                     "(d) pointer jitter", "(e) timeline", "(h) hand identity", "constants:"):
            self.assertIn(part, text)
        self.assertIn("scroll", text)
        self.assertIn("left", text)
        self.assertIn("frames with 2 hands: 0", text)
        self.assertIn("chosen-hand index switches between consecutive detected frames: 0", text)

    def test_hypr_fixture_formats_and_workspace_switch_dedup(self):
        lines = [
            "1797496993.643 activewindow>>kitty,antigravityide",
            "1797496993.643 activewindowv2>>62aaaedce4c0",
            "1797496993.643 workspace>>7",
            "1797496993.643 workspacev2>>7,7",
            "1797496994.665 activewindow>>antigravity-ide,Campad - Antigravity IDE",
            "1797496994.665 activewindowv2>>62aaaee13a80",
            "1797496994.665 workspace>>9",
            "1797496994.665 workspacev2>>9,9",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "hypr_fixture.log")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            ev = analyse_live.load_hypr_events(path)
        self.assertEqual(len(ev), 8)
        self.assertIn("activewindow>>antigravity-ide,Campad - Antigravity IDE",
                      [e for _, e in ev])
        self.assertIn("activewindowv2>>62aaaee13a80", [e for _, e in ev])
        self.assertIn("workspacev2>>9,9", [e for _, e in ev])
        ws = analyse_live.workspace_switches(ev)
        self.assertEqual(len(ws), 2)
        self.assertTrue(all(e.startswith("workspacev2>>") for _, e in ws))
        # A lone workspace>> line is used when there is no v2 pair.
        lone = analyse_live.workspace_switches([
            (1.0, "workspace>>3"),
            (2.0, "workspace>>4"),
            (2.02, "workspacev2>>4,4"),
        ])
        self.assertEqual([e for _, e in lone], ["workspace>>3", "workspacev2>>4,4"])

    def test_hand_identity_switches_and_jump_coincidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_switch.npz")
            s = Synth()
            t = 0.0
            dt = 1.0 / 30.0
            for _ in range(10):
                t += dt
                s.add(t, 0, n_hands=1, hand_i=0, hand_label="Right")
            for _ in range(10):
                t += dt
                # jump the hand centre > 0.25 ROI and switch chosen hand
                s.add(t, 0, tx=0.3, n_hands=2, hand_i=1, hand_label="Left")
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
        hid = res["hand_identity"]
        self.assertEqual(hid["frames_two"], 10)
        self.assertEqual(len(hid["switches"]), 1)
        self.assertEqual(len(hid["label_switches"]), 1)
        self.assertEqual(len(hid["jumps"]), 1)
        self.assertEqual(len(hid["switch_jumps"]), 1)
        self.assertEqual(hid["con_switch_jumps"], 1)
        text = analyse_live.report("live_switch.npz", data, res)
        self.assertIn("chosen-hand index switches between consecutive detected frames: 1", text)
        self.assertIn("with a chosen-hand index switch: 1 (gap 0, consecutive 1)", text)

    def test_old_log_without_hand_identity_fields_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_old.npz")
            s = Synth()
            for k in range(5):
                s.add(0.1 + 0.03 * k, 0)
            s.build(path)
            # Drop the new fields to model an old log file.
            with np.load(path, allow_pickle=False) as d:
                old = {k: d[k] for k in d.files
                       if k not in ("n_hands", "hand_i", "hand_label", "hand_score",
                                    "hand_centres", "raw_lm", "raw_accepted")}
            np.savez(path, **old)
            data = analyse_live.load(path)
            self.assertNotIn("hand_i", data)
            self.assertNotIn("raw_lm", data)
            self.assertNotIn("raw_accepted", data)
            res = analyse_live.analyse(data)
            self.assertIsNone(res["hand_identity"])
            text = analyse_live.report(path, data, res)
            self.assertIn("not stored in this log (old log format)", text)

    def test_cli(self):
        out = subprocess.run([sys.executable, os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "analyse_live.py"), self.path],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("contact runs:", out.stdout)
        self.assertIn("press without pinch", out.stdout)

    def test_hypr_events_alignment_and_cli(self):
        runs = [r for r in self.res["runs"] if r["n_first"] >= 3]
        self.assertEqual(len(runs), 1)
        started = float(self.data["started"])
        w0 = started + runs[0]["start"]
        with tempfile.TemporaryDirectory() as tmp:
            hpath = os.path.join(tmp, "hypr_test.log")
            with open(hpath, "w", encoding="utf-8") as fh:
                fh.write("%.3f workspace>>1\n" % (w0 - 1.0))       # before: excluded
                fh.write("%.3f workspace>>2\n" % (w0 + 0.2))       # inside 2 s
                fh.write("%.3f activewindow>>foo,bar\n" % (w0 + 1.9))
                fh.write("%.3f openlayer>>x\n" % (w0 + 2.5))      # outside 2 s
            ev = analyse_live.load_hypr_events(hpath)
            self.assertEqual(len(ev), 4)
            hy = analyse_live.hypr_align(self.data, self.res, ev)
            self.assertEqual(len(hy["rows"]), 1)
            near = [e for _, e in hy["rows"][0]["events"]]
            self.assertEqual(near, ["workspace>>2", "activewindow>>foo,bar"])
            text = analyse_live.report_hypr(self.data, self.res, hy, hpath)
            self.assertIn("(f) Hyprland events within 2.0 s", text)
            self.assertIn("clock alignment", text)
            self.assertIn("+0.200 s  workspace>>2", text)
            out = subprocess.run([sys.executable, os.path.join(os.path.dirname(
                os.path.abspath(__file__)), "analyse_live.py"), self.path,
                "--hypr-events", hpath], capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("(f) Hyprland events within 2.0 s", out.stdout)
            self.assertIn("workspace>>2", out.stdout)

    def test_source_has_no_replay_or_device_calls(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "analyse_live.py")) as fh:
            src = fh.read()
        tree = ast.parse(src)
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                names.add(node.attr)
            if isinstance(node, ast.Name):
                names.add(node.id)
        for bad in ("VirtualTouchpad", "uinput", "VideoCapture", "imshow"):
            self.assertNotIn(bad, names)
        self.assertNotIn("xdotool", src)
        self.assertNotIn("ydotool", src)
        # The only subprocess call is the read-only `hyprctl monitors` query.
        self.assertNotIn("dispatch", src)
        self.assertNotIn("setcursor", src)
        self.assertNotIn("keyword", src)

    def test_monitor_size_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "fake_hyprctl.py")
            argv_log = os.path.join(tmp, "argv.txt")
            with open(fake, "w", encoding="utf-8") as fh:
                fh.write("#!/usr/bin/env python3\nimport os, sys\n"
                         "open(os.environ['FAKE_ARGV'], 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                         "print('Monitor eDP-1: 1920x1080@60.00 at 0x0')\n")
            os.chmod(fake, 0o755)
            old = os.environ.get("FAKE_ARGV")
            os.environ["FAKE_ARGV"] = argv_log
            try:
                self.assertEqual(analyse_live.monitor_size(fake), (1920, 1080))
            finally:
                if old is None:
                    os.environ.pop("FAKE_ARGV", None)
                else:
                    os.environ["FAKE_ARGV"] = old
            with open(argv_log, encoding="utf-8") as fh:
                self.assertEqual(fh.read().splitlines(), ["monitors"])

    def test_cursor_stats(self):
        cursor = [(0.0, 100.0, 200.0), (0.05, 102.0, 200.0),
                  (0.10, 104.0, 201.0), (0.15, 104.0, 201.0)]
        st = analyse_live.cursor_stats(cursor, 0.0, 0.0, 0.2, (1920, 1080))
        self.assertEqual(st["n"], 4)
        self.assertEqual(st["dx"], 4.0)
        self.assertEqual(st["dy"], 1.0)
        self.assertAlmostEqual(st["range_pct_w"], 100.0 * 4 / 1920)
        self.assertAlmostEqual(st["range_pct_h"], 100.0 * 1 / 1080)
        self.assertAlmostEqual(st["jitter_p50"], 2.0, delta=0.1)

    def _build_marks_log(self, path):
        s = Synth()
        dt = 1.0 / 30.0
        t = 0.0
        for _ in range(5):
            t += dt
            s.add(t, 0)
        t += dt
        s.add(t, 1, contacts=[(1000.0, 400.0)])           # touch-down
        t += dt
        s.add(t, 1, click=True, contacts=[(1000.0, 400.0)])   # press
        t += dt
        s.add(t, 0, click=True)                           # lift
        t += dt
        s.add(t, 0, click=False)                          # release
        t += dt
        s.add(t, 0, n_hands=1, hand_i=-1)                 # rejected frame
        t += dt
        s.add(t, 0, hand_i=0)
        t += dt
        s.add(t, 0, hand_i=1)                             # hand switch
        s.build(path)
        return t

    def test_marks_timeline_ranking_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_marks.npz")
            end_t = self._build_marks_log(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            mark = started + end_t + 0.01
            cursor = [(mark - 0.10, 0.0, 0.0), (mark - 0.05, 200.0, 0.0)]
            an = analyse_live.marks_timeline(data, [mark], cursor=cursor)
            kinds = [k for _, k, _ in an["items"][0]["items"]]
            for want in ("touch-down", "press", "lift", "release",
                         "rejected-frames", "hand-switch", "outlier-cursor-step"):
                self.assertIn(want, kinds)
            ranking = {k: v for k, v in an["ranking"]}
            self.assertEqual(ranking["press"][0], 1)
            self.assertEqual(ranking["outlier-cursor-step"][1], 1)
            text = analyse_live.report_marks(data, res, [mark], cursor=cursor,
                                              path="marks_x.txt")
            self.assertIn("(m) marks from marks_x.txt: n = 1", text)
            self.assertIn("n = 1 is small", text)
            self.assertIn("outlier-cursor-step", text)
            self.assertIn("event types that precede marks", text)
            # No cursor given: outlier steps are not checked.
            text2 = analyse_live.report_marks(data, res, [mark], cursor=None)
            self.assertIn("cursor not given", text2)
            # A mark outside the log window is flagged and has no events.
            text3 = analyse_live.report_marks(data, res,
                                              [started + end_t + 100.0])
            self.assertIn("OUTSIDE LOG WINDOW", text3)

    def test_tasks_cues_scoring_and_t3_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_tasks.npz")
            s = Synth()
            contact_k = {1, 2, 3, 6, 7, 16, 17}
            click_k = {1, 3, 6, 16}
            for k in range(20):
                t = 0.1 * k
                n_c = 1 if k in contact_k else 0
                s.add(t, n_c, click=(k in click_k),
                      contacts=([(400.0, 400.0)] if n_c else []))
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            cues = [
                dict(cue_id=1, type="T1 CLICK", text="t1", start=started + 0.0,
                     end=started + 0.4, expect={}, phases=[],
                     answer=dict(question="q", asked_at=started + 0.4,
                                 answered_at=started + 0.5, timeout=60.0,
                                 text="5", n=5, status="answered")),
                dict(cue_id=2, type="T2 NO-CLICK", text="t2", start=started + 0.5,
                     end=started + 0.9, expect={}, phases=[]),
                dict(cue_id=3, type="T3 NATURAL", text="t3", start=started + 1.0,
                     end=started + 1.4, expect={}, phases=[]),
                dict(cue_id=4, type="T4 REST", text="t4", start=started + 1.5,
                     end=started + 1.9, expect={}, phases=[]),
            ]
            cues_data = dict(script_version=3, started=started, partial=False, cues=cues)
            sc = analyse_live.score_cues(data, res, cues_data)
            rows = {r["type"]: r for r in sc["rows"]}
            self.assertEqual(len(rows["T1 CLICK"]["presses"]), 2)
            self.assertEqual(rows["T1 CLICK"]["n_answer"], 5)
            self.assertEqual(rows["T1 CLICK"]["presses_minus_n"], -3)
            self.assertEqual(len(rows["T2 NO-CLICK"]["presses"]), 1)
            self.assertEqual(rows["T4 REST"]["touchdowns"], 1)
            self.assertIsNotNone(rows["T4 REST"]["pct_detected"])
            cp = os.path.join(tmp, "cues_tasks.json")
            with open(cp, "w", encoding="utf-8") as fh:
                json.dump(cues_data, fh)
            mp = os.path.join(tmp, "marks_x.txt")
            with open(mp, "w", encoding="utf-8") as fh:
                fh.write("%.3f\n%.3f\n" % (started + 0.3, started + 1.2))
            out = subprocess.run([sys.executable, os.path.join(os.path.dirname(
                os.path.abspath(__file__)), "analyse_live.py"), path,
                "--cues", cp, "--marks", mp], capture_output=True, text=True,
                timeout=180)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("N (typed)=5 presses-N=-3", out.stdout)
            self.assertIn("T2 NO-CLICK", out.stdout)
            self.assertIn("block duration=", out.stdout)
            self.assertIn("1 of 2 marks are in T3", out.stdout)
            self.assertIn("(m) marks from", out.stdout)

    def test_tasks_t5_double_click_scoring(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_t5.npz")
            s = Synth()
            press_frames = {60, 65, 90, 95}
            for k in range(120):
                t = 0.1 * k
                s.add(t, 1 if k in press_frames else 0,
                      click=(k in press_frames),
                      contacts=([(400.0, 400.0)] if k in press_frames else []),
                      pinch=(0.20 if k in press_frames else 0.5),
                      flags=(False, False, False, False))
            s.build(path)
            data = analyse_live.load(path)
            res = analyse_live.analyse(data)
            started = float(data["started"])
            cues = [
                dict(cue_id=1, type="T1 CLICK", text="t1", start=started + 0.0,
                     end=started + 1.0, expect={}, phases=[],
                     answer=dict(question="q", asked_at=started + 1.0,
                                 answered_at=started + 1.1, timeout=60.0,
                                 text="2", n=2, status="answered")),
                dict(cue_id=2, type="T2 NO-CLICK", text="t2", start=started + 1.0,
                     end=started + 2.0, expect={}, phases=[]),
                dict(cue_id=3, type="T3 NATURAL", text="t3", start=started + 2.0,
                     end=started + 3.0, expect={}, phases=[]),
                dict(cue_id=4, type="T4 REST", text="t4", start=started + 3.0,
                     end=started + 4.0, expect={}, phases=[]),
                dict(cue_id=5, type="T5 DOUBLE-CLICK", text="t5",
                     start=started + 4.0, end=started + 14.0, expect={},
                     phases=[dict(text="GET READY", duration=1.0,
                                  start=started + 4.0, end=started + 5.0),
                             dict(text="DOUBLE-CLICK", duration=60.0,
                                  start=started + 5.0, end=started + 14.0)],
                     answer=dict(question="How many double-clicks did you make?",
                                 asked_at=started + 14.0,
                                 answered_at=started + 15.0, timeout=60.0,
                                 text="2", n=2, status="answered")),
            ]
            cues_data = dict(script_version=4, started=started, partial=False,
                             cues=cues)
            n = len(data["ts"])
            latch = np.full(n, -1, dtype=int)
            for p in press_frames:
                latch[p] = p
            fake_rep = dict(valid=True, latch=latch, m_clk=0, m_flg=0,
                            m_cnt=0, cap=2)
            with mock.patch.object(analyse_live, "replay_latch_frames",
                                   return_value=fake_rep):
                sc = analyse_live.score_cues(data, res, cues_data)
            rows = {r["type"]: r for r in sc["rows"]}
            t5 = rows["T5 DOUBLE-CLICK"]
            self.assertEqual(len(t5["presses"]), 4)
            self.assertEqual(t5["n_answer"], 2)
            self.assertEqual(t5["intended_presses"], 4)
            self.assertEqual(t5["extra_presses"], 0)
            self.assertEqual(t5["missing_presses"], 0)
            self.assertEqual(len(t5["pairs"]), 2)
            self.assertEqual(len(t5["trigger_ratios"]), 4)
            self.assertTrue(all(abs(x - 0.20) < 1e-4
                                for x in t5["trigger_ratios"]))
            text = analyse_live.report_cues(data, res, sc, "cues.json")
            self.assertIn("N5 (typed, not truth)=2 intended presses=2 x N5=4", text)
            self.assertIn("pairs (press gap < 0.6 s)=2 vs N5=2", text)
            self.assertIn("min pinch trigger ratio: n=4", text)

    def test_marks_empty_file_and_load_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            mp = os.path.join(tmp, "marks_x.txt")
            with open(mp, "w", encoding="utf-8") as fh:
                fh.write("# comment\n\n12.345\n")
            self.assertEqual(analyse_live.load_marks(mp), [12.345])
            with open(mp, "w", encoding="utf-8") as fh:
                fh.write("")
            self.assertEqual(analyse_live.load_marks(mp), [])
            text = analyse_live.report_marks(self.data, self.res, [])
            self.assertIn("no marks in this file", text)

    def test_marks_inside_outside_and_wrong_file_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_marks.npz")
            end_t = self._build_marks_log(path)
            data = analyse_live.load(path)
            started = float(data["started"])
            last_in = started + float(data["ts"][-1]) - 0.001
            marks = [started + 0.10, last_in, started + end_t + 50.0]
            s, e, inside, outside = analyse_live.marks_span(data, marks)
            self.assertEqual((inside, outside), (2, 1))
            self.assertAlmostEqual(s, started)
            self.assertAlmostEqual(e, started + float(data["ts"][-1]))
            text = analyse_live.report_marks(data, data, marks)
            self.assertIn("inside the log's time span", text)
            self.assertIn(": 2; outside: 1", text)
            self.assertNotIn("WARNING: NONE", text)
            wrong = [started - 100.0, started + end_t + 100.0]
            text2 = analyse_live.report_marks(data, data, wrong)
            self.assertIn(": 0; outside: 2", text2)
            self.assertIn("WARNING: NONE of the 2 marks fall inside", text2)
            mp = os.path.join(tmp, "marks_wrong.txt")
            with open(mp, "w", encoding="utf-8") as fh:
                fh.write("%.3f\n" % wrong[0])
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "analyse_live.py")
            out = subprocess.run([sys.executable, script, path, "--marks", mp],
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("WARNING", out.stdout)
            self.assertIn("none of the 1 marks", out.stderr)

    def test_marks_cli_with_synthetic_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_marks.npz")
            end_t = self._build_marks_log(path)
            data = analyse_live.load(path)
            started = float(data["started"])
            mark = started + end_t + 0.01
            mp = os.path.join(tmp, "marks_x.txt")
            with open(mp, "w", encoding="utf-8") as fh:
                fh.write("%.3f\n" % mark)
            cp = os.path.join(tmp, "cursor_x.csv")
            with open(cp, "w", encoding="utf-8") as fh:
                fh.write("wall_time,x,y\n%.3f,0,0\n%.3f,200,0\n"
                         % (mark - 0.10, mark - 0.05))
            out = subprocess.run([sys.executable, os.path.join(os.path.dirname(
                os.path.abspath(__file__)), "analyse_live.py"), path,
                "--marks", mp, "--cursor", cp], capture_output=True, text=True,
                timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("(m) marks", out.stdout)
            self.assertIn("outlier-cursor-step", out.stdout)

    def test_intended_clicks_report_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live_marks.npz")
            self._build_marks_log(path)
            data = analyse_live.load(path)
            self.assertEqual(analyse_live.press_count(data), 1)
            text = analyse_live.report_intended_clicks(data, 3)
            self.assertIn("(i) intended clicks (self-reported): 3", text)
            self.assertIn("presses in log (click false -> true): 1", text)
            self.assertIn("difference (presses - intended): -2", text)
            self.assertIn("no automatic count of unintended presses", text)
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "analyse_live.py")
            out = subprocess.run([sys.executable, script, path,
                                  "--intended-clicks", "3"],
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("(i) intended clicks (self-reported): 3", out.stdout)
            self.assertIn("difference (presses - intended): -2", out.stdout)
            out2 = subprocess.run([sys.executable, script, path,
                                   "--intended-clicks=0"],
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(out2.returncode, 0, out2.stderr)
            self.assertIn("difference (presses - intended): +1", out2.stdout)
            bad = subprocess.run([sys.executable, script, path,
                                  "--intended-clicks", "-1"],
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("non-negative integer", bad.stderr)
            bad2 = subprocess.run([sys.executable, script, path,
                                   "--intended-clicks", "x"],
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(bad2.returncode, 2)
            self.assertIn("non-negative integer", bad2.stderr)

    def test_hypr_log_end_reads_stop_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "hypr.log")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("10.000 workspace>>1\n# stopped 20.500\n")
            self.assertEqual(analyse_live.hypr_log_end(p), 20.5)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("10.000 workspace>>1\n")
            self.assertEqual(analyse_live.hypr_log_end(p), 10.0)


if __name__ == "__main__":
    unittest.main()
