"""Offline tests for replay_click_follows.py with a fake engine (no camera)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import numpy as np

import campad
import replay_armed
import replay_click_follows


class FakeEngine:
    frames = []
    tracked_frames = set()

    def __init__(self):
        self.i = 0
        self.pinched = False

    def update(self, lm, t):
        n, cd, cc, pin, flags = self.frames[self.i]
        self.i += 1
        self.pinched = bool(pin)
        click = cc if campad.CLICK_FOLLOWS_PINCH else cd
        contacts = [((0.0, 0.0))] * n
        return contacts, bool(click), {"flags": list(flags)}


def make_log(path, frames, tracked=None):
    n = len(frames)
    ts = np.arange(n, dtype=float) * 0.1
    hi = np.full(n, -1, dtype=int)
    lm = np.full((n, 21, 2), np.nan)
    if tracked is not None:
        for k in tracked:
            hi[k] = 0
            lm[k] = 0.0
    np.savez(path, started=np.float64(1000.0), ts=ts, hand_i=hi, lm=lm,
             count=np.array([f[0] for f in frames], dtype=int),
             click=np.array([f[1] for f in frames], dtype=bool),
             flags=np.array([f[4] for f in frames], dtype=bool))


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


def base_frames():
    """T1: press 3..10 (pinch 3..7, 800 ms); press 14..16 (pinch 14..16);
    T2: press 25..27; T4: press 75..76. All candidate clicks equal default."""
    n = 120
    frames = [(0, False, False, False, [False] * 4) for _ in range(n)]
    for k in range(3, 11):
        frames[k] = (1, True, True, k <= 7, [False] * 4)
    for k in range(14, 17):
        frames[k] = (1, True, True, True, [False] * 4)
    for k in range(25, 28):
        frames[k] = (1, True, True, True, [False] * 4)
    for k in range(75, 77):
        frames[k] = (1, True, True, True, [False] * 4)
    return frames


class TestReplayClickFollows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "live.npz")
        self.cues = os.path.join(self.tmp.name, "cues.json")
        self.tracked = set(range(120))
        self.default = base_frames()

    def _run(self, cand_frames, tracked=None, answer=dict(n=2, text="2")):
        tracked = self.tracked if tracked is None else tracked
        make_log(self.log, self.default, tracked=tracked)
        make_cues(self.cues, answer=answer)

        def factory():
            class E(FakeEngine):
                frames = cand_frames
            return E()
        data = replay_armed.load_log(self.log)
        cues = replay_armed.load_cues(self.cues)
        return replay_click_follows.evaluate(data, cues, engine_factory=factory)

    def _cand(self, changes):
        frames = [tuple(f) for f in self.default]
        for k, cc in changes.items():
            n, cd, _cc, pin, flags = frames[k]
            frames[k] = (n, cd, cc, pin, flags)
        return frames

    def test_supported_when_click_follows_pinch_and_no_press_lost(self):
        cand = self._cand({k: False for k in range(8, 11)})  # pinch ends at 8
        ev = self._run(cand)
        self.assertTrue(ev["valid"]["valid"])
        self.assertTrue(ev["cond_outlive"])
        self.assertTrue(ev["cond_no_removed"])
        self.assertTrue(ev["cond_no_long_split"])
        self.assertTrue(ev["cond_t24"])
        self.assertTrue(ev["cond_t1_range"])
        self.assertTrue(ev["supported"])
        text = replay_click_follows.report(self.log, ev)
        self.assertIn("SUPPORTED (pre-registered rule): YES", text)
        self.assertIn("CLICK_FOLLOWS_PINCH replay", text)
        self.assertIn("release-timing fix, not a stray-press cure", text)

    def test_long_press_split_is_reported_and_fails(self):
        cand = self._cand({k: False for k in (5, 6)})
        ev = self._run(cand)
        self.assertEqual(len(ev["splits"]), 1)
        self.assertEqual(ev["splits"][0]["runs"], 2)
        self.assertFalse(ev["cond_no_long_split"])
        self.assertFalse(ev["supported"])
        text = replay_click_follows.report(self.log, ev)
        self.assertIn("presses split in two", text)
        self.assertIn("t=0.300 s default_dur=800.0 ms", text)

    def test_removed_press_fails(self):
        cand = self._cand({k: False for k in (14, 15, 16)})
        ev = self._run(cand)
        self.assertLess(ev["new_total"], ev["default_total"])
        self.assertFalse(ev["cond_no_removed"])
        self.assertFalse(ev["supported"])

    def test_t2_change_fails(self):
        cand = self._cand({k: False for k in (25, 26, 27)})
        ev = self._run(cand)
        self.assertFalse(ev["cond_t24"])

    def test_hand_loss_press_is_excluded_from_95_percent_denominator(self):
        tracked = set(range(120)) - {3}
        cand = self._cand({k: False for k in range(8, 11)})
        ev = self._run(cand, tracked=tracked)
        self.assertEqual(ev["tracked_n"], 3)
        self.assertEqual(len(ev["outlive_loss"]), 1)
        text = replay_click_follows.report(self.log, ev)
        self.assertIn("presses with a hand-loss frame", text)

    def test_invalid_default_replay_reports_no_claim(self):
        bad = [(1, True, True, True, [False] * 4)] * 120
        make_log(self.log, base_frames(), tracked=self.tracked)
        make_cues(self.cues, answer=dict(n=2, text="2"))

        def factory():
            class E(FakeEngine):
                frames = bad
            return E()
        ev = replay_click_follows.evaluate(
            replay_armed.load_log(self.log),
            replay_armed.load_cues(self.cues), engine_factory=factory)
        self.assertFalse(ev["valid"]["valid"])
        self.assertFalse(ev["supported"])
        self.assertIn("INVALID replay; no claim",
                      replay_click_follows.report(self.log, ev))

    def test_non_tasks_cues_are_descriptive_only(self):
        self.default = base_frames()
        make_log(self.log, self.default, tracked=self.tracked)
        make_cues(self.cues, answer=dict(n=2, text="2"),
                  kinds=("OUT", "OUT", "OUT", "OUT"))

        def factory():
            class E(FakeEngine):
                frames = self.default
            return E()
        ev = replay_click_follows.evaluate(
            replay_armed.load_log(self.log),
            replay_armed.load_cues(self.cues), engine_factory=factory)
        self.assertFalse(ev["is_tasks"])
        self.assertFalse(ev["supported"])
        self.assertIn("descriptive only", replay_click_follows.report(self.log, ev))

    def test_cli(self):
        make_log(self.log, [(0, False, False, False, [False] * 4)] * 120,
                 tracked=self.tracked)
        make_cues(self.cues, answer=dict(n=2, text="2"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay_click_follows.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 0)
        self.assertIn("CLICK_FOLLOWS_PINCH replay", out.getvalue())


if __name__ == "__main__":
    unittest.main()
