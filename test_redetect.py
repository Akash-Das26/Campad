#!/usr/bin/env python3
"""Offline tests for redetect.py (fake video capture and fake detector)."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

import redetect


class FakeVideoCapture:
    frames = []
    opened = True
    instances = []

    def __init__(self, path):
        self.path = path
        self.i = 0
        self.released = False
        FakeVideoCapture.instances.append(self)

    def isOpened(self):
        return self.opened

    def read(self):
        if self.i >= len(FakeVideoCapture.frames):
            return False, None
        frame = FakeVideoCapture.frames[self.i]
        self.i += 1
        return True, frame

    def release(self):
        self.released = True


class FakeLandmarker:
    def __init__(self, threshold, plan):
        self.threshold = float(threshold)
        self.plan = plan
        self.i = 0
        self.closed = False

    def detect_for_video(self, _img, _ms):
        has = bool(self.plan(self.threshold, self.i))
        self.i += 1
        lm = [types.SimpleNamespace(x=0.5, y=0.5)] if has else []
        return types.SimpleNamespace(hand_landmarks=[lm] if has else [],
                                     hand_world_landmarks=[],
                                     handedness=[[types.SimpleNamespace(score=0.9)]]
                                     if has else [])

    def close(self):
        self.closed = True


def _factory(plan):
    made = []

    def make(threshold):
        lm = FakeLandmarker(threshold, plan)
        made.append(lm)
        return lm
    return make, made


class TestRedetectAnalyze(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = os.path.join(self.tmp.name, "placement2.avi")
        with open(self.video, "wb") as f:
            f.write(b"fake video")
        n = 20
        self.cell = np.array([0] * 10 + [1] * 10, dtype=int)
        self.scored = np.array([True] * 20, dtype=bool)
        self.meta = os.path.join(self.tmp.name, "frames.npz")
        np.savez_compressed(self.meta, cell=self.cell, scored=self.scored)
        FakeVideoCapture.frames = [np.zeros((480, 640, 3), np.uint8)] * n
        FakeVideoCapture.instances = []

    def _plan(self, thr, i):
        base = {0, 1, 2, 10, 11, 12}
        mid = base | {3, 4, 13, 14}
        low = mid | {5}
        if thr == 0.6:
            return i in base
        if thr == 0.4:
            return i in mid
        return i in low

    def test_reports_counts_recovered_and_contact_sheets(self):
        make, made = _factory(self._plan)
        text, sheets = redetect.analyze(
            self.video, self.meta, self.tmp.name,
            landmarker_factory=make, cap_factory=FakeVideoCapture)
        self.assertEqual([m.threshold for m in made], [0.6, 0.4, 0.3])
        self.assertTrue(all(m.closed for m in made))
        self.assertIn("cell 1 1/3 LOW HOLD: scored=10 frames", text)
        self.assertIn("0.6 = 3/10 (30.0%)", text)
        self.assertIn("0.4 = 5/10 (50.0%)", text)
        self.assertIn("0.3 = 6/10 (60.0%)", text)
        self.assertIn("0.4 recovered vs 0.6: 2 frames", text)
        self.assertIn("0.3 recovered vs 0.6: 3 frames", text)
        self.assertIn("recovered frame numbers: 3, 4", text)
        self.assertIn("cell 2 2/3 RAISE FROM BELOW: scored=10 frames", text)
        self.assertIn("0.4 recovered vs 0.6: 2 frames", text)
        self.assertIn("contact sheet (up to 12 recovered frames):", text)
        self.assertEqual(len(sheets), 4)
        for key, path in sheets.items():
            self.assertTrue(os.path.exists(path), key)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            img = redetect.cv2.imread(path)
            self.assertIsNotNone(img)
        self.assertEqual(os.stat(os.path.join(self.tmp.name, "redetect")).st_mode & 0o777,
                         0o700)
        self.assertIn("false positives", text)
        self.assertTrue(any(c.released for c in FakeVideoCapture.instances))

    def test_contact_sheet_caps_at_12_recovered(self):
        n = 30
        FakeVideoCapture.frames = [np.zeros((480, 640, 3), np.uint8)] * n
        cell = np.zeros(n, dtype=int)
        scored = np.ones(n, dtype=bool)
        meta = os.path.join(self.tmp.name, "frames30.npz")
        np.savez_compressed(meta, cell=cell, scored=scored)
        make, _made = _factory(lambda thr, i: False if thr == 0.6 else True)
        text, sheets = redetect.analyze(
            self.video, meta, self.tmp.name,
            landmarker_factory=make, cap_factory=FakeVideoCapture)
        self.assertIn("0.4 recovered vs 0.6: 30 frames", text)
        sheet = sheets[(0, 0.4)]
        img = redetect.cv2.imread(sheet)
        self.assertEqual(img.shape[:2], (3 * 240, 4 * 320))  # 12 tiles in 3x4
        self.assertIn("(30 total)", text)

    def test_sheet_indices_spread_and_limit(self):
        idx = list(range(100))
        picked = redetect._sheet_indices(idx)
        self.assertEqual(len(picked), 12)
        self.assertEqual(picked[0], 0)
        self.assertEqual(picked[-1], 99)

    def test_metadata_video_length_mismatch_fails(self):
        cell = np.zeros(5, dtype=int)
        meta = os.path.join(self.tmp.name, "short.npz")
        np.savez_compressed(meta, cell=cell, scored=np.ones(5, bool))
        make, _made = _factory(lambda thr, i: False)
        with self.assertRaises(RuntimeError):
            redetect.analyze(self.video, meta, self.tmp.name,
                             landmarker_factory=make, cap_factory=FakeVideoCapture)


class TestRedetectMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = os.path.join(self.tmp.name, "placement2_12345")
        os.makedirs(self.folder)
        self.video = os.path.join(self.folder, "placement2.avi")
        with open(self.video, "wb") as f:
            f.write(b"fake video")
        n = 12
        np.savez_compressed(
            os.path.join(self.folder, "frames.npz"),
            cell=np.array([0] * 4 + [1] * 4 + [2] * 4, dtype=int),
            scored=np.ones(n, dtype=bool))
        FakeVideoCapture.frames = [np.zeros((480, 640, 3), np.uint8)] * n
        FakeVideoCapture.instances = []
        self.make, self.made = _factory(
            lambda thr, i: (thr < 0.6 and i in (0, 4, 8)))
        self.saved_imshow = None

    def test_make_landmarker_only_changes_detection_confidence(self):
        m = mock.Mock(return_value="lm")
        with mock.patch.object(redetect.calibrate, "make_landmarker", m):
            self.assertEqual(redetect.make_landmarker(0.4), "lm")
        m.assert_called_once_with(min_hand_detection_confidence=0.4)

    def test_main_folder_replays_and_saves_report(self):
        out = io.StringIO()
        with mock.patch.object(redetect, "make_landmarker", self.make), \
             mock.patch.object(redetect.cv2, "VideoCapture", FakeVideoCapture), \
             contextlib.redirect_stdout(out):
            rc = redetect.main([self.folder])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Placement v2 redetect", text)
        self.assertIn("cell 1 1/3 LOW HOLD", text)
        self.assertIn("0.4 recovered vs 0.6: 1 frames", text)
        self.assertIn("report saved:", text)
        report = os.path.join(self.folder, "redetect", "report.txt")
        self.assertTrue(os.path.exists(report))
        self.assertEqual(os.stat(report).st_mode & 0o777, 0o600)
        self.assertEqual([m.threshold for m in self.made], [0.6, 0.4, 0.3])
        self.assertTrue(all(m.closed for m in self.made))
        sheets = [f for f in os.listdir(os.path.join(self.folder, "redetect"))
                  if f.endswith(".png")]
        self.assertTrue(sheets)

    def test_main_accepts_video_path_directly(self):
        out = io.StringIO()
        with mock.patch.object(redetect, "make_landmarker", self.make), \
             mock.patch.object(redetect.cv2, "VideoCapture", FakeVideoCapture), \
             contextlib.redirect_stdout(out):
            rc = redetect.main([self.video, "--no-sheets"])
        self.assertEqual(rc, 0)
        self.assertIn("contact sheet: disabled", out.getvalue())

    def test_cli_refuses_without_video(self):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redetect.py")
        out = subprocess.run([sys.executable, script],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("video path required", out.stderr)
        empty = os.path.join(self.tmp.name, "no_video_here")
        os.makedirs(empty)
        out = subprocess.run([sys.executable, script, empty],
                             capture_output=True, text=True, timeout=60)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("refusing to run", out.stderr)
        self.assertIn("video not found", out.stderr)
        out = subprocess.run([sys.executable, script, os.path.join(empty, "nope.avi")],
                             capture_output=True, text=True, timeout=60)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("refusing to run", out.stderr)
        orphan = os.path.join(empty, "orphan.avi")
        with open(orphan, "wb") as f:
            f.write(b"video without frames.npz")
        out = subprocess.run([sys.executable, script, orphan],
                             capture_output=True, text=True, timeout=60)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("metadata not found", out.stderr)


if __name__ == "__main__":
    unittest.main()
