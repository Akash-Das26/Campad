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
        self.assertIn("cell 1 1/10 LOW HOLD: scored=10 frames", text)
        self.assertIn("0.6 = 3/10 (30.0%)", text)
        self.assertIn("0.4 = 5/10 (50.0%)", text)
        self.assertIn("0.3 = 6/10 (60.0%)", text)
        self.assertIn("0.4 recovered vs 0.6: 2 frames", text)
        self.assertIn("0.3 recovered vs 0.6: 3 frames", text)
        self.assertIn("recovered frame numbers: 3, 4", text)
        self.assertIn("cell 2 2/10 RAISE FROM BELOW: scored=10 frames", text)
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
        self.assertIn("cell 1 1/10 LOW HOLD", text)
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

    def test_main_redetect_works_with_click_pose_cells(self):
        folder = os.path.join(self.tmp.name, "placement2_67890")
        os.makedirs(folder)
        video = os.path.join(folder, "placement2.avi")
        with open(video, "wb") as f:
            f.write(b"fake video")
        # cells 0..7, one scored frame per cell plus a second frame for cell 3
        cell = np.array([0, 1, 2, 3, 3, 4, 5, 6, 7], dtype=int)
        n = len(cell)
        np.savez_compressed(os.path.join(folder, "frames.npz"),
                            cell=cell, scored=np.ones(n, dtype=bool))
        FakeVideoCapture.frames = [np.zeros((480, 640, 3), np.uint8)] * n
        FakeVideoCapture.instances = []
        make, _made = _factory(lambda thr, i: (thr < 0.6 and i in (3, 4)))
        out = io.StringIO()
        with mock.patch.object(redetect, "make_landmarker", make), \
             mock.patch.object(redetect.cv2, "VideoCapture", FakeVideoCapture), \
             contextlib.redirect_stdout(out):
            rc = redetect.main([folder, "--no-sheets"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        for title in ("4/10 OPEN HAND HOLD", "5/10 INDEX UP HOLD", "6/10 PINCH HOLD",
                      "7/10 CLICK x10", "8/10 PINCH HOLD (drift)",
                      "9/10 REST HOLD", "10/10 CLICK FROM REST x10"):
            self.assertIn(title, text)
        self.assertIn("cell 4 4/10 OPEN HAND HOLD: scored=2 frames", text)
        self.assertIn("0.4 recovered vs 0.6: 2 frames", text)

    def test_cli_refuses_without_video(self):
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "redetect.py")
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


class FakeVariantLandmarker:
    def __init__(self, det, pres, track, plan):
        self.det = float(det)
        self.pres = float(pres)
        self.track = float(track)
        self.plan = plan
        self.i = 0
        self.closed = False

    def detect_for_video(self, _img, _ms):
        has = bool(self.plan(self.det, self.pres, self.track, self.i))
        if has:
            lm = [types.SimpleNamespace(x=0.5, y=0.8) for _ in range(21)]
            # Index tip x alternates by 0.01 (6.4 px), so LOW HOLD jitter is 6.4 px.
            lm[8] = types.SimpleNamespace(x=0.5 + (0.01 if self.i % 2 else 0.0), y=0.8)
            res = types.SimpleNamespace(
                hand_landmarks=[lm], hand_world_landmarks=[],
                handedness=[[types.SimpleNamespace(score=0.9)]])
        else:
            res = types.SimpleNamespace(hand_landmarks=[], hand_world_landmarks=[],
                                        handedness=[])
        self.i += 1
        return res

    def close(self):
        self.closed = True


def _variant_factory(plan):
    made = []

    def make(det, pres, track):
        lm = FakeVariantLandmarker(det, pres, track, plan)
        made.append(lm)
        return lm
    return make, made


class TestRedetectVariants(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = os.path.join(self.tmp.name, "placement2_12345")
        os.makedirs(self.folder)
        self.video = os.path.join(self.folder, "placement2.avi")
        with open(self.video, "wb") as f:
            f.write(b"fake video")
        # 6 LOW HOLD, 10 RAISE (5 reps x 2), 8 FLICKS (4 reps x 2) = 24 frames.
        n = 24
        self.cell = np.array([0] * 6 + [1] * 10 + [2] * 8, dtype=int)
        self.scored = np.ones(n, dtype=bool)
        self.rep = np.array([0] * 6 + [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
                            + [1, 1, 2, 2, 3, 3, 4, 4], dtype=int)
        self.phase = np.array(["HOLD"] * 6 + ["RAISE_HOLD"] * 10
                              + ["FLICK"] * 8, dtype=str)
        self.t = np.arange(n, dtype=float) * 0.033
        self.vf = np.arange(n, dtype=int)
        self.meta = os.path.join(self.folder, "frames.npz")
        np.savez_compressed(self.meta, cell=self.cell, scored=self.scored,
                            rep=self.rep, phase=self.phase, t=self.t,
                            video_frame=self.vf)
        FakeVideoCapture.frames = [np.zeros((480, 640, 3), np.uint8)] * n
        FakeVideoCapture.instances = []

    def test_variants_metrics_recovery_jitter_and_sheets(self):
        # V0: cell0 all; cell1 only first frame of each rep? keep all for simple pass;
        # cell2 first 4. V1 recovers all 8 FLICKS. V2 loses 2 FLICKS and detects cell0;
        # V3 only LOW HOLD.
        def plan(det, pres, track, i):
            if track == 0.5:
                return i < 6 or (6 <= i < 16) or (16 <= i < 20)
            if (det, pres, track) == (0.6, 0.3, 0.3):
                return i < 6 or (6 <= i < 16) or (16 <= i < 24)
            if (det, pres, track) == (0.4, 0.3, 0.3):
                return i < 6 or (6 <= i < 16) or (16 <= i < 18)
            return i < 6
        make, made = _variant_factory(plan)
        text, sheets = redetect.analyze_variants(
            self.video, self.meta, self.tmp.name,
            landmarker_factory=make, cap_factory=FakeVideoCapture)
        self.assertEqual(len(made), 4)
        self.assertTrue(all(m.closed for m in made))
        self.assertIn("Variants (detection/presence/tracking): "
                      "V0=0.6/0.5/0.5; V1=0.6/0.3/0.3; "
                      "V2=0.4/0.3/0.3; V3=0.3/0.3/0.3", text)
        self.assertIn("cell 1 1/10 LOW HOLD: scored=6 frames", text)
        self.assertIn("cell 2 2/10 RAISE FROM BELOW: scored=10 frames", text)
        self.assertIn("cell 3 3/10 NATURAL FLICKS: scored=8 frames", text)
        self.assertIn("with hand: V0 = 6/6 (100.0%)", text)
        self.assertIn("with hand: V0 = 10/10 (100.0%)", text)
        self.assertIn("with hand: V0 = 4/8 (50.0%)", text)
        self.assertIn("V1 = 8/8 (100.0%)", text)
        self.assertIn("index-tip jitter at rest", text)
        self.assertIn("V0: p50=6.40 p95=6.40 (pairs=5)", text)
        self.assertIn("RAISE summary: V0 = 5/5", text)
        self.assertIn("FLICKS pooled longest gap: V0 = 0.033 s", text)
        self.assertIn("V1: recovered=4 lost=0 net=+4", text)
        self.assertIn("V2: recovered=0 lost=2 net=-2", text)
        self.assertIn("false positives", text)
        self.assertIn(("V1", 2), sheets)
        self.assertTrue(os.path.exists(sheets[("V1", 2)]))
        self.assertEqual(os.stat(sheets[("V1", 2)]).st_mode & 0o777, 0o600)
        self.assertIn("cell 2 2/10 RAISE FROM BELOW", text)
        self.assertIn("RAISE reps passing", text)
        self.assertIsNotNone(redetect.cv2.imread(sheets[("V1", 2)]))

    def test_main_variants_writes_variants_report(self):
        make, made = _variant_factory(
            lambda det, pres, track, i: (track != 0.5 and i in (0, 16)) or i < 4)
        out = io.StringIO()
        with mock.patch.object(redetect, "make_variant_landmarker", make), \
             mock.patch.object(redetect.cv2, "VideoCapture", FakeVideoCapture), \
             contextlib.redirect_stdout(out):
            rc = redetect.main([self.folder, "--variants"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("tracking/presence variants", text)
        self.assertIn("variants_report.txt", text)
        report = os.path.join(self.folder, "redetect", "variants_report.txt")
        self.assertTrue(os.path.exists(report))
        self.assertEqual(os.stat(report).st_mode & 0o777, 0o600)
        self.assertEqual([(m.det, m.pres, m.track) for m in made],
                         [(0.6, 0.5, 0.5), (0.6, 0.3, 0.3),
                          (0.4, 0.3, 0.3), (0.3, 0.3, 0.3)])

    def test_variant_raise_gap_and_missing_reach(self):
        meta = dict(
            cell=np.array([1, 1, 1, 1, 1]), scored=np.ones(5, bool),
            rep=np.array([1, 1, 1, 2, 2]), t=np.array([0.0, 0.1, 0.35, 0.0, 0.1]),
            phase=np.array(["RAISE_HOLD"] * 5),
            video_frame=np.arange(5))
        has = np.array([True, False, False, True, True])
        lm = np.full((5, 21, 2), np.nan)
        lm[:, :, 0] = 0.5
        lm[0, :, 1] = 0.80
        lm[3, :, 1] = 0.90
        lm[4, :, 1] = 0.90
        r = redetect._variant_raise(meta, has, lm)
        self.assertEqual([d["ok"] for d in r["reps"]], [False, False])
        self.assertTrue(r["reps"][0]["reached"])  # reached, then long gap
        self.assertAlmostEqual(r["reps"][0]["longest"], 0.25)
        self.assertFalse(r["reps"][1]["reached"])


if __name__ == "__main__":
    unittest.main()
