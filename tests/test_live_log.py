import contextlib
import io
import os
import sys
import tempfile
import time
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campad


class FakeCap:
    def read(self):
        return True, np.zeros((480, 640, 3), np.uint8)


def _pts(n, dims):
    return [types.SimpleNamespace(**{k: 0.5 for k in dims}) for _ in range(n)]


class FakeLandmarker:
    """One hand at the centre of the ROI with 21 2D and 21 3D points."""

    def detect_for_video(self, img, ts):
        hd = types.SimpleNamespace(category_name="Right", score=0.9)
        return types.SimpleNamespace(hand_landmarks=[_pts(21, "xy")],
                                     hand_world_landmarks=[_pts(21, "xyz")],
                                     handedness=[[hd]])


class FakeEngine:
    """No hand landmarks needed: scripted contacts/click over 12 frames."""

    def __init__(self):
        self.palm_ratio = 1.5
        self.k = 0

    def update(self, lm, t):
        k = self.k
        self.k += 1
        flags = [False] * 4
        ang = [90.0] * 4
        if k < 2:
            return [], False, {"flags": flags, "angles": ang, "pinch": 0.10}
        if k < 5:
            flags = [True, True, False, False]
            ang = [5.0, 6.0, 90.0, 90.0]
            return [(10.0, 20.0), (30.0, 40.0)], False, {
                "flags": flags, "angles": ang, "pinch": 0.50}
        if k < 8:
            return [(11.0, 21.0), (31.0, 41.0)], True, {
                "flags": flags, "angles": ang, "pinch": 0.20}
        return [], False, {"flags": flags, "angles": ang, "pinch": 0.15}


class FakePad:
    def __init__(self):
        self.seen = []

    def update(self, contacts, click=False):
        self.seen.append((list(contacts), bool(click)))


def _tick_clock():
    ticks = iter([i * 0.05 for i in range(1000)])
    return lambda: next(ticks)


class ScriptedFourEngine:
    """Always emits four contacts."""
    palm_ratio = 1.5

    def update(self, lm, t):
        return [(1.0, 1.0), (2.0, 2.0), (3.0, 3.0), (4.0, 4.0)], False, {
            "flags": [True, True, True, True], "angles": [5.0] * 4, "pinch": 0.5}


def _hand_at(u, v):
    cx = campad.ROI[0] + u * (campad.ROI[2] - campad.ROI[0])
    cy = campad.ROI[1] + v * (campad.ROI[3] - campad.ROI[1])
    return [types.SimpleNamespace(x=cx, y=cy) for _ in range(21)]


def _result(hands):
    return types.SimpleNamespace(
        hand_landmarks=[_hand_at(u, v) for u, v, _ in hands],
        handedness=[[types.SimpleNamespace(score=s)] for _, _, s in hands])


class TwoHandLandmarker:
    """Frame 0: hand 0 only. Later frames: hand 0 and a higher-scoring hand 1."""

    def __init__(self):
        self.k = 0

    def detect_for_video(self, img, ts):
        k = self.k
        self.k += 1
        if k == 0:
            hands = [_hand_at(0.0, 0.0)]
            scores = [0.5]
        else:
            hands = [_hand_at(0.0, 0.0), _hand_at(0.6, 0.0)]
            scores = [0.5, 0.99]
        return types.SimpleNamespace(
            hand_landmarks=hands,
            hand_world_landmarks=[[types.SimpleNamespace(x=0.0, y=0.0, z=0.0)] * 21
                                  for _ in hands],
            handedness=[[types.SimpleNamespace(category_name="Right", score=s)]
                        for s in scores])


class RecordEngine:
    palm_ratio = 1.5

    def __init__(self):
        self.xs = []

    def update(self, lm, t):
        self.xs.append(None if lm is None else lm[0][0])
        return [], False, {"flags": [False] * 4, "angles": [90.0] * 4, "pinch": 0.1}


class TestLiveLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._rec = campad.REC_DIR
        campad.REC_DIR = self.tmp.name
        self.addCleanup(lambda: setattr(campad, "REC_DIR", self._rec))

    def test_loop_writes_log_and_events(self):
        path = os.path.join(self.tmp.name, "live_123.npz")
        ticks = iter([i * 0.05 for i in range(100)])
        clock = lambda: next(ticks)
        log = campad.LiveLogger(path, flush_s=10.0, clock=clock)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            eng = campad.run_loop(FakeCap(), FakeLandmarker(), FakePad(), clock=clock,
                                  log=log, log_events=True, max_frames=12,
                                  engine=FakeEngine())
        self.assertEqual(eng.k, 12)
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)
        self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "live_123_partial.npz")))
        with np.load(path, allow_pickle=False) as d:
            for k in ("ts", "lm", "lmw", "det", "flags", "angles", "pinch", "palm",
                      "count", "click", "contacts", "n_hands", "hand_i",
                      "hand_label", "hand_score", "hand_centres", "raw_lm",
                      "raw_accepted", "started", "partial", "constants",
                      "detect_conf", "presence_conf", "tracking_conf"):
                self.assertIn(k, d.files)
            self.assertAlmostEqual(float(d["detect_conf"]), 0.6)
            self.assertAlmostEqual(float(d["presence_conf"]), 0.5)
            self.assertAlmostEqual(float(d["tracking_conf"]), 0.5)
            self.assertEqual(len(d["ts"]), 12)
            self.assertFalse(bool(d["partial"]))
            self.assertAlmostEqual(float(d["ts"][0]), 0.0)
            self.assertTrue(np.all(np.diff(d["ts"]) > 0))
            self.assertTrue(bool(d["det"].all()))
            self.assertAlmostEqual(float(d["lm"][0, 0, 0]), 0.5)
            self.assertAlmostEqual(float(d["lmw"][0, 0, 0]), 0.5)
            self.assertEqual(int(d["count"][3]), 2)
            self.assertTrue(bool(d["click"][5]))
            self.assertFalse(bool(d["click"][8]))
            self.assertEqual(tuple(d["flags"].shape), (12, 4))
            self.assertEqual(tuple(d["angles"].shape), (12, 4))
            self.assertEqual(tuple(d["lm"].shape), (12, 21, 2))
            self.assertEqual(tuple(d["lmw"].shape), (12, 21, 3))
            self.assertEqual(tuple(d["contacts"].shape), (12, campad.MAX_CONTACTS, 2))
            self.assertAlmostEqual(float(d["contacts"][3, 0, 0]), 10.0)
            self.assertTrue(np.isnan(d["contacts"][0, 0, 0]))
            self.assertAlmostEqual(float(d["pinch"][3]), 0.5)
            self.assertAlmostEqual(float(d["palm"][3]), 1.5)
            self.assertTrue(np.all(d["n_hands"] == 1))
            self.assertTrue(np.all(d["hand_i"] == 0))
            self.assertTrue(all(str(x) == "Right" for x in d["hand_label"]))
            self.assertTrue(np.allclose(d["hand_score"], 0.9, atol=1e-5))
            self.assertEqual(tuple(d["hand_centres"].shape), (12, 4))
            self.assertAlmostEqual(float(d["hand_centres"][0, 0]), 0.5, places=5)
            self.assertAlmostEqual(float(d["hand_centres"][0, 1]), 0.5, places=5)
            self.assertTrue(np.isnan(d["hand_centres"][0, 2]))
            self.assertTrue(np.isnan(d["hand_centres"][0, 3]))
            self.assertEqual(tuple(d["raw_lm"].shape), (12, 21, 2))
            self.assertEqual(d["raw_lm"].dtype, np.dtype("float16"))
            self.assertAlmostEqual(float(d["raw_lm"][0, 0, 0]), 0.5, places=3)
            self.assertTrue(bool(d["raw_accepted"].all()))
            import json
            cst = json.loads(str(d["constants"]))
            self.assertEqual(cst["ANGLE_OFF"], campad.ANGLE_OFF)
            self.assertEqual(cst["TOUCHDOWN_SETTLE"], campad.TOUCHDOWN_SETTLE)
            self.assertTrue(cst["INDEX_REQUIRED_TOUCHDOWN"])
        txt = out.getvalue()
        self.assertIn("count 0 -> 2", txt)
        self.assertIn("press", txt)
        self.assertIn("release", txt)
        self.assertIn("count 2 -> 0", txt)
        self.assertNotIn("contacts:", txt)
        # only changes are printed: 12 frames -> a handful of lines
        self.assertLessEqual(len(txt.strip().splitlines()), 4)

    def test_abnormal_end_writes_partial_file(self):
        path = os.path.join(self.tmp.name, "live_9.npz")
        log = campad.LiveLogger(path)
        for k in range(3):
            log.add(100.0 + 0.03 * k, None, None, [False] * 4, [0.0] * 4,
                    0.1, 1.0, 0, False, [])
        ok, info = log.close(ok=False)
        self.assertTrue(ok, info)
        part = os.path.join(self.tmp.name, "live_9_partial.npz")
        self.assertTrue(os.path.exists(part))
        self.assertFalse(os.path.exists(path))
        with np.load(part, allow_pickle=False) as d:
            self.assertTrue(bool(d["partial"]))
            self.assertEqual(len(d["ts"]), 3)
            self.assertTrue(np.all(d["n_hands"] == 0))
            self.assertTrue(np.all(d["hand_i"] == -1))
            self.assertTrue(all(str(x) == "" for x in d["hand_label"]))
            self.assertTrue(np.all(np.isnan(d["hand_score"])))
            self.assertTrue(np.all(np.isnan(d["hand_centres"])))
            self.assertTrue(np.all(np.isnan(d["raw_lm"])))
            self.assertFalse(bool(d["raw_accepted"].any()))

    def test_raw_hand_fields_roundtrip_and_float16(self):
        path = os.path.join(self.tmp.name, "live_raw.npz")
        raw = [(0.1234 + 0.01 * i, 0.5678 - 0.01 * i) for i in range(21)]
        log = campad.LiveLogger(path)
        log.add(0.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [],
                raw_lm=raw, raw_accepted=False)
        log.add(1.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [],
                raw_lm=raw, raw_accepted=True)
        log.add(2.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)
        with np.load(path, allow_pickle=False) as d:
            self.assertEqual(d["raw_lm"].dtype, np.dtype("float16"))
            self.assertAlmostEqual(float(d["raw_lm"][0, 0, 0]), 0.1234, places=3)
            self.assertAlmostEqual(float(d["raw_lm"][0, 20, 1]), 0.3678, places=3)
            self.assertEqual(d["raw_accepted"].tolist(), [False, True, False])
            self.assertTrue(np.isnan(d["raw_lm"][2]).all())

    def test_best_raw_hand_ignores_roi_and_uses_score(self):
        res = _result([(-0.5, 0.0, 0.99), (0.0, 0.0, 0.5)])
        raw, idx = campad.best_raw_hand(res)
        self.assertEqual(idx, 0)
        out_x = _hand_at(-0.5, 0.0)[0].x
        self.assertAlmostEqual(raw[0][0], out_x)
        # The normal picker rejects hand 0 outside the ROI and picks hand 1.
        picked, pidx = campad.pick_hand(res)
        self.assertEqual(pidx, 1)
        self.assertIsNotNone(picked)

    def test_hand_identity_roundtrip(self):
        path = os.path.join(self.tmp.name, "live_identity.npz")
        log = campad.LiveLogger(path)
        log.add(0.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [],
                n_hands=2, hand_i=1, hand_label="Left", hand_score=0.77,
                hand_centres=[0.2, 0.3, 0.7, 0.8])
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)
        with np.load(path, allow_pickle=False) as d:
            self.assertEqual(int(d["n_hands"][0]), 2)
            self.assertEqual(int(d["hand_i"][0]), 1)
            self.assertEqual(str(d["hand_label"][0]), "Left")
            self.assertAlmostEqual(float(d["hand_score"][0]), 0.77, places=4)
            self.assertTrue(np.allclose(d["hand_centres"][0], [0.2, 0.3, 0.7, 0.8],
                                        atol=1e-6))

    def test_flush_every_interval(self):
        path = os.path.join(self.tmp.name, "live_7.npz")
        now = [0.0]
        log = campad.LiveLogger(path, flush_s=10.0, clock=lambda: now[0])
        log.add(0.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        self.assertIsNone(log.maybe_flush())
        part = os.path.join(self.tmp.name, "live_7_partial.npz")
        self.assertFalse(os.path.exists(part))
        now[0] = 9.9
        log.add(9.9, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        self.assertIsNone(log.maybe_flush())
        now[0] = 10.1
        log.add(10.1, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        res = log.maybe_flush()
        self.assertEqual(res, ("queued", path))
        log.add(10.2, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        log._wait_worker()
        self.assertTrue(os.path.exists(part))
        with np.load(part, allow_pickle=False) as d:
            self.assertTrue(bool(d["partial"]))
            self.assertEqual(len(d["ts"]), 3, "background flush saves the frame snapshot")
        self.assertEqual(len(log.flush_ms), 1)
        now[0] = 20.5
        log.add(20.5, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        res = log.maybe_flush()
        self.assertEqual(res, ("queued", path))
        log._wait_worker()
        with np.load(part, allow_pickle=False) as d:
            self.assertEqual(len(d["ts"]), 5)
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)
        self.assertTrue(os.path.exists(path))
        with np.load(path, allow_pickle=False) as d:
            self.assertEqual(len(d["ts"]), 5)
            self.assertFalse(bool(d["partial"]))

    def test_background_flush_does_not_wait_for_the_write(self):
        path = os.path.join(self.tmp.name, "live_8.npz")
        now = [0.0]
        log = campad.LiveLogger(path, flush_s=10.0, clock=lambda: now[0])
        log.add(0.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        now[0] = 11.0
        log.add(11.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        t0 = time.perf_counter()
        res = log.maybe_flush()
        dt = time.perf_counter() - t0
        self.assertEqual(res, ("queued", path))
        self.assertLess(dt, 0.020, "maybe_flush only starts a thread")
        log._wait_worker()
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)

    def test_close_saves_with_load_back_check(self):
        path = os.path.join(self.tmp.name, "live_6.npz")
        log = campad.LiveLogger(path)
        log.add(0.0, None, None, [False] * 4, [0.0] * 4, 0.1, 1.0, 0, False, [])
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)
        self.assertEqual(info, path)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "live_6_save_failed.npz")))

    def test_with_hand_landmarks_and_world(self):
        path = os.path.join(self.tmp.name, "live_5.npz")
        log = campad.LiveLogger(path)
        lm = [(0.5, 0.5)] * 21
        lmw = [(0.0, 0.0, 0.0)] * 21
        log.add(50.0, lm, lmw, [True, False, False, False], [10.0, 80, 80, 80],
                0.12, 1.4, 1, False, [(5.0, 6.0)])
        ok, _ = log.close(ok=True)
        self.assertTrue(ok)
        with np.load(path, allow_pickle=False) as d:
            self.assertTrue(bool(d["det"][0]))
            self.assertAlmostEqual(float(d["lm"][0, 0, 0]), 0.5)
            self.assertAlmostEqual(float(d["lmw"][0, 0, 0]), 0.0)
            self.assertTrue(bool(d["flags"][0, 0]))

    def test_max_contacts_caps_emitted_contacts(self):
        path = os.path.join(self.tmp.name, "live_10.npz")
        log = campad.LiveLogger(path)
        pad = FakePad()
        engine = ScriptedFourEngine()
        campad.run_loop(FakeCap(), FakeLandmarker(), pad, clock=_tick_clock(),
                        log=log, log_events=True, max_frames=4, engine=engine,
                        max_contacts=2)
        ok, info = log.close(ok=True)
        self.assertTrue(ok, info)
        self.assertEqual([len(c) for c, _ in pad.seen], [2, 2, 2, 2])
        with np.load(path, allow_pickle=False) as d:
            self.assertEqual(d["count"].tolist(), [2, 2, 2, 2])
            self.assertEqual(float(d["contacts"][0, 1, 0]), 2.0)
            self.assertTrue(np.isnan(d["contacts"][0, 2, 0]))

    def test_max_contacts_default_four(self):
        path = os.path.join(self.tmp.name, "live_11.npz")
        log = campad.LiveLogger(path)
        pad = FakePad()
        campad.run_loop(FakeCap(), FakeLandmarker(), pad, clock=_tick_clock(),
                        log=log, max_frames=3, engine=ScriptedFourEngine())
        ok, _ = log.close(ok=True)
        self.assertTrue(ok)
        self.assertEqual([len(c) for c, _ in pad.seen], [4, 4, 4])

    def test_live_log_path_unique(self):
        p1 = campad.live_log_path()
        self.assertRegex(os.path.basename(p1), r"^live_\d+\.npz$")
        self.assertEqual(os.path.dirname(p1), self.tmp.name)
        open(os.path.join(self.tmp.name, os.path.basename(p1)), "w").close()
        p2 = campad.live_log_path()
        self.assertNotEqual(p1, p2)

    def test_sticky_picker_keeps_chosen_hand_when_other_enters(self):
        picker = campad.StickyHandPicker()
        lm, hi = picker.pick(_result([(0.0, 0.0, 0.9)]))
        self.assertEqual(hi, 0)
        res = _result([(0.0, 0.0, 0.5), (0.6, 0.0, 0.99)])
        self.assertEqual(campad.pick_hand(res)[1], 1)
        lm, hi = picker.pick(res)
        self.assertEqual(hi, 0)
        self.assertEqual(picker.absent, 0)

    def test_sticky_picker_lost_hand_short_gap_keeps_hand(self):
        picker = campad.StickyHandPicker()
        picker.pick(_result([(0.0, 0.0, 0.9)]))
        for _ in range(5):
            lm, hi = picker.pick(_result([]))
            self.assertIsNone(lm)
            self.assertIsNone(hi)
        lm, hi = picker.pick(_result([(0.05, 0.0, 0.9)]))
        self.assertEqual(hi, 0)
        self.assertEqual(picker.absent, 0)

    def test_sticky_picker_switches_after_ten_absent_frames(self):
        picker = campad.StickyHandPicker()
        picker.pick(_result([(0.0, 0.0, 0.9)]))
        for k in range(9):
            lm, hi = picker.pick(_result([(0.6, 0.0, 0.99)]))
            self.assertIsNone(lm, "frame %d should still wait" % k)
            self.assertIsNone(hi)
        lm, hi = picker.pick(_result([(0.6, 0.0, 0.99)]))
        self.assertEqual(hi, 0)              # new result has one hand, index 0
        self.assertIsNotNone(lm)
        self.assertAlmostEqual(lm[0][0], _hand_at(0.6, 0.0)[0].x)

    def test_sticky_picker_clears_after_ten_absent_frames_no_hand(self):
        picker = campad.StickyHandPicker()
        picker.pick(_result([(0.0, 0.0, 0.9)]))
        for _ in range(10):
            lm, hi = picker.pick(_result([]))
            self.assertIsNone(lm)
            self.assertIsNone(hi)
        self.assertIsNone(picker.last_centre)
        lm, hi = picker.pick(_result([(0.6, 0.0, 0.9)]))
        self.assertEqual(hi, 0)

    def test_sticky_picker_radius_boundary(self):
        picker = campad.StickyHandPicker()
        picker.pick(_result([(0.0, 0.0, 0.9)]))
        lm, hi = picker.pick(_result([(0.24, 0.0, 0.5), (0.7, 0.0, 0.99)]))
        self.assertEqual(hi, 0)
        picker2 = campad.StickyHandPicker()
        picker2.pick(_result([(0.0, 0.0, 0.9)]))
        lm, hi = picker2.pick(_result([(0.26, 0.0, 0.5)]))
        self.assertIsNone(lm)
        self.assertIsNone(hi)

    def test_replay_sticky_hand(self):
        nan = float("nan")
        centres = np.array([
            [0.0, 0.0, nan, nan],
            [0.0, 0.0, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
            [nan, nan, 0.6, 0.0],
        ])
        default = np.array([0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
        out = campad.replay_sticky_hand(centres, default)
        self.assertEqual(out[:2], [0, 0])
        self.assertEqual(out[2:11], [-1] * 9)
        self.assertEqual(out[11], 1)
        centres2 = np.array([
            [0.0, 0.0, nan, nan],
            [nan, nan, nan, nan],
            [nan, nan, nan, nan],
            [nan, nan, nan, nan],
            [nan, nan, nan, nan],
            [nan, nan, nan, nan],
            [0.05, 0.0, nan, nan],
        ])
        default2 = np.array([0, -1, -1, -1, -1, -1, 0])
        self.assertEqual(campad.replay_sticky_hand(centres2, default2),
                         [0, -1, -1, -1, -1, -1, 0])

    def test_run_loop_sticky_hand_keeps_first_hand(self):
        for sticky in (False, True):
            path = os.path.join(self.tmp.name, "live_sticky_%s.npz" % sticky)
            log = campad.LiveLogger(path)
            eng = RecordEngine()
            campad.run_loop(FakeCap(), TwoHandLandmarker(), FakePad(),
                            clock=_tick_clock(), log=log, max_frames=3,
                            engine=eng, sticky=sticky)
            ok, info = log.close(ok=True)
            self.assertTrue(ok, info)
            x0 = _hand_at(0.0, 0.0)[0].x
            x1 = _hand_at(0.6, 0.0)[0].x
            self.assertEqual(eng.xs[0], x0)
            if sticky:
                self.assertEqual(eng.xs[1], x0)
                self.assertEqual(eng.xs[2], x0)
            else:
                self.assertEqual(eng.xs[1], x1)
                self.assertEqual(eng.xs[2], x1)


if __name__ == "__main__":
    unittest.main()
