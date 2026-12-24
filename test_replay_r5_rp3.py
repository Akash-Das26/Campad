"""Offline tests for replay_r5_rp3.py with a fake engine (no camera)."""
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
        json.dump(dict(script_version=3, started=1000.0, partial=False,
                       cues=cues), fh)


def frames_from_clicks(true_frames, n=120):
    return [(1, k in true_frames, [False] * 4) for k in range(n)]


# default: T1 long 2..8 + singles 10,12,14,16,18 (6 presses); T2 25,27,29,31,33,35 (6);
# T4 75 (1). Default re-presses gap < 0.5 s: 10.
DEFAULT_TRUE = set(range(2, 9)) | {10, 12, 14, 16, 18, 25, 27, 29, 31, 33, 35, 75}


class TestReplayR5Rp3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "live.npz")
        self.cues = os.path.join(self.tmp.name, "cues.json")
        make_log(self.log, frames_from_clicks(DEFAULT_TRUE))
        make_cues(self.cues, answer=dict(n=6, text="6"))
        self.data = replay_armed.load_log(self.log)
        self.cues_data = replay_armed.load_cues(self.cues)

    def _factory(self, r5_true, rp3_true):
        default = frames_from_clicks(DEFAULT_TRUE)
        r5 = frames_from_clicks(r5_true)
        rp3 = frames_from_clicks(rp3_true)

        def factory():
            class E(FakeEngine):
                frames = default
                if (campad.PINCH_ON == replay_r5_rp3.R5_PINCH_ON
                        and campad.PINCH_RELEASE_FRAMES == 1):
                    frames = r5
                elif (campad.PINCH_RELEASE_FRAMES == replay_r5_rp3.RP3_RELEASE_FRAMES
                      and campad.PINCH_ON == 0.24):
                    frames = rp3
            return E()
        return factory

    def _eval(self, r5_true=None, rp3_true=None, cands=("R5", "RP3")):
        r5_true = DEFAULT_TRUE if r5_true is None else r5_true
        rp3_true = DEFAULT_TRUE if rp3_true is None else rp3_true
        return replay_r5_rp3.evaluate(
            self.data, self.cues_data, candidates=cands,
            engine_factory=self._factory(r5_true, rp3_true))

    def _val(self, ev, cand):
        return next(r for r in ev["values"] if r["candidate"] == cand)

    def test_r5_supported_when_removes_all_phantom_and_keeps_t1(self):
        r5 = DEFAULT_TRUE - {25, 27, 29, 31, 33, 35, 75}
        ev = self._eval(r5_true=r5, cands=("R5",))
        self.assertTrue(ev["valid"]["valid"])
        r = self._val(ev, "R5")
        self.assertEqual(r["t24_default"], 7)
        self.assertEqual(r["t24_new"], 0)
        self.assertEqual(r["t1_new"], 6)
        self.assertTrue(r["cond_a"])
        self.assertTrue(r["cond_b"])
        self.assertTrue(r["supported"])
        text = replay_r5_rp3.report(self.log, ev)
        self.assertIn("SUPPORTED (pre-registered rule): YES", text)
        self.assertIn("burst 49.15-49.75 s before", text)

    def test_r5_not_supported_when_removes_too_few(self):
        r5 = DEFAULT_TRUE - {25, 27, 29}          # 3 of 7 = 42.9% < 50%
        ev = self._eval(r5_true=r5, cands=("R5",))
        r = self._val(ev, "R5")
        self.assertFalse(r["cond_a"])
        self.assertFalse(r["supported"])

    def test_r5_not_supported_when_t1_below_threshold(self):
        r5 = DEFAULT_TRUE - {25, 27, 29, 31, 33, 35, 75, 10, 12, 14}
        ev = self._eval(r5_true=r5, cands=("R5",))
        r = self._val(ev, "R5")
        self.assertEqual(r["t1_new"], 3)          # threshold 0.90*6-1 = 4.4
        self.assertFalse(r["cond_b"])
        self.assertFalse(r["supported"])

    def test_rp3_supported_when_all_conditions_hold(self):
        rp3 = set(range(2, 9)) | {12, 14, 18}
        ev = self._eval(rp3_true=rp3, cands=("RP3",))
        r = self._val(ev, "RP3")
        self.assertEqual(r["repress_default"], 10)
        self.assertEqual(r["repress_new"], 3)      # 70% fall
        self.assertTrue(r["cond_repress"])
        self.assertEqual(r["t1_new"], 4)
        self.assertTrue(r["cond_range"])
        self.assertTrue(r["long_ok"])
        self.assertTrue(r["supported"])
        text = replay_r5_rp3.report(self.log, ev)
        self.assertIn("SUPPORTED (pre-registered rule): YES", text)
        self.assertIn("added release latency", text)

    def test_rp3_not_supported_when_repress_fall_too_small(self):
        rp3 = DEFAULT_TRUE - {25, 27, 29, 31, 33, 35, 75}   # 5 of 10 = 50%
        ev = self._eval(rp3_true=rp3, cands=("RP3",))
        r = self._val(ev, "RP3")
        self.assertFalse(r["cond_repress"])
        self.assertFalse(r["supported"])

    def test_rp3_not_supported_when_t1_out_of_range(self):
        rp3 = set(range(2, 9)) | {10, 18}         # T1 = 3, range 4..9 fails
        ev = self._eval(rp3_true=rp3, cands=("RP3",))
        r = self._val(ev, "RP3")
        self.assertEqual(r["t1_new"], 3)
        self.assertFalse(r["cond_range"])
        self.assertFalse(r["supported"])

    def test_rp3_long_press_split_fails(self):
        rp3 = set(range(2, 5)) | set(range(6, 9)) | {10, 14, 18}
        ev = self._eval(rp3_true=rp3, cands=("RP3",))
        r = self._val(ev, "RP3")
        self.assertFalse(r["long_ok"])
        self.assertIn("split", [x[3] for x in r["long_res"]])
        self.assertFalse(r["supported"])

    def test_rp3_release_latency_is_measured(self):
        rp3 = (set(range(2, 10)) | {12, 14, 16, 18})
        ev = self._eval(rp3_true=rp3, cands=("RP3",))
        r = self._val(ev, "RP3")
        self.assertTrue(any(abs(x - 100.0) < 1e-6 for x in r["latency"]))
        self.assertIn("p50=", replay_r5_rp3.report(self.log, ev))

    def test_invalid_default_replay_reports_no_claim(self):
        make_log(self.log, [(1, True, [False] * 4)] * 120)
        data = replay_armed.load_log(self.log)
        ev = replay_r5_rp3.evaluate(
            data, self.cues_data,
            engine_factory=self._factory(DEFAULT_TRUE, DEFAULT_TRUE))
        self.assertFalse(ev["valid"]["valid"])
        self.assertFalse(any(r["supported"] for r in ev["values"]))
        self.assertIn("INVALID replay; no claim", replay_r5_rp3.report(self.log, ev))

    def test_non_tasks_cues_are_descriptive_only(self):
        make_cues(self.cues, answer=dict(n=6, text="6"),
                  kinds=("OUT", "OUT", "OUT", "OUT"))
        ev = replay_r5_rp3.evaluate(
            self.data, replay_armed.load_cues(self.cues),
            engine_factory=self._factory(DEFAULT_TRUE - {25, 27}, DEFAULT_TRUE))
        self.assertFalse(ev["is_tasks"])
        self.assertFalse(any(r["supported"] for r in ev["values"]))
        self.assertIn("descriptive only", replay_r5_rp3.report(self.log, ev))

    def test_cli(self):
        make_log(self.log, [(0, False, [False] * 4)] * 120)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay_r5_rp3.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 0)
        self.assertIn("R5 (PINCH_ON = 0.20", out.getvalue())
        self.assertIn("RP3 (PINCH_RELEASE_FRAMES = 3", out.getvalue())


if __name__ == "__main__":
    unittest.main()
