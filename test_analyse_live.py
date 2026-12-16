import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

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
            flags=(True, False, False, False)):
        lm = self.hand(tx, ty)
        lmw = [(float(i) * 0.01, 0.02, 0.03) for i in range(21)]
        self.frames.append((t, lm, lmw, list(flags), [10.0, 10.0, 80.0, 80.0],
                            pinch, 1.5, count, click, contacts or []))

    def build(self, path):
        log = campad.LiveLogger(path, flush_s=1e9)
        for f in self.frames:
            log.add(*f)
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
                     "(d) pointer jitter", "(e) timeline", "constants:"):
            self.assertIn(part, text)
        self.assertIn("scroll", text)
        self.assertIn("left", text)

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
        for bad in ("VirtualTouchpad", "uinput", "VideoCapture", "imshow", "subprocess"):
            self.assertNotIn(bad, names)
        self.assertNotIn("xdotool", src)
        self.assertNotIn("ydotool", src)


if __name__ == "__main__":
    unittest.main()
