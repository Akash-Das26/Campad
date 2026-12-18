#!/usr/bin/env python3
"""No-overwrite tests for calibrate.py (offline, fake camera, no uinput).

    .venv/bin/python -m unittest test_no_overwrite -v
"""
import argparse
import functools
import os
import tempfile
import unittest

import numpy as np

import calibrate
import campad


class _FakeCap:
    def read(self):
        return True, np.zeros((480, 640, 3), np.uint8)

    def release(self):
        pass


class _FakeLandmarker:
    def detect_for_video(self, _img, _ms):
        return type("R", (), {"hand_landmarks": [], "hand_world_landmarks": [],
                               "handedness": []})()

    def close(self):
        pass


class TestNoOverwrite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self._saved = {k: getattr(calibrate.cv2, k) for k in ("imshow", "waitKey", "destroyAllWindows")}
        calibrate.cv2.imshow = lambda *a, **k: None
        calibrate.cv2.waitKey = lambda *a, **k: 255
        calibrate.cv2.destroyAllWindows = lambda *a, **k: None
        self._saved_phases = calibrate.PHASES
        calibrate.PHASES = [("REST", 0.01), ("RAISE", 0.01), ("MOVE", 0.02),
                            ("HOLD", 0.01), ("LOWER", 0.01)]

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(calibrate.cv2, k, v)
        calibrate.PHASES = self._saved_phases
        self.tmp.cleanup()

    def test_unique_path_adds_suffix(self):
        p = os.path.join(self.dir, "clip.npz")
        with open(p, "wb"):
            pass
        self.assertEqual(calibrate.unique_path(p), os.path.join(self.dir, "clip_2.npz"))
        with open(os.path.join(self.dir, "clip_2.npz"), "wb"):
            pass
        self.assertEqual(calibrate.unique_path(p), os.path.join(self.dir, "clip_3.npz"))

    def test_new_set_dir_private_and_unique(self):
        a = calibrate.new_set_dir(self.dir)
        b = calibrate.new_set_dir(self.dir)
        self.assertNotEqual(a, b)
        self.assertTrue(os.path.basename(a).startswith("set_"))
        self.assertEqual(os.stat(a).st_mode & 0o777, 0o700)

    def test_record_keeps_existing_clip(self):
        out = os.path.join(self.dir, "campad_dyn_test_r1.npz")
        with open(out, "wb") as f:
            f.write(b"old")
        calibrate.record(_FakeCap(), _FakeLandmarker(), "test", "label", 0.05, out)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"old")
        self.assertTrue(os.path.exists(os.path.join(self.dir, "campad_dyn_test_r1_2.npz")))

    def test_phased_all_writes_new_set_folder_when_clip_exists(self):
        old = os.path.join(self.dir, "campad_dyn_swipe3_left_r1.npz")
        with open(old, "wb"):
            pass
        calibrate.make_camera = lambda: _FakeCap()
        calibrate.make_landmarker = lambda: _FakeLandmarker()
        calibrate.ensure_model = lambda: None
        orig = calibrate.record_phased
        calibrate.record_phased = functools.partial(orig, review_s=0.0)
        try:
            args = argparse.Namespace(out=self.dir, reps=1, only="swipe3_left")
            calibrate.record_phased_all(args)
        finally:
            calibrate.record_phased = orig
        sets = [d for d in os.listdir(self.dir) if d.startswith("set_")]
        self.assertEqual(len(sets), 1)
        self.assertTrue(os.path.exists(os.path.join(self.dir, sets[0],
                                                    "campad_dyn_swipe3_left_r1.npz")))
        self.assertEqual(os.path.getsize(old), 0)          # existing clip untouched
        self.assertFalse(os.path.exists(os.path.join(self.dir, "campad_dyn_swipe3_left_r1.npz.tmp.npz")))


if __name__ == "__main__":
    unittest.main()
