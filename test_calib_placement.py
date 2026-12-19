#!/usr/bin/env python3
"""Offline tests for calibrate.py --placement (fake camera and detector)."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import numpy as np

import calibrate
import campad


class FakeCap:
    def __init__(self, raise_after=None):
        self.n = 0
        self.raise_after = raise_after
        self.released = False

    def read(self):
        self.n += 1
        if self.raise_after is not None and self.n >= self.raise_after:
            raise KeyboardInterrupt
        time.sleep(0.001)
        return True, np.zeros((480, 640, 3), np.uint8)

    def release(self):
        self.released = True


class HandDetector:
    def __init__(self, detect=True, outside=False):
        self.detect = detect
        self.outside = outside
        self.closed = False

    def detect_for_video(self, _img, _ms):
        if not self.detect:
            return types.SimpleNamespace(hand_landmarks=[], hand_world_landmarks=[],
                                         handedness=[])
        lm = []
        for i in range(21):
            x = 0.45 + 0.01 * i
            y = 0.40 + 0.01 * i
            if self.outside and i == 1:
                x = 1.20
            lm.append(types.SimpleNamespace(x=x, y=y))
        lmw = [types.SimpleNamespace(x=0.0, y=0.0, z=0.02 * i) for i in range(21)]
        hd = types.SimpleNamespace(category_name="Right", score=0.92)
        return types.SimpleNamespace(hand_landmarks=[lm], hand_world_landmarks=[lmw],
                                     handedness=[[hd]])

    def close(self):
        self.closed = True


class TestPlacementMetrics(unittest.TestCase):
    def _lm(self, cx, cy, wrist_y=0.55):
        return [(cx + 0.002 * (i % 5), (wrist_y if i == 0 else cy + 0.005 * i))
                for i in range(21)]

    def test_metrics_descriptive_numbers(self):
        lm1 = self._lm(0.50, 0.40)
        lm2 = [(x + 0.01, y) for x, y in lm1]          # index tip moves 0.01*640 px
        bottom_lm = [(0.5, 0.8), (1.2, 0.8)] + [(0.5, 0.8)] * 19
        rows = [
            dict(i=0, t=0.0, det=True, lm=lm1, score=0.9, hand="Right"),
            dict(i=0, t=0.1, det=True, lm=lm2, score=0.7, hand="Right"),
            dict(i=0, t=0.2, det=False, lm=None, score=0.0, hand=""),
            dict(i=2, t=0.0, det=True, lm=bottom_lm, score=0.5, hand="Left"),
        ]
        m = {x["key"]: x for x in calibrate.placement_metrics(rows)}
        top = m["top"]
        self.assertEqual((top["n"], top["n_det"]), (3, 2))
        self.assertAlmostEqual(top["det_pct"], 100.0 * 2 / 3)
        self.assertEqual(top["outside"], 0)
        self.assertAlmostEqual(top["wrist_pct"], 100.0)
        self.assertAlmostEqual(top["score_med"], 0.8)
        self.assertAlmostEqual(top["jitter_n"], 1)
        self.assertAlmostEqual(top["jitter_p50"], 0.01 * 640, places=4)
        bottom = m["bottom"]
        self.assertEqual(bottom["outside"], 1)
        self.assertAlmostEqual(bottom["outside_pct"], 100.0)
        self.assertAlmostEqual(bottom["wrist_pct"], 100.0)
        self.assertAlmostEqual(bottom["bbox_med"], 0.0)


class TestPlacementMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._rec = campad.REC_DIR
        campad.REC_DIR = self.tmp.name
        self.addCleanup(lambda: setattr(campad, "REC_DIR", self._rec))
        self._consts = (calibrate.PLACEMENT_GET_READY_S, calibrate.PLACEMENT_REC_S)
        calibrate.PLACEMENT_GET_READY_S = 0.005
        calibrate.PLACEMENT_REC_S = 0.03
        self.addCleanup(lambda: setattr(calibrate, "PLACEMENT_GET_READY_S", self._consts[0]))
        self.addCleanup(lambda: setattr(calibrate, "PLACEMENT_REC_S", self._consts[1]))
        self._saved = {k: getattr(calibrate.cv2, k)
                       for k in ("imshow", "waitKey", "destroyAllWindows")}
        calibrate.cv2.imshow = lambda *a, **k: None
        calibrate.cv2.waitKey = lambda *a, **k: 255
        calibrate.cv2.destroyAllWindows = lambda *a, **k: None
        self.addCleanup(self._restore)

    def _restore(self):
        for k, v in self._saved.items():
            setattr(calibrate.cv2, k, v)

    def _run_main(self, detector, cap=None, argv=None):
        cap = cap or FakeCap()
        out = io.StringIO()
        with mock.patch.object(campad, "ensure_model", lambda: None), \
             mock.patch.object(calibrate, "make_camera", lambda: cap), \
             mock.patch.object(calibrate, "make_landmarker", lambda: detector), \
             mock.patch.object(campad, "VirtualTouchpad",
                               lambda: (_ for _ in ()).throw(AssertionError("uinput!"))), \
             mock.patch.object(sys, "argv",
                               ["calibrate.py", "--placement", "--dry-run"] + (argv or [])), \
             contextlib.redirect_stdout(out):
            calibrate.main()
        return out.getvalue(), cap, detector

    def test_main_hand_detected_saves_complete_npz(self):
        text, cap, det = self._run_main(HandDetector(detect=True))
        self.assertTrue(cap.released)
        self.assertTrue(det.closed)
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement_")]
        self.assertEqual(len(folder), 1)
        npz = os.path.join(self.tmp.name, folder[0], "frames.npz")
        self.assertTrue(os.path.exists(npz))
        with np.load(npz, allow_pickle=False) as d:
            self.assertIn("cell", d.files)
            self.assertEqual(sorted(set(d["cell"].tolist())), list(range(8)))
            self.assertTrue(bool(d["det"].all()))
            self.assertEqual(d["lm"].shape[1:], (21, 2))
            self.assertFalse(bool(d["partial"]))
        self.assertIn("detection: ", text)
        self.assertIn("(100.0%)", text)
        self.assertIn("no snapshots", text)
        self.assertIn("Snapshots are real camera images", text)

    def test_main_no_detection_saves_capped_snapshots_and_sheets(self):
        text, cap, det = self._run_main(HandDetector(detect=False))
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement_")]
        snapdir = os.path.join(self.tmp.name, folder[0], "snapshots")
        self.assertEqual(os.stat(snapdir).st_mode & 0o777, 0o700)
        for i in range(8):
            files = sorted(f for f in os.listdir(snapdir)
                           if f.startswith(f"c{i:02d}_") and f.endswith(".png"))
            self.assertLessEqual(len(files), calibrate.PLACEMENT_MAX_SNAPS)
            self.assertGreaterEqual(len(files), 1)
            if len(files) == calibrate.PLACEMENT_MAX_SNAPS:
                self.assertFalse(any(f.startswith(f"c{i:02d}_13") for f in files))
            self.assertTrue(os.path.exists(os.path.join(snapdir, f"sheet_c{i:02d}.png")))
        with np.load(os.path.join(self.tmp.name, folder[0], "frames.npz"),
                     allow_pickle=False) as d:
            self.assertFalse(bool(d["det"].any()))
            self.assertTrue(np.isnan(d["lm"]).all())
        self.assertIn("sheet 1 (top):", text)

    def test_abort_saves_partial_npz_and_cleans_up(self):
        cap = FakeCap(raise_after=5)
        det = HandDetector(detect=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                calibrate.run_placement(cap, det)
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement_")]
        self.assertEqual(len(folder), 1)
        partial = os.path.join(self.tmp.name, folder[0], "frames_partial.npz")
        self.assertTrue(os.path.exists(partial))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, folder[0], "frames.npz")))
        with np.load(partial, allow_pickle=False) as d:
            self.assertTrue(bool(d["partial"]))
        self.assertIn("partial data saved", str(cm.exception))

    def test_cli_refuses_without_dry_run(self):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calibrate.py")
        out = subprocess.run([sys.executable, script, "--placement"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("add --dry-run", out.stderr)


if __name__ == "__main__":
    unittest.main()
