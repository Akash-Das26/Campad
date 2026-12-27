"""Offline tests for replay_roi.py with synthetic logs."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campad
import replay_roi

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(HERE, "tools")


def make_frames(drift_outside=0.04, jump_pad=20.0, drop=True):
    """3 accepted frames, 4 drifted frames, 3 accepted frames (contacts 1 mm)."""
    frames = []
    dt = 1.0 / 30.0
    t = 0.0
    cx, cy_in = 0.5, 0.5
    cy_out = campad.ROI[3] + drift_outside * (campad.ROI[3] - campad.ROI[1])
    # (outside, count, contact_x)
    plan = [(False, 1, 100.0), (False, 1, 100.0), (False, 1, 100.0)]
    if drop:
        counts = [1, 1, 0, 0]
    else:
        counts = [1, 1, 1, 1]
    for i, c in enumerate(counts):
        plan.append((True, c, 100.0))
    for _ in range(3):
        plan.append((False, 1, 100.0 + jump_pad))
    for outside, count, contact_x in plan:
        t += dt
        cx_use, cy_use = cx, (cy_out if outside else cy_in)
        raw = [(cx_use, cy_use)] * 21
        acc = campad.in_roi(raw)
        u = (cx_use - campad.ROI[0]) / (campad.ROI[2] - campad.ROI[0])
        v = (cy_use - campad.ROI[1]) / (campad.ROI[3] - campad.ROI[1])
        lm = raw if acc else None
        contacts = [(contact_x, 100.0)] if count > 0 else []
        frames.append(dict(t=t, lm=lm, count=count, click=False,
                           contacts=contacts, n_hands=1,
                           hand_i=0 if acc else -1,
                           hand_centres=[u, v, float("nan"), float("nan")],
                           raw=raw, acc=acc))
    return frames


def build_log(path, frames):
    log = campad.LiveLogger(path, flush_s=1e9)
    for f in frames:
        log.add(f["t"], f["lm"], None, [False] * 4, [float("nan")] * 4,
                0.5, 1.5, f["count"], f["click"], f["contacts"],
                n_hands=f["n_hands"], hand_i=f["hand_i"],
                hand_label="Right" if f["hand_i"] >= 0 else "",
                hand_score=0.9 if f["hand_i"] >= 0 else float("nan"),
                hand_centres=f["hand_centres"], raw_lm=f["raw"],
                raw_accepted=f["acc"])
    ok, info = log.close(ok=True)
    assert ok, info


class TestReplayRoi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _path(self, name="live_synth.npz"):
        return os.path.join(self.tmp.name, name)

    def test_v0_valid_and_v1_v2_recover_drifted_hand(self):
        p = self._path()
        build_log(p, make_frames(drift_outside=0.04, jump_pad=20.0))
        data = replay_roi.load(p)
        ev = replay_roi.evaluate(data)
        self.assertEqual(ev["replay"]["mismatches"], 0)
        rows = ev["rows"]
        self.assertFalse(rows["V0"]["supported"])
        self.assertGreaterEqual(rows["V0"]["lifts"], 1)
        self.assertEqual(rows["V1"]["recovered"], 4)
        self.assertEqual(rows["V1"]["lifts"], 0)
        self.assertEqual(rows["V1"]["removed_frac"], 1.0)
        self.assertTrue(rows["V1"]["jump_ok"])
        self.assertTrue(rows["V1"]["supported"])
        self.assertEqual(rows["V2"]["recovered"], 4)
        self.assertTrue(rows["V2"]["supported"])
        self.assertEqual(rows["V3"]["recovered"], 4)
        self.assertTrue(rows["V3"]["supported"])
        self.assertEqual(rows["V4"]["recovered"], 4)
        self.assertTrue(rows["V4"]["supported"])
        text = replay_roi.report(p, ev)
        self.assertIn("VALID", text)
        self.assertIn("raw_lm holds only the best raw hand", text)
        for name in ("V1", "V2", "V3", "V4"):
            self.assertIn(name, text)
        self.assertIn("V3/V4 = V0 rule on the ROI shifted down", text)

    def test_v3_v4_shifted_roi_and_roi_restored(self):
        p = self._path()
        # 0.18 ROI outside the bottom: V3 limit 0.95 + 0.02 slack = 0.97 rejects
        # (centre 0.976); V4 limit 1.00 + 0.02 slack = 1.02 accepts it.
        build_log(p, make_frames(drift_outside=0.18))
        ev = replay_roi.evaluate(replay_roi.load(p))
        rows = ev["rows"]
        self.assertEqual(rows["V1"]["recovered"], 0)
        self.assertEqual(rows["V3"]["recovered"], 0)
        self.assertEqual(rows["V4"]["recovered"], 4)
        self.assertEqual(rows["V4"]["lifts"], 0)
        self.assertTrue(rows["V4"]["supported"])
        self.assertEqual(campad.ROI, (0.15, 0.15, 0.85, 0.85))
        self.assertEqual(campad.ROI_SLACK, 0.02)

    def test_v1_rejects_beyond_005_and_jump_over_5mm_fails(self):
        p = self._path()
        build_log(p, make_frames(drift_outside=0.08, jump_pad=200.0))
        ev = replay_roi.evaluate(replay_roi.load(p))
        rows = ev["rows"]
        # 0.08 outside: V1 still rejects, V2 accepts.
        self.assertEqual(rows["V1"]["recovered"], 0)
        self.assertEqual(rows["V1"]["lifts"], rows["V0"]["lifts"])
        self.assertFalse(rows["V1"]["supported"])
        self.assertEqual(rows["V1"]["reaccept"], 1)
        self.assertGreater(rows["V1"]["jump_max"], 5.0)
        self.assertFalse(rows["V1"]["jump_ok"])
        self.assertEqual(rows["V2"]["recovered"], 4)
        self.assertEqual(rows["V2"]["lifts"], 0)
        self.assertTrue(rows["V2"]["supported"])

    def test_v0_mismatch_makes_comparison_invalid(self):
        p = self._path()
        build_log(p, make_frames(drift_outside=0.04))
        with np.load(p, allow_pickle=False) as d:
            arr = {k: d[k] for k in d.files}
        acc = arr["raw_accepted"].copy()
        acc[0] = not acc[0]
        arr["raw_accepted"] = acc
        p2 = self._path("live_bad.npz")
        np.savez(p2, **arr)
        with self.assertRaises(ValueError) as cm:
            replay_roi.evaluate(replay_roi.load(p2))
        self.assertIn("INVALID", str(cm.exception))
        out = subprocess.run([sys.executable, os.path.join(TOOLS, "replay_roi.py"),
                              p2], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 2)
        self.assertIn("INVALID", out.stdout)

    def test_old_log_without_raw_lm_is_refused(self):
        p = self._path("live_old.npz")
        np.savez(p, ts=np.arange(5, dtype=float), count=np.zeros(5, dtype=int),
                 det=np.zeros(5, dtype=bool))
        with self.assertRaises(ValueError) as cm:
            replay_roi.evaluate(replay_roi.load(p))
        self.assertIn("no 'raw_lm'", str(cm.exception))
        out = subprocess.run([sys.executable, os.path.join(TOOLS, "replay_roi.py"),
                              p], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 2)
        self.assertIn("raw_lm", out.stdout)

    def test_two_hand_frames_are_excluded_and_reported(self):
        p = self._path()
        build_log(p, make_frames(drift_outside=0.04))
        with np.load(p, allow_pickle=False) as d:
            arr = {k: d[k] for k in d.files}
        arr["n_hands"][3] = 2
        arr["hand_i"][3] = 1
        arr["raw_accepted"][3] = True
        p2 = self._path("live_two.npz")
        np.savez(p2, **arr)
        ev = replay_roi.evaluate(replay_roi.load(p2))
        self.assertEqual(int(ev["replay"]["two_hand"].sum()), 1)
        self.assertEqual(ev["replay"]["mismatches"], 0)

    def test_cli_valid_and_reuses_pick_hand(self):
        p = self._path()
        build_log(p, make_frames(drift_outside=0.04))
        out = subprocess.run([sys.executable, os.path.join(TOOLS, "replay_roi.py"),
                              p], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("VALID", out.stdout)
        self.assertIn("supported", out.stdout)
        self.assertIn("YES", out.stdout)
        self.assertIs(replay_roi.campad, campad)
        called = []
        orig = campad.pick_hand

        def spy(res):
            called.append(1)
            return orig(res)
        with mock.patch.object(campad, "pick_hand", spy):
            self.assertTrue(replay_roi.pick_in_roi([(0.5, 0.5)] * 21))
        self.assertEqual(called, [1])


if __name__ == "__main__":
    unittest.main()
