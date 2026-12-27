"""Offline tests for replay_t5.py with a fake engine (no camera)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import numpy as np

import campad
import replay_armed
import replay_t5


class FakeEngine:
    frames_by_cand = {}
    default_frames = []

    def __init__(self):
        self.i = 0
        self.pinched = False
        self.cand = "default"

    def update(self, lm, t):
        if campad.CLICK_FOLLOWS_PINCH:
            cand = "CLICK_FOLLOWS_PINCH"
        elif campad.PINCH_ON == replay_t5.R5_PINCH_ON:
            cand = "R5"
        elif campad.PINCH_MIN_HOLD_S > 0:
            cand = "PINCH_MIN_HOLD_S=%.2f" % campad.PINCH_MIN_HOLD_S
        else:
            cand = "default"
        frames = self.frames_by_cand.get(cand, self.default_frames)
        n, click, flags, pin = frames[self.i]
        self.i += 1
        self.pinched = bool(pin)
        return [((0.0, 0.0))] * n, bool(click), {"flags": list(flags)}


def make_log(path, frames):
    n = len(frames)
    ts = np.arange(n, dtype=float) * 0.1
    np.savez(path, started=np.float64(1000.0), ts=ts,
             hand_i=np.full(n, -1, dtype=int),
             lm=np.full((n, 21, 2), np.nan),
             count=np.array([f[0] for f in frames], dtype=int),
             click=np.array([f[1] for f in frames], dtype=bool),
             flags=np.array([f[2] for f in frames], dtype=bool),
             pinch=np.array([0.20] * n, dtype=float))


def make_cues(path, answer=None, with_t5=True):
    cues = [
        dict(cue_id=1, type="T1 CLICK", text="t1", start=1000.0, end=1001.0,
             expect={}, phases=[]),
        dict(cue_id=2, type="T2 NO-CLICK", text="t2", start=1001.0, end=1002.0,
             expect={}, phases=[]),
        dict(cue_id=3, type="T3 NATURAL", text="t3", start=1002.0, end=1003.0,
             expect={}, phases=[]),
        dict(cue_id=4, type="T4 REST", text="t4", start=1003.0, end=1004.0,
             expect={}, phases=[]),
    ]
    if with_t5:
        cues.append(dict(
            cue_id=5, type="T5 DOUBLE-CLICK", text="t5", start=1004.0,
            end=1014.0, expect={},
            phases=[dict(text="GET READY", duration=1.0, start=1004.0, end=1005.0),
                    dict(text="DOUBLE-CLICK", duration=60.0, start=1005.0,
                         end=1014.0)],
            answer=answer))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(dict(script_version=4, started=1000.0, partial=False,
                       cues=cues), fh)


def frames_from_clicks(presses, n=120, pinched_frames=None):
    pset = set(presses)
    pframes = pset if pinched_frames is None else set(pinched_frames)
    return [(1 if k in pset else 0, k in pset, [False] * 4, k in pframes)
            for k in range(n)]


# T5 window starts at log t=5.0 s (frame 50), ends at 14 s + 2 s reaction.
# Presses in T5: 60, 65 (gap 0.5, pair), 90, 95 (gap 0.5, pair).
DEFAULT_T5 = {60, 65, 90, 95}


class TestReplayT5(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "live.npz")
        self.cues = os.path.join(self.tmp.name, "cues.json")
        self.n = 120
        self.default = [(0, False, [False] * 4, False) for _ in range(self.n)]
        for k in DEFAULT_T5:
            self.default[k] = (1, True, [False] * 4, True)
        make_log(self.log, self.default)
        make_cues(self.cues, answer=dict(n=2, text="2"))
        self.data = replay_armed.load_log(self.log)
        self.cues_data = replay_armed.load_cues(self.cues)

    def _cand(self, changes):
        frames = [tuple(f) for f in self.default]
        for k in changes:
            n, _c, fl, pin = frames[k]
            frames[k] = (0, False, fl, pin)
        return frames

    def _eval(self, frames_by_cand):
        class E2(FakeEngine):
            default_frames = self.default
        E2.frames_by_cand = frames_by_cand

        def factory2():
            return E2()
        return replay_t5.evaluate(self.data, self.cues_data,
                                  engine_factory=factory2)

    def test_default_and_all_candidates_present(self):
        cand = self.default
        ev = self._eval({"R5": cand, "PINCH_MIN_HOLD_S=0.12": cand,
                         "PINCH_MIN_HOLD_S=0.20": cand,
                         "PINCH_MIN_HOLD_S=0.30": cand,
                         "CLICK_FOLLOWS_PINCH": cand})
        self.assertTrue(ev["valid"]["valid"])
        d = ev["default"]
        self.assertEqual(d["n_presses"], 4)
        self.assertEqual(d["n5"], 2)
        self.assertEqual(d["intended"], 4)
        self.assertEqual(d["extra"], 0)
        self.assertEqual(d["missing"], 0)
        self.assertEqual(d["n_pairs"], 2)
        self.assertEqual([x["candidate"] for x in ev["values"]],
                         ["R5", "PINCH_MIN_HOLD_S=0.12",
                          "PINCH_MIN_HOLD_S=0.20", "PINCH_MIN_HOLD_S=0.30",
                          "CLICK_FOLLOWS_PINCH"])
        self.assertEqual(d["threshold"], 0.90 * 4 - 1.0)
        self.assertIsNotNone(d["triggers"])
        self.assertTrue(all(abs(x - 0.20) < 1e-9 for x in d["triggers"]))

    def test_r5_keeps_enough_t5_presses(self):
        # 3 of 4 intended: 3 >= 0.90*4 - 1 = 2.6 -> yes
        r5 = self._cand({95})
        ev = self._eval({"R5": r5})
        r = next(x for x in ev["values"] if x["candidate"] == "R5")
        self.assertEqual(r["t5"]["n_presses"], 3)
        self.assertTrue(r["cond"])
        self.assertTrue(r["supported"])
        text = replay_t5.report(self.log, ev)
        self.assertIn("R5:", text)
        self.assertIn("T5 rule: T5 presses >= 0.90*(2*N5) - 1: yes", text)

    def test_r5_loses_too_many_t5_presses(self):
        r5 = self._cand({65, 90, 95})           # only 1 press
        ev = self._eval({"R5": r5})
        r = next(x for x in ev["values"] if x["candidate"] == "R5")
        self.assertFalse(r["cond"])
        self.assertFalse(r["supported"])

    def test_click_follows_pinch_rule(self):
        same = self.default
        ev = self._eval({"CLICK_FOLLOWS_PINCH": same})
        r = next(x for x in ev["values"]
                 if x["candidate"] == "CLICK_FOLLOWS_PINCH")
        self.assertTrue(r["cond"])
        lost = self._cand({60, 65, 90, 95})
        ev2 = self._eval({"CLICK_FOLLOWS_PINCH": lost})
        r2 = next(x for x in ev2["values"]
                  if x["candidate"] == "CLICK_FOLLOWS_PINCH")
        self.assertFalse(r2["cond"])
        self.assertFalse(r2["supported"])

    def test_no_t5_cue(self):
        make_cues(self.cues, answer=None, with_t5=False)

        class E(FakeEngine):
            default_frames = self.default
            frames_by_cand = {}
        ev = replay_t5.evaluate(self.data, replay_armed.load_cues(self.cues),
                                engine_factory=lambda: E())
        self.assertFalse(ev["has_t5"])
        self.assertEqual(ev["values"], [])
        self.assertIn("no T5 DOUBLE-CLICK cue",
                      replay_t5.report(self.log, ev))

    def test_invalid_default(self):
        make_log(self.log, [(0, False, [False] * 4, False)] * self.n)
        data = replay_armed.load_log(self.log)

        class E(FakeEngine):
            default_frames = self.default
            frames_by_cand = {}
        ev = replay_t5.evaluate(data, self.cues_data, engine_factory=lambda: E())
        self.assertFalse(ev["valid"]["valid"])
        self.assertFalse(any(r["supported"] for r in ev["values"]))
        self.assertIn("INVALID replay; no claim",
                      replay_t5.report(self.log, ev))

    def test_cli(self):
        make_log(self.log, [(0, False, [False] * 4, False)] * self.n)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay_t5.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 0)
        self.assertIn("T5 DOUBLE-CLICK replay", out.getvalue())
        self.assertIn("N5=2 (typed, not truth)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
