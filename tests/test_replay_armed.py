"""Offline tests for replay_armed.py with a fake engine (no camera)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import numpy as np

import replay_armed


class FakeEngine:
    """Programmed engine: script is a list of (count, click, flags) per frame."""
    frames = []

    def __init__(self):
        self.i = 0
        self.pinched = False

    def update(self, lm, t):
        n, click, flags = self.frames[self.i]
        self.i += 1
        self.pinched = bool(click)
        contacts = [((0.0, 0.0))] * n
        return contacts, bool(click), {"flags": list(flags)}


def make_log(path, frames, cap=2):
    """frames: list of (count, click, flags4). lm all NaN, hand_i -1."""
    n = len(frames)
    ts = np.arange(n, dtype=float) * 0.1
    count = np.array([f[0] for f in frames], dtype=int)
    click = np.array([f[1] for f in frames], dtype=bool)
    flags = np.array([f[2] for f in frames], dtype=bool)
    np.savez(path, started=np.float64(1000.0), ts=ts, hand_i=np.full(n, -1, dtype=int),
             lm=np.full((n, 21, 2), np.nan), count=count, click=click, flags=flags)


def make_cues(path, answer=None, n1=10, n2=20, n3=30, n4=40):
    cues = [
        dict(cue_id=1, type="T1 CLICK", text="t1", start=1000.0, end=1000.0 + n1 * 0.1, expect={}),
        dict(cue_id=2, type="T2 NO-CLICK", text="t2", start=1000.0 + n1 * 0.1,
             end=1000.0 + (n1 + n2) * 0.1, expect={}),
        dict(cue_id=3, type="T3 NATURAL", text="t3", start=1000.0 + (n1 + n2) * 0.1,
             end=1000.0 + (n1 + n2 + n3) * 0.1, expect={}),
        dict(cue_id=4, type="T4 REST", text="t4", start=1000.0 + (n1 + n2 + n3) * 0.1,
             end=1000.0 + (n1 + n2 + n3 + n4) * 0.1, expect={}),
    ]
    if answer is not None:
        cues[0]["answer"] = answer
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(dict(script_version=3, started=1000.0, partial=False, cues=cues), fh)


class TestReplayArmed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "live.npz")
        self.cues = os.path.join(self.tmp.name, "cues.json")

    def _frames(self, t1=2, t2=4, t4=1):
        """Default clicks in T1/T2/T4 frames (each click is one frame).

        Press frames avoid the exact cue boundary frames 10, 30 and 60.
        """
        frames = []
        t1_set = set(range(0, 2 * t1, 2))
        t2_set = set(range(12, 12 + 2 * t2, 2))
        t4_set = set(range(62, 62 + 2 * t4, 2))
        for k in range(100):
            pressed = k in t1_set or k in t2_set or k in t4_set
            frames.append((1, pressed, [False] * 4))
        return frames

    def _fake(self, armed_clicks):
        """Return an engine_factory that gives logged frames by default and
        removes clicks at given frame indices when seconds > 0."""
        import campad
        default_frames = self._frames()
        armed_frames = list(default_frames)
        for k in armed_clicks:
            armed_frames[k] = (armed_frames[k][0], False, armed_frames[k][2])

        def factory():
            class E(FakeEngine):
                frames = default_frames if campad.PINCH_ARMED_S == 0 else armed_frames
            return E()
        return factory

    def test_validity_fail_is_reported_invalid(self):
        frames = self._frames()
        make_log(self.log, frames)
        make_cues(self.cues, answer=dict(n=2, text="2"))
        data = replay_armed.load_log(self.log)
        # engine returns different clicks than logged -> invalid
        bad = [(0, False, [False] * 4)] * len(frames)

        def bad_factory():
            class E(FakeEngine):
                frames = bad
            return E()
        ev = replay_armed.evaluate(data, replay_armed.load_cues(self.cues),
                                   seconds=1.0, engine_factory=bad_factory)
        self.assertFalse(ev["valid"]["valid"])
        self.assertFalse(ev["supported"])
        text = replay_armed.report(self.log, ev)
        self.assertIn("INVALID", text)

    def test_rule_supported_when_all_phantom_removed_and_t1_kept(self):
        frames = self._frames(t1=2, t2=4, t4=1)
        make_log(self.log, frames)
        make_cues(self.cues, answer=dict(n=2, text="2"))
        data = replay_armed.load_log(self.log)
        # T2 presses are frames 12,14,16,18; T4 press is frame 62
        ev = replay_armed.evaluate(data, replay_armed.load_cues(self.cues),
                                   seconds=1.0,
                                   engine_factory=self._fake([12, 14, 16, 18, 62]))
        self.assertTrue(ev["valid"]["valid"])
        self.assertEqual(ev["t24_default"], 5)
        self.assertEqual(ev["t24_armed"], 0)
        self.assertEqual(ev["t1_default"], 2)
        self.assertEqual(ev["t1_armed"], 2)
        self.assertTrue(ev["cond_a"])
        self.assertTrue(ev["cond_b"])
        self.assertTrue(ev["supported"])
        text = replay_armed.report(self.log, ev)
        self.assertIn("SUPPORTED (pre-registered rule): YES", text)
        self.assertIn("descriptive only", text)

    def test_rule_not_supported_when_t1_loses_more_than_allowed(self):
        frames = self._frames(t1=5, t2=4, t4=1)
        make_log(self.log, frames)
        make_cues(self.cues, answer=dict(n=5, text="5"))
        data = replay_armed.load_log(self.log)
        # remove T2/T4 presses and 3 T1 presses (5 -> 2, lost 3 > max(1, 0.5))
        ev = replay_armed.evaluate(data, replay_armed.load_cues(self.cues),
                                   seconds=1.0,
                                   engine_factory=self._fake([0, 2, 4, 12, 14, 16, 18, 62]))
        self.assertTrue(ev["cond_a"])
        self.assertFalse(ev["cond_b"])
        self.assertFalse(ev["supported"])

    def test_no_answer_makes_rule_unsupported(self):
        frames = self._frames()
        make_log(self.log, frames)
        make_cues(self.cues, answer=None)
        data = replay_armed.load_log(self.log)
        ev = replay_armed.evaluate(data, replay_armed.load_cues(self.cues),
                                   seconds=1.0, engine_factory=self._fake([]))
        self.assertIsNone(ev["n"])
        self.assertFalse(ev["cond_b"])
        self.assertFalse(ev["supported"])
        self.assertIn("not supported", replay_armed.report(self.log, ev))

    def test_cli_invalid_exit_and_missing_tasks(self):
        frames = self._frames()
        make_log(self.log, frames)
        make_cues(self.cues, answer=dict(n=2, text="2"))
        make_log(self.log, [(1, True, [False] * 4)] * 100)     # wrong clicks
        with open(self.cues, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(script_version=3, started=1000.0, partial=False,
                cues=[dict(cue_id=1, type="T1 CLICK", text="t1", start=1000.0,
                           end=1010.0, expect={})])))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay_armed.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 2)
        self.assertIn("INVALID", out.getvalue())
        # a non-TASKS cue file is rejected
        with open(self.cues, "w", encoding="utf-8") as fh:
            json.dump(dict(script_version=1, cues=[dict(cue_id=1, type="OUT")]), fh)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = replay_armed.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 2)
        self.assertIn("no TASKS cues", err.getvalue())


if __name__ == "__main__":
    unittest.main()
