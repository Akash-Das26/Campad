#!/usr/bin/env python3
"""Foreshortening gate test on the saved guided session (one person, one session).

The frames come from ~/.local/share/campad/recordings/guided_1797348807/frames.npz.
The test is skipped when that file is not on this machine.

    .venv/bin/python -m unittest test_foreshorten -v
"""
import os
import unittest

import numpy as np

import campad

GUIDED = os.path.join(campad.REC_DIR, "guided_1797348807", "frames.npz")
ASPECT = campad.CAM_W / campad.CAM_H


def palm_ratio(lm):
    p = [(x * ASPECT, y) for x, y in lm]
    return campad.dist(p[0], p[9]) / max(campad.dist(p[5], p[17]), 1e-9)


def replay(lm, ts, gate):
    """Run a fresh engine over the frames; returns [(n, click, pinched, gate_ok)]."""
    old = campad.FORESHORTEN_GATE
    campad.FORESHORTEN_GATE = gate
    try:
        eng = campad.GestureEngine(ASPECT)
        out = []
        for frame, t in zip(lm, ts):
            pts = [(float(x), float(y)) for x, y in frame]
            c, click, _info = eng.update(pts, float(t))
            out.append((len(c), bool(click), bool(eng.pinched), eng._foreshort_ok()))
        return out
    finally:
        campad.FORESHORTEN_GATE = old


@unittest.skipUnless(os.path.exists(GUIDED), "guided session frames not on this machine")
class TestForeshorteningGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = np.load(GUIDED, allow_pickle=False)
        cls.t, cls.pix, cls.n, cls.lm = d["t"], d["pose_ix"], d["n"], d["lm"]
        cls.lens = np.where((cls.pix == 7) & (cls.t <= 0.98))[0]   # clean pointing-at-lens frames
        cls.pinch_one = np.where((cls.pix == 5) & (cls.n == 1))[0]

    def test_default_is_off(self):
        self.assertFalse(campad.FORESHORTEN_GATE)
        self.assertEqual(campad.FORESHORTEN_MIN, 1.0)

    def test_gate_blocks_the_pointing_at_lens_frames(self):
        r = np.array([palm_ratio(self.lm[k]) for k in self.lens])
        self.assertLess(r.max(), campad.FORESHORTEN_MIN)
        out = replay(self.lm[self.lens], self.t[self.lens], gate=True)
        self.assertTrue(all(not gate_ok for _n, _c, _p, gate_ok in out))
        self.assertFalse(any(pinched for _n, _c, pinched, _g in out))
        self.assertFalse(any(click for _n, click, _p, _g in out))

    def test_gate_passes_every_real_pinch_frame(self):
        r = np.array([palm_ratio(self.lm[k]) for k in self.pinch_one])
        self.assertGreaterEqual(r.min(), campad.FORESHORTEN_MIN)
        ks = np.where(self.pix == 5)[0]                 # whole pinch pose
        off = replay(self.lm[ks], self.t[ks], gate=False)
        on = replay(self.lm[ks], self.t[ks], gate=True)
        self.assertEqual([o[0] for o in off], [o[0] for o in on])
        self.assertEqual([o[1] for o in off], [o[1] for o in on])
        clicks = [o[1] for o in on]
        self.assertGreater(sum(clicks), 0)
        # every steady pinch frame (n == 1) is allowed through the gate
        n_one = [o for o in on if o[0] == 1]
        self.assertTrue(all(gate_ok for _n, _c, _p, gate_ok in n_one))

    def test_gate_blocks_a_pinch_held_on_a_lens_frame(self):
        # force the state: pinch a real pinch frame start, then feed a lens frame
        old = campad.FORESHORTEN_GATE
        campad.FORESHORTEN_GATE = False
        try:
            eng = campad.GestureEngine(ASPECT)
        finally:
            campad.FORESHORTEN_GATE = old
        # synthetic lens frame: use a saved one; a fresh engine with the gate on
        # must not be able to start a pinch there even with a pinch distance < PINCH_ON
        frame = [(float(x), float(y)) for x, y in self.lm[self.lens[0]]]
        eng = campad.GestureEngine(ASPECT)
        eng.palm_ratio = palm_ratio(frame)
        eng._quiet = lambda t: True
        campad.FORESHORTEN_GATE = True
        try:
            eng._update_pinch([1.0, 0.0, 0.0, 0.0], [False] * 4, 0.10, 0.0)
            eng._update_pinch([1.0, 0.0, 0.0, 0.0], [False] * 4, 0.10, 0.1)
            self.assertFalse(eng.pinched)
        finally:
            campad.FORESHORTEN_GATE = old


if __name__ == "__main__":
    unittest.main()
