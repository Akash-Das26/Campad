"""Offline tests for replay_r5_rp3.py (R5 only; RP3 dropped)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import numpy as np

import campad
import replay_armed
import replay_r5_rp3


class FakeEngine:
    frames = []

    def __init__(self):
        self.i = 0
        self.pinched = False

    def update(self, lm, t):
        n, click, flags = self.frames[self.i]
        self.i += 1
        self.pinched = bool(click)
        return [((0.0, 0.0))] * n, bool(click), {"flags": list(flags)}


def make_log(path, frames):
    n = len(frames)
    ts = np.arange(n, dtype=float) * 0.1
    np.savez(path, started=np.float64(1000.0), ts=ts,
             hand_i=np.full(n, -1, dtype=int),
             lm=np.full((n, 21, 2), np.nan),
             count=np.array([f[0] for f in frames], dtype=int),
             click=np.array([f[1] for f in frames], dtype=bool),
             flags=np.array([f[2] for f in frames], dtype=bool))


def make_cues(path, answer=None, kinds=("T1 CLICK", "T2 NO-CLICK",
                                        "T3 NATURAL", "T4 REST")):
    cues = [
        dict(cue_id=1, type=kinds[0], text="t1", start=1000.0, end=1002.0, expect={}),
        dict(cue_id=2, type=kinds[1], text="t2", start=1002.0, end=1004.0, expect={}),
        dict(cue_id=3, type=kinds[2], text="t3", start=1004.0, end=1007.0, expect={}),
        dict(cue_id=4, type=kinds[3], text="t4", start=1007.0, end=1011.0, expect={}),
    ]
    if answer is not None:
        cues[0]["answer"] = answer
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(dict(script_version=4, started=1000.0, partial=False,
                       cues=cues), fh)


def frames_from_clicks(true_frames, n=120):
    return [(1, k in true_frames, [False] * 4) for k in range(n)]


# default: T1 long 2..8 + singles 10,12,14,16,18 (6 presses); T2 25,27,29,31,33,35 (6);
# T4 75 (1).
DEFAULT_TRUE = set(range(2, 9)) | {10, 12, 14, 16, 18, 25, 27, 29, 31, 33, 35, 75}


class TestReplayR5(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "live.npz")
        self.cues = os.path.join(self.tmp.name, "cues.json")
        make_log(self.log, frames_from_clicks(DEFAULT_TRUE))
        make_cues(self.cues, answer=dict(n=6, text="6"))
        self.data = replay_armed.load_log(self.log)
        self.cues_data = replay_armed.load_cues(self.cues)

    def _factory(self, r5_true):
        default = frames_from_clicks(DEFAULT_TRUE)
        r5 = frames_from_clicks(r5_true)

        def factory():
            class E(FakeEngine):
                frames = default
                if (campad.PINCH_ON == replay_r5_rp3.R5_PINCH_ON
                        and campad.PINCH_RELEASE_FRAMES == 1
                        and campad.CLICK_FOLLOWS_PINCH is False):
                    frames = r5
            return E()
        return factory

    def _eval(self, r5_true, cues_data=None, data=None):
        return replay_r5_rp3.evaluate(
            data or self.data, cues_data or self.cues_data,
            engine_factory=self._factory(r5_true))

    def test_default_is_false_and_rp3_is_dropped(self):
        self.assertFalse(campad.CLICK_FOLLOWS_PINCH)
        self.assertEqual(replay_r5_rp3.CANDIDATES, ("R5",))

    def test_r5_supported_when_removes_all_phantom_and_keeps_t1(self):
        r5 = DEFAULT_TRUE - {25, 27, 29, 31, 33, 35, 75}
        ev = self._eval(r5)
        self.assertTrue(ev["valid"]["valid"])
        r = ev["values"][0]
        self.assertEqual(r["t24_default"], 7)
        self.assertEqual(r["t24_new"], 0)
        self.assertEqual(r["t1_new"], 6)
        self.assertTrue(r["cond_a"])
        self.assertTrue(r["cond_b"])
        self.assertTrue(r["supported"])
        text = replay_r5_rp3.report(self.log, ev)
        self.assertIn("SUPPORTED (pre-registered rule): YES", text)
        self.assertIn("burst 49.15-49.75 s before", text)
        self.assertIn("RP3 was NOT SUPPORTED", text)

    def test_r5_not_supported_when_removes_too_few(self):
        r5 = DEFAULT_TRUE - {25, 27, 29}          # 3 of 7 = 42.9% < 50%
        ev = self._eval(r5)
        r = ev["values"][0]
        self.assertFalse(r["cond_a"])
        self.assertFalse(r["supported"])

    def test_r5_not_supported_when_t1_below_threshold(self):
        r5 = DEFAULT_TRUE - {25, 27, 29, 31, 33, 35, 75, 10, 12, 14}
        ev = self._eval(r5)
        r = ev["values"][0]
        self.assertEqual(r["t1_new"], 3)          # threshold 0.90*6-1 = 4.4
        self.assertFalse(r["cond_b"])
        self.assertFalse(r["supported"])

    def test_invalid_default_replay_reports_no_claim(self):
        make_log(self.log, [(1, True, [False] * 4)] * 120)
        data = replay_armed.load_log(self.log)
        ev = replay_r5_rp3.evaluate(
            data, self.cues_data, engine_factory=self._factory(DEFAULT_TRUE))
        self.assertFalse(ev["valid"]["valid"])
        self.assertFalse(any(r["supported"] for r in ev["values"]))
        self.assertIn("INVALID replay; no claim", replay_r5_rp3.report(self.log, ev))

    def test_non_tasks_cues_are_descriptive_only(self):
        make_cues(self.cues, answer=dict(n=6, text="6"),
                  kinds=("OUT", "OUT", "OUT", "OUT"))
        ev = replay_r5_rp3.evaluate(
            self.data, replay_armed.load_cues(self.cues),
            engine_factory=self._factory(DEFAULT_TRUE - {25, 27}))
        self.assertFalse(ev["is_tasks"])
        self.assertFalse(any(r["supported"] for r in ev["values"]))
        self.assertIn("descriptive only", replay_r5_rp3.report(self.log, ev))

    def test_r5_t5_support_rule(self):
        n = 160
        default_true = ({10, 11} | {25, 26} | {60, 61}
                        | {80, 85, 100, 105, 120, 125})
        r5_true = {10, 11} | {80, 85, 100, 105}       # T2/T4 gone, T5 4 of 6
        log = os.path.join(self.tmp.name, "live_t5.npz")
        cues = os.path.join(self.tmp.name, "cues_t5.json")
        make_log(log, frames_from_clicks(default_true, n=n))
        cl = [
            dict(cue_id=1, type="T1 CLICK", text="t1", start=1000.0, end=1002.0,
                 expect={}, phases=[], answer=dict(n=2, text="2")),
            dict(cue_id=2, type="T2 NO-CLICK", text="t2", start=1002.0, end=1004.0,
                 expect={}, phases=[]),
            dict(cue_id=3, type="T3 NATURAL", text="t3", start=1004.0, end=1005.0,
                 expect={}, phases=[]),
            dict(cue_id=4, type="T4 REST", text="t4", start=1005.0, end=1006.0,
                 expect={}, phases=[]),
            dict(cue_id=5, type="T5 DOUBLE-CLICK", text="t5", start=1006.0,
                 end=1016.0, expect={},
                 phases=[dict(text="GET READY", duration=1.0,
                              start=1006.0, end=1007.0),
                         dict(text="DOUBLE-CLICK", duration=60.0,
                              start=1007.0, end=1016.0)],
                 answer=dict(n=3, text="3")),
        ]
        with open(cues, "w", encoding="utf-8") as fh:
            json.dump(dict(script_version=4, started=1000.0, partial=False,
                           cues=cl), fh)
        default = frames_from_clicks(default_true, n=n)
        r5 = frames_from_clicks(r5_true, n=n)

        def factory():
            class E(FakeEngine):
                frames = default
                if campad.PINCH_ON == replay_r5_rp3.R5_PINCH_ON:
                    frames = r5
            return E()
        data = replay_armed.load_log(log)
        cd = replay_armed.load_cues(cues)
        ev = replay_r5_rp3.evaluate(data, cd, engine_factory=factory)
        r = ev["values"][0]
        self.assertEqual(r["t5"]["n_presses"], 4)
        self.assertEqual(r["t5"]["intended"], 6)
        self.assertEqual(r["t5"]["pairs"], [(80, 85, 0.5), (100, 105, 0.5)])
        self.assertEqual(r["t5"]["threshold"], 4.4)
        self.assertFalse(r["cond_t5"])             # 4 < 4.4
        self.assertFalse(r["supported"])
        text = replay_r5_rp3.report(log, ev)
        self.assertIn("T5 support rule (>= 0.90*(2*N5) - 1", text)

    def test_cli(self):
        make_log(self.log, [(0, False, [False] * 4)] * 120)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay_r5_rp3.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 0)
        self.assertIn("R5 (PINCH_ON = 0.20", out.getvalue())
        self.assertNotIn("RP3 (PINCH_RELEASE_FRAMES = 3", out.getvalue())


if __name__ == "__main__":
    unittest.main()
