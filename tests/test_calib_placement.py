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
    def __init__(self, detect=True, outside=False, low_hold_v2=False):
        self.detect = detect
        self.outside = outside
        self.low_hold_v2 = low_hold_v2
        self.closed = False

    def detect_for_video(self, _img, _ms):
        if not self.detect:
            return types.SimpleNamespace(hand_landmarks=[], hand_world_landmarks=[],
                                         handedness=[])
        lm = []
        for i in range(21):
            x = 0.45 + 0.01 * i
            if self.low_hold_v2:
                y = 0.96 if i == 0 else (0.80 if i in (4, 8, 12, 16, 20) else 0.84)
            else:
                y = 0.40 + 0.01 * i
            if self.outside:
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


class FakeVideoWriter:
    instances = []

    def __init__(self, path, fourcc, fps, size):
        self.path = path
        self.fourcc = fourcc
        self.fps = fps
        self.size = tuple(size)
        self.frames = 0
        self.last_shape = None
        self.released = False
        FakeVideoWriter.instances.append(self)

    def isOpened(self):
        return True

    def write(self, frame):
        self.frames += 1
        self.last_shape = tuple(frame.shape)

    def release(self):
        if not self.released:
            with open(self.path, "wb") as f:
                f.write(b"fakevideo" * max(self.frames, 1))
            self.released = True


def _p2_row(cell, rep, t, n_hands=1, cv=0.5, hand_i=0, phase="HOLD", scored=True,
            wrist_v=0.96, tip_v=0.75):
    if int(n_hands) == 0:
        wrist_v = tip_v = float("nan")
    return dict(video_frame=0, t=float(t), cell=cell, rep=rep, phase=phase,
                scored=bool(scored), n_hands=int(n_hands), hand_i=int(hand_i),
                score=0.9, lm=None, cu=0.5, cv=float(cv),
                centres=[0.5, float(cv), float("nan"), float("nan")],
                wrist_v=float(wrist_v), tip_v=float(tip_v))


class TestPlacement2Metrics(unittest.TestCase):
    def test_low_hold_95pct_and_rejected_separate(self):
        rows = [_p2_row(0, 0, i * 0.033, cv=0.95) for i in range(20)]
        rows[0]["hand_i"] = -1
        m = calibrate.placement2_metrics(rows)[0]
        self.assertEqual(m["n"], 20)
        self.assertEqual(m["n_det"], 20)
        self.assertEqual(m["n_rej"], 1)
        self.assertAlmostEqual(m["rej_pct"], 5.0)
        self.assertTrue(m["valid"])
        self.assertTrue(m["pass"])
        self.assertEqual(m["result"], "PASS")
        rows[19]["n_hands"] = 0
        rows[19]["wrist_v"] = rows[19]["tip_v"] = float("nan")
        self.assertTrue(calibrate.placement2_metrics(rows)[0]["pass"])  # 19/20 = 95%
        rows[18]["n_hands"] = 0
        rows[18]["wrist_v"] = rows[18]["tip_v"] = float("nan")
        m = calibrate.placement2_metrics(rows)[0]
        self.assertFalse(m["pass"])  # 18/20 = 90%
        self.assertEqual(m["result"], "FAIL")

    def test_low_hold_v2_validity_not_tested(self):
        # Wrist not low enough -> valid test fails -> not tested, even at 100% detection.
        rows = [_p2_row(0, 0, i * 0.033, wrist_v=0.90, tip_v=0.75) for i in range(20)]
        m = calibrate.placement2_metrics(rows)[0]
        self.assertFalse(m["valid"])
        self.assertFalse(m["pass"])
        self.assertEqual(m["result"], "not tested")
        # Fingertips too low -> not tested.
        rows = [_p2_row(0, 0, i * 0.033, wrist_v=0.96, tip_v=0.90) for i in range(20)]
        m = calibrate.placement2_metrics(rows)[0]
        self.assertFalse(m["valid"])
        self.assertEqual(m["result"], "not tested")
        # No finite wrist/fingertip frames -> not tested.
        rows = [_p2_row(0, 0, i * 0.033, n_hands=0) for i in range(20)]
        m = calibrate.placement2_metrics(rows)[0]
        self.assertFalse(m["valid"])
        self.assertEqual(m["n_valid"], 0)
        self.assertEqual(m["result"], "not tested")

    def test_raise_4_of_5_and_gap_rule(self):
        rows = []
        for rep in range(1, 6):
            for k in range(10):
                rows.append(_p2_row(1, rep, k * 0.033, cv=0.5 if k == 0 else 0.6))
        # get-ready lost frames are unscored and ignored
        rows.append(_p2_row(1, 1, 0.0, n_hands=0, cv=float("nan"), phase="GET_READY", scored=False))
        m = calibrate.placement2_metrics(rows)[1]
        self.assertEqual(m["reps_passed"], 5)
        self.assertTrue(m["pass"])
        # one rep never reaches v <= 0.85 -> 4/5 still passes
        rep2 = [r for r in rows if r["cell"] == 1 and r["rep"] == 2]
        for r in rep2:
            r["cv"] = 0.95
        m = calibrate.placement2_metrics(rows)[1]
        self.assertEqual(m["reps_passed"], 4)
        self.assertTrue(m["pass"])
        self.assertFalse([d for d in m["reps"] if d["rep"] == 2][0]["reached"])
        # rep 3 never reaches either -> 3/5 fails
        for r in rows:
            if r["cell"] == 1 and r["rep"] == 3:
                r["cv"] = 0.95
        self.assertFalse(calibrate.placement2_metrics(rows)[1]["pass"])
        # a >0.2 s lost gap after entering the box fails that rep
        rows2 = []
        for rep in range(1, 6):
            for k in range(10):
                rows2.append(_p2_row(1, rep, k * 0.033, cv=0.5 if k == 0 else 0.6))
        rep5 = [r for r in rows2 if r["rep"] == 5]
        rep5[1]["n_hands"] = 0
        rep5[2]["n_hands"] = 0
        rep5[1]["t"], rep5[2]["t"] = 0.01, 0.22   # span 0.21 s > 0.2 s
        for k, r in enumerate(rep5[3:], start=3):
            r["t"] = 0.4 + k * 0.033       # keep the two lost frames adjacent
        m = calibrate.placement2_metrics(rows2)[1]
        d5 = [d for d in m["reps"] if d["rep"] == 5][0]
        self.assertFalse(d5["ok"])
        self.assertAlmostEqual(d5["longest"], 0.21)
        self.assertEqual(m["reps_passed"], 4)
        self.assertTrue(m["pass"])

    def test_new_click_pose_cells_pass_rule_and_fields(self):
        self.assertEqual(len(calibrate.PLACEMENT2_CELLS), 10)
        keys = [c[0] for c in calibrate.PLACEMENT2_CELLS]
        self.assertEqual(keys, ["low_hold", "raise_below", "flicks", "open_hold",
                                "index_hold", "pinch_hold", "click10",
                                "pinch_hold_drift", "rest_hold", "click_from_rest"])
        for cell in range(3, 8):
            rows = [_p2_row(cell, 0, i * 0.033, cv=0.5) for i in range(20)]
            for r in rows:
                r.update(outside=False, luma=100.0,
                         sharp=50.0, contrast=120.0, score=0.9)
            rows[0]["outside"] = True
            m = calibrate.placement2_metrics(rows)[cell]
            self.assertEqual(m["n"], 20)
            self.assertTrue(m["pass"])
            self.assertEqual(m["result"], "PASS")
            self.assertEqual(m["outside"], 1)
            self.assertAlmostEqual(m["luma"], 100.0)
            self.assertAlmostEqual(m["sharp"], 50.0)
            self.assertAlmostEqual(m["contrast"], 120.0)
            self.assertAlmostEqual(m["score_p"][1], 0.9)
            rows[19]["n_hands"] = 0
            self.assertTrue(calibrate.placement2_metrics(rows)[cell]["pass"])
            rows[18]["n_hands"] = 0
            m = calibrate.placement2_metrics(rows)[cell]
            self.assertFalse(m["pass"])
            self.assertEqual(m["result"], "FAIL")
        for cell in (8, 9):
            rows = [_p2_row(cell, 0, i * 0.033, cv=0.5) for i in range(20)]
            m = calibrate.placement2_metrics(rows)[cell]
            self.assertEqual(m["key"], calibrate.PLACEMENT2_CELLS[cell][0])
            self.assertTrue(m["pass"])
            self.assertEqual(m["result"], "PASS")
            rows[18]["n_hands"] = 0
            rows[19]["n_hands"] = 0
            m = calibrate.placement2_metrics(rows)[cell]
            self.assertFalse(m["pass"])
            self.assertEqual(m["result"], "FAIL")
        total = (calibrate.PLACEMENT2_LOW_READY_S + calibrate.PLACEMENT2_LOW_REC_S
                 + calibrate.PLACEMENT2_RAISE_REPS
                 * (calibrate.PLACEMENT2_RAISE_READY_S + calibrate.PLACEMENT2_RAISE_REC_S
                    + calibrate.PLACEMENT2_RAISE_LOWER_S)
                 + 12 * (calibrate.PLACEMENT2_FLICK_READY_S + calibrate.PLACEMENT2_FLICK_REC_S)
                 + 4 * (calibrate.PLACEMENT2_HOLD_READY_S + calibrate.PLACEMENT2_HOLD_REC_S)
                 + calibrate.PLACEMENT2_CLICK_READY_S + calibrate.PLACEMENT2_CLICK_REC_S
                 + calibrate.PLACEMENT2_HOLD_READY_S + calibrate.PLACEMENT2_HOLD_REC_S
                 + calibrate.PLACEMENT2_CLICK_READY_S + calibrate.PLACEMENT2_CLICK_REC_S)
        self.assertAlmostEqual(total, 240.0)

    def test_box_light_measures(self):
        frame = np.full((480, 640, 3), 120, np.uint8)
        luma, sharp, contrast = calibrate.box_light(frame)
        self.assertAlmostEqual(luma, 120.0)
        self.assertAlmostEqual(sharp, 0.0)
        self.assertAlmostEqual(contrast, 0.0)
        frame[:, ::2] = 0
        luma2, sharp2, contrast2 = calibrate.box_light(frame)
        self.assertLess(luma2, luma)
        self.assertGreater(sharp2, 0.0)
        self.assertGreater(contrast2, 0.0)

    def test_flicks_95pct_and_gap_rule(self):
        rows = []
        for rep in range(1, 13):
            for k in range(5):
                rows.append(_p2_row(2, rep, k * 0.033, phase="FLICK"))
        m = calibrate.placement2_metrics(rows)[2]
        self.assertEqual(m["n"], 60)
        self.assertAlmostEqual(m["det_pct"], 100.0)
        self.assertTrue(m["pass"])
        # 3 lost frames (57/60 = 95%), short gap -> pass
        for k in range(3):
            rows[k]["n_hands"] = 0
        m = calibrate.placement2_metrics(rows)[2]
        self.assertAlmostEqual(m["det_pct"], 95.0)
        self.assertTrue(m["pass"])
        # 4 lost frames (56/60 < 95%) -> fail
        rows[3]["n_hands"] = 0
        self.assertFalse(calibrate.placement2_metrics(rows)[2]["pass"])
        # 2 lost frames in one rep spanning 0.21 s fails even at 96.7%
        rows2 = [_p2_row(2, rep, k * 0.033, phase="FLICK")
                 for rep in range(1, 13) for k in range(5)]
        r0 = [r for r in rows2 if r["rep"] == 1]
        r0[0]["n_hands"] = 0
        r0[1]["n_hands"] = 0
        r0[0]["t"], r0[1]["t"] = 0.0, 0.21
        for k, r in enumerate(r0[2:], start=2):
            r["t"] = 0.4 + k * 0.033           # keep the two lost frames adjacent
        self.assertFalse(calibrate.placement2_metrics(rows2)[2]["pass"])

    def test_low_hold_guide_rect_visible_at_bottom(self):
        img = np.zeros((480, 640, 3), np.uint8)
        calibrate.draw_placement2(img, "HOLD", "1/10 LOW HOLD", "desc", 5.0,
                                  0, 10, False, True, calibrate.PLACEMENT2_LOW_RECT,
                                  "extra")
        band = img[int(0.95 * 480):, :].reshape(-1, 3)
        self.assertTrue(any(tuple(int(v) for v in p) == (0, 255, 0) for p in band))
        self.assertEqual(calibrate.PLACEMENT2_CELLS[0][3], (0.05, 0.95, 0.95, 1.00))

    def test_low_hold_v2_preview_readout_colour_and_no_detection(self):
        calls = []
        orig = calibrate.cv2.putText

        def fake_put(img, text, org, font, scale, colour, thick, *a, **k):
            calls.append((text, tuple(colour)))
            return orig(img, text, org, font, scale, colour, thick, *a, **k)

        with mock.patch.object(calibrate.cv2, "putText", side_effect=fake_put):
            img = np.zeros((480, 640, 3), np.uint8)
            calibrate.draw_placement2(
                img, "HOLD", "1/10 LOW HOLD", "desc", 5.0, 0, 10, True, True,
                calibrate.PLACEMENT2_LOW_RECT, "extra", wrist_v=0.96, tip_v=0.80)
            calibrate.draw_placement2(
                img, "HOLD", "1/10 LOW HOLD", "desc", 5.0, 0, 10, False, True,
                calibrate.PLACEMENT2_LOW_RECT, "extra",
                wrist_v=float("nan"), tip_v=float("nan"))
        self.assertTrue(any("wrist v 0.960  fingertip v 0.800" in t
                            and c == (0, 255, 0) for t, c in calls))
        self.assertTrue(any("no hand detected" in t and c == (0, 0, 255)
                            for t, c in calls))


class TestPlacement2Main(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._rec = campad.REC_DIR
        campad.REC_DIR = self.tmp.name
        self.addCleanup(lambda: setattr(campad, "REC_DIR", self._rec))
        names = ("PLACEMENT2_LOW_READY_S", "PLACEMENT2_LOW_REC_S",
                 "PLACEMENT2_RAISE_READY_S", "PLACEMENT2_RAISE_REC_S",
                 "PLACEMENT2_RAISE_LOWER_S",                  "PLACEMENT2_FLICK_READY_S",
                 "PLACEMENT2_FLICK_REC_S", "PLACEMENT2_HOLD_READY_S",
                 "PLACEMENT2_HOLD_REC_S", "PLACEMENT2_CLICK_READY_S",
                 "PLACEMENT2_CLICK_REC_S")
        vals = (0.004, 0.012, 0.003, 0.012, 0.003, 0.003, 0.010,
                0.003, 0.008, 0.003, 0.025)
        saved = {n: getattr(calibrate, n) for n in names}
        for n, v in zip(names, vals):
            setattr(calibrate, n, v)
        self.addCleanup(lambda: [setattr(calibrate, n, saved[n]) for n in names])
        self._saved = {k: getattr(calibrate.cv2, k)
                       for k in ("imshow", "waitKey", "destroyAllWindows")}
        calibrate.cv2.imshow = lambda *a, **k: None
        calibrate.cv2.waitKey = lambda *a, **k: 255
        calibrate.cv2.destroyAllWindows = lambda *a, **k: None
        self.addCleanup(self._restore)
        FakeVideoWriter.instances = []

    def _restore(self):
        for k, v in self._saved.items():
            setattr(calibrate.cv2, k, v)

    def _run_main(self, detector, argv=None, cap=None):
        cap = cap or FakeCap()
        out = io.StringIO()
        with mock.patch.object(campad, "ensure_model", lambda: None), \
             mock.patch.object(calibrate, "make_camera", lambda: cap), \
             mock.patch.object(calibrate, "make_landmarker", lambda: detector), \
             mock.patch.object(campad, "VirtualTouchpad",
                               lambda: (_ for _ in ()).throw(AssertionError("uinput!"))), \
             mock.patch.object(sys, "argv",
                               ["calibrate.py", "--placement2", "--dry-run"] + (argv or [])), \
             contextlib.redirect_stdout(out):
            calibrate.main()
        return out.getvalue(), cap, detector

    def test_main_placement2_saves_npz_and_no_video_by_default(self):
        text, cap, det = self._run_main(HandDetector(detect=True))
        self.assertTrue(cap.released)
        self.assertTrue(det.closed)
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement2_")]
        self.assertEqual(len(folder), 1)
        outdir = os.path.join(self.tmp.name, folder[0])
        self.assertFalse(os.path.exists(os.path.join(outdir, "placement2.avi")))
        self.assertIn("Video not saved", text)
        npz = os.path.join(outdir, "frames.npz")
        self.assertTrue(os.path.exists(npz))
        with np.load(npz, allow_pickle=False) as d:
            self.assertEqual(sorted(set(d["cell"].tolist())), list(range(10)))
            self.assertEqual(sorted(set(d["rep"].tolist())),
                             sorted(set([0] + list(range(1, 6)) + list(range(1, 13)))))
            phases = set(d["phase"].tolist())
            for p in ("GET_READY", "HOLD", "RAISE_HOLD", "LOWER", "FLICK"):
                self.assertIn(p, phases)
            self.assertTrue(bool(d["scored"].any()))
            self.assertEqual(d["video_frame"].tolist(), list(range(len(d["cell"]))))
            for key in ("outside", "luma", "sharp", "contrast"):
                self.assertIn(key, d.files)
                self.assertEqual(len(d[key]), len(d["cell"]))
        self.assertIn("Placement v2 results", text)
        self.assertIn("result: PASS", text)
        self.assertIn("rejected (n_hands > 0, hand_i == -1)", text)
        for title in ("4/10 OPEN HAND HOLD", "5/10 INDEX UP HOLD", "6/10 PINCH HOLD",
                      "7/10 CLICK x10", "8/10 PINCH HOLD (drift)",
                      "9/10 REST HOLD", "10/10 CLICK FROM REST x10"):
            self.assertIn(title, text)
        self.assertIn("box mean luma:", text)
        self.assertIn("frames with a landmark outside the image:", text)
        self.assertIn("hand score p5/p50:", text)
        self.assertIn("wrist v p5/p50/p95:", text)
        self.assertIn("PASS rule: n_hands > 0 in >=95% of scored frames", text)

    def test_main_placement2_save_video_mode_size_and_path(self):
        with mock.patch.object(calibrate.cv2, "VideoWriter", FakeVideoWriter):
            text, cap, det = self._run_main(HandDetector(detect=True),
                                            argv=["--save-video"])
        self.assertEqual(len(FakeVideoWriter.instances), 1)
        w = FakeVideoWriter.instances[0]
        self.assertTrue(w.released)
        self.assertEqual(w.size, (640, 480))
        self.assertGreater(w.frames, 0)
        self.assertEqual(w.last_shape, (480, 640, 3))
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement2_")]
        self.assertEqual(len(folder), 1)
        self.assertEqual(os.path.dirname(w.path),
                         os.path.join(self.tmp.name, folder[0]))
        self.assertEqual(os.path.basename(w.path), "placement2.avi")
        self.assertTrue(os.path.exists(w.path))
        self.assertEqual(os.stat(w.path).st_mode & 0o777, 0o600)
        size = os.path.getsize(w.path)
        self.assertIn(f"Video saved: {w.path}", text)
        self.assertIn(f"Video size: {size} bytes", text)
        with np.load(os.path.join(os.path.dirname(w.path), "frames.npz"),
                     allow_pickle=False) as d:
            self.assertEqual(len(d["cell"]), w.frames)

    def test_main_placement2_no_detection_fails_and_rejected_reported(self):
        text, _cap, _det = self._run_main(HandDetector(detect=False))
        self.assertIn("result: FAIL", text)
        self.assertIn("result: not tested", text)
        text, _cap, _det = self._run_main(HandDetector(detect=True, outside=True))
        self.assertIn("result: PASS", text)
        self.assertIn("rejected (n_hands > 0, hand_i == -1):", text)
        self.assertNotIn("rejected (n_hands > 0, hand_i == -1): 0/", text)

    def test_main_placement2_low_hold_v2_valid_pass_and_note(self):
        text, cap, det = self._run_main(HandDetector(detect=True, low_hold_v2=True),
                                        argv=["--note", "dim room, window behind"])
        self.assertIn("Note: dim room, window behind", text)
        self.assertIn("valid test: yes", text)
        self.assertIn("wrist v median: 0.960", text)
        self.assertIn("fingertip v median: 0.800", text)
        self.assertIn("result: PASS", text)
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement2_")]
        self.assertEqual(len(folder), 1)
        npz = os.path.join(self.tmp.name, folder[0], "frames.npz")
        with np.load(npz, allow_pickle=False) as d:
            self.assertEqual(str(d["note"]), "dim room, window behind")
            self.assertIn("wrist_v", d.files)
            self.assertIn("tip_v", d.files)
            low = d["cell"] == 0
            self.assertTrue(np.all(d["wrist_v"][low] == 0.96))
            self.assertTrue(np.all(d["tip_v"][low] == 0.80))

    def test_main_placement2_low_hold_v2_invalid_is_not_tested(self):
        text, _cap, _det = self._run_main(HandDetector(detect=True))
        self.assertIn("valid test: no", text)
        self.assertIn("result: not tested", text)
        self.assertIn("Note: (none)", text)

    def test_cli_placement2_refuses_without_dry_run(self):
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "calibrate.py")
        out = subprocess.run([sys.executable, script, "--placement2"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("add --dry-run", out.stderr)
        out = subprocess.run([sys.executable, script, "--placement2", "--dry-run",
                              "--save-video", "--placement"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("choose one", out.stderr)
        out = subprocess.run([sys.executable, script, "--save-video"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("--save-video is only for --placement2", out.stderr)
        out = subprocess.run([sys.executable, script, "--note", "dim"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("--note is only for --placement2", out.stderr)

    def test_abort_saves_partial_placement2(self):
        cap = FakeCap(raise_after=4)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                calibrate.run_placement2(cap, HandDetector(detect=True))
        folder = [d for d in os.listdir(self.tmp.name) if d.startswith("placement2_")]
        self.assertEqual(len(folder), 1)
        outdir = os.path.join(self.tmp.name, folder[0])
        partial = os.path.join(outdir, "frames_partial.npz")
        self.assertTrue(os.path.exists(partial))
        self.assertFalse(os.path.exists(os.path.join(outdir, "frames.npz")))
        with np.load(partial, allow_pickle=False) as d:
            self.assertTrue(bool(d["partial"]))
        self.assertIn("partial data saved", str(cm.exception))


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
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "calibrate.py")
        out = subprocess.run([sys.executable, script, "--placement"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("add --dry-run", out.stderr)


if __name__ == "__main__":
    unittest.main()
